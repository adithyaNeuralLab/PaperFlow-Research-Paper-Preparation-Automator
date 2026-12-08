"""Tests for manuscript quality, LaTeX/Overleaf, review drafts, reproducibility, gap recommender, HTML reports, and web dashboard."""

from pathlib import Path
import base64
from email.message import Message
import io
import json
import tempfile
import unittest
import zipfile

from paperflow.gap_recommender import recommend_research_gaps
from paperflow.library import PaperLibrary
from paperflow.manuscript import (
    analyze_manuscript_quality,
    export_overleaf_bundle,
    generate_literature_review_draft,
    insert_citations,
    recommend_missing_citations,
    validate_latex_template,
)
from paperflow.models import Author, PaperRecord
from paperflow.repro_datasets import analyze_datasets_and_benchmarks, extract_reproducibility_profile
from paperflow.web_ui import create_web_handler
from tests.helpers import create_synthetic_pdf


class TestManuscriptReproReportsWeb(unittest.TestCase):
    def setUp(self) -> None:
        self.p1 = PaperRecord(
            paper_id="p1",
            citation_key="smith2023sparse",
            title="Sparse Transformers on ImageNet",
            authors=[Author("Alice Smith")],
            year=2023,
            venue="ICML",
            topic="Vision",
            methodology="transformer",
            datasets=["ImageNet"],
            metrics=["accuracy"],
            key_findings="sparse transformers reach 84% accuracy on ImageNet",
            limitations=["high memory footprint on edge devices"],
            abstract="Code is available at https://github.com/example/sparse-vit with learning rate 1e-4 on A100.",
        )
        self.p2 = PaperRecord(
            paper_id="p2",
            citation_key="lee2024graph",
            title="Graph Neural Networks on PubMed",
            authors=[Author("Wei Lee")],
            year=2024,
            venue="NeurIPS",
            topic="Biomedical",
            methodology="graph neural network",
            datasets=["PubMed"],
            metrics=["F1"],
            key_findings="graph neural networks achieve 0.91 F1 on PubMed",
            abstract="Evaluated with batch size 32 using PyTorch 2.2.",
        )

    def test_manuscript_overleaf_draft_and_recommendations(self) -> None:
        tex = r"""
\documentclass{IEEEtran}
\begin{document}
\begin{abstract}
This paper investigates efficient neural architectures across vision and biomedical benchmarks with thorough empirical analysis and clear reproducibility standards across datasets.
\end{abstract}
\keywords{transformers, graph neural networks}
\section{Introduction}
Prior work demonstrated that sparse transformers achieve strong vision accuracy \cite{smith2023sparse}.
Researchers have shown that graph neural networks excel on biomedical citation benchmarks.
We examine fine-tuning and finetuning stability.
\section{Conclusion}
We conclude with future directions.
\bibliographystyle{IEEEtran}
\bibliography{old_bib}
\end{document}
"""
        val = validate_latex_template(tex, "ieee")
        self.assertTrue(val["valid"], val["issues"])

        updated_tex = insert_citations(tex, {"biomedical citation benchmarks.": ["lee2024graph"]})
        self.assertIn(r"\cite{lee2024graph}", updated_tex)

        quality = analyze_manuscript_quality(tex, records=[self.p1, self.p2])
        self.assertIn("readability", quality)
        self.assertTrue(quality["terminology_warnings"])
        self.assertEqual(quality["reference_recency"]["median_year"], 2023)

        missing = recommend_missing_citations(tex, [self.p1, self.p2])
        self.assertTrue(any(r["recommended_citations"][0]["citation_key"] == "lee2024graph" for r in missing))

        draft = generate_literature_review_draft([self.p1, self.p2], group_by="topic")
        self.assertIn(r"\cite{smith2023sparse}", draft)
        self.assertIn(r"\cite{lee2024graph}", draft)

        with tempfile.TemporaryDirectory() as tmp:
            zpath = export_overleaf_bundle(tex, [self.p1, self.p2], Path(tmp) / "overleaf.zip", as_zip=True)
            self.assertTrue(zpath.exists())
            with zipfile.ZipFile(zpath) as zf:
                names = set(zf.namelist())
                self.assertEqual(names, {"main.tex", "references.bib"})
                self.assertIn(r"\bibliography{references}", zf.read("main.tex").decode("utf-8"))

    def test_repro_benchmarks_gap_recommender_and_html_report(self) -> None:
        rp = extract_reproducibility_profile(self.p1)
        self.assertTrue(rp.code_available)
        self.assertIn("https://github.com/example/sparse-vit", rp.git_repos)
        self.assertGreaterEqual(rp.reproducibility_score, 0.7)

        bm = analyze_datasets_and_benchmarks([self.p1, self.p2])
        self.assertEqual(len(bm["popular_datasets"]), 2)
        self.assertTrue(bm["comparative_opportunities"])

        recs = recommend_research_gaps([self.p1, self.p2])
        self.assertEqual(len(recs), 2)
        titles = " ".join(r.title for r in recs)
        self.assertIn("transformer on PubMed", titles)

        with tempfile.TemporaryDirectory() as tmp:
            lib = PaperLibrary(Path(tmp) / "proj.json")
            lib.add_paper(self.p1)
            lib.add_paper(self.p2)
            out = lib.export_html_report(Path(tmp) / "report.html")
            html_content = out.read_text(encoding="utf-8")
            self.assertIn("Interactive Citation Network", html_content)
            self.assertIn("Research-Gap Heatmap", html_content)
            self.assertIn("smith2023sparse", html_content)

    def test_web_dashboard_server_endpoints(self) -> None:
        def invoke_handler(handler_cls, method: str, path: str, body: bytes = b"") -> tuple[int, str]:
            handler = object.__new__(handler_cls)
            handler.path = path
            handler.command = method
            handler.request_version = "HTTP/1.1"
            handler.requestline = f"{method} {path} HTTP/1.1"
            handler.client_address = ("127.0.0.1", 12345)
            handler.headers = Message()
            handler.headers["Content-Length"] = str(len(body))
            handler.rfile = io.BytesIO(body)
            handler.wfile = io.BytesIO()
            if method == "GET":
                handler.do_GET()
            else:
                handler.do_POST()
            raw = handler.wfile.getvalue().decode("utf-8")
            head, resp_body = raw.split("\r\n\r\n", 1)
            status_code = int(head.splitlines()[0].split()[1])
            return status_code, resp_body

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            lib = PaperLibrary(tmp_path / "web_proj.json")
            lib.add_paper(self.p1)
            lib.save()
            handler_cls = create_web_handler(lib)

            st, body = invoke_handler(handler_cls, "GET", "/api/papers?q=Sparse")
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(body)["count"], 1)

            # Test drag-and-drop PDF upload API
            up_pdf = create_synthetic_pdf(tmp_path / "up.pdf", ["Uploaded Paper", "Jane Doe", "2025"], title="Uploaded Paper")
            payload = json.dumps({
                "filename": "up.pdf",
                "content_b64": base64.b64encode(up_pdf.read_bytes()).decode("ascii"),
            }).encode("utf-8")
            st_up, _ = invoke_handler(handler_cls, "POST", "/api/upload", body=payload)
            self.assertEqual(st_up, 201)
            self.assertEqual(len(lib.papers), 2)

            # Test metadata edit API
            st_ed, ed_body = invoke_handler(
                handler_cls,
                "POST",
                f"/api/papers/{self.p1.paper_id}",
                body=json.dumps({"reading_status": "annotated", "topic": "Updated Vision"}).encode("utf-8"),
            )
            self.assertEqual(st_ed, 200)
            self.assertEqual(json.loads(ed_body)["reading_status"], "annotated")

            st_html, html_body = invoke_handler(handler_cls, "GET", "/api/report/html")
            self.assertEqual(st_html, 200)
            self.assertIn("PaperFlow Interactive Research Report", html_body)

            st_bib, bib_body = invoke_handler(handler_cls, "GET", "/api/citations/bibtex")
            self.assertEqual(st_bib, 200)
            self.assertIn("smith2023sparse", bib_body)


if __name__ == "__main__":
    unittest.main()
