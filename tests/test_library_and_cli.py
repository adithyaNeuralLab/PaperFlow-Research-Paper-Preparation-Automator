"""End-to-end integration tests for PaperLibrary and CLI."""

from pathlib import Path
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout

from paperflow.cli import main as cli_main
from paperflow.library import PaperLibrary
from tests.helpers import create_synthetic_pdf


class TestLibraryAndCLI(unittest.TestCase):
    def _populate_sample_workspace(self, root: Path) -> tuple[Path, Path]:
        inbox = root / "inbox"
        inbox.mkdir()

        create_synthetic_pdf(
            inbox / "smith_2022.pdf",
            lines=[
                "Neural Scaling Laws in Practice",
                "Alice Smith, Bob Jones",
                "Published in ICML 2022",
                "Abstract",
                "We evaluate transformer scaling on WikiText using perplexity.",
                "However, training cost remains a major limitation for academic labs.",
            ],
            title="Neural Scaling Laws in Practice",
            author="Alice Smith; Bob Jones",
            keywords="Scaling, Transformers",
            xmp_doi="10.1000/icml.2022.001",
        )
        # Exact duplicate file content with a different filename
        (inbox / "smith_2022_copy.pdf").write_bytes((inbox / "smith_2022.pdf").read_bytes())

        create_synthetic_pdf(
            inbox / "chen_2024.pdf",
            lines=[
                "Graph Retrieval for Scientific QA",
                "Wei Chen",
                "Published in NeurIPS 2024",
                "Abstract",
                "We propose a graph neural network retriever evaluated on PubMed using F1.",
                "Our method outperforms baselines, though cross-domain generalization remains unexplored.",
            ],
            title="Graph Retrieval for Scientific QA",
            author="Wei Chen",
            keywords="Graph Retrieval, QA",
            xmp_doi="10.1000/neurips.2024.099",
        )

        tex = root / "manuscript.tex"
        tex.write_text(
            r"Prior work \cite{smith2022neural,chen2024graph} motivates our approach.",
            encoding="utf-8",
        )
        return inbox, tex

    def test_full_library_pipeline_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox, tex = self._populate_sample_workspace(root)
            out_dir = root / "prepared"
            project_path = root / "paperflow.json"

            lib = PaperLibrary(project_path)
            summary = lib.run_pipeline(
                pdf_dir=inbox,
                output_dir=out_dir,
                strategy="year_topic",
                deduplicate_library=True,
                manuscript_paths=[tex],
            )

            self.assertEqual(summary["ingested_count"], 3)
            self.assertEqual(summary["duplicate_groups"], 1)
            self.assertEqual(summary["total_papers"], 2)
            self.assertEqual(summary["consistency_errors"], 0)
            self.assertGreaterEqual(summary["gaps_tracked"], 2)

            for artifact_path in summary["artifacts"].values():
                self.assertTrue(Path(artifact_path).exists(), f"Missing artifact: {artifact_path}")

            # Reload from disk and verify persistence
            reloaded = PaperLibrary(project_path)
            self.assertEqual(len(reloaded.papers), 2)
            self.assertEqual(len(reloaded.gaps), summary["gaps_tracked"])

    def test_cli_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inbox, tex = self._populate_sample_workspace(root)
            proj = str(root / "cli_proj.json")
            out_dir = root / "cli_out"

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main([
                    "--project", proj,
                    "pipeline", str(inbox), str(out_dir),
                    "--deduplicate",
                    "--manuscript", str(tex),
                ])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["total_papers"], 2)

            # Test gaps add & status CLI commands
            with redirect_stdout(io.StringIO()):
                rc_add = cli_main([
                    "--project", proj,
                    "gaps", "add",
                    "--title", "Need multilingual evaluation",
                    "--category", "domain",
                    "--priority", "high",
                ])
            self.assertEqual(rc_add, 0)

            buf_status = io.StringIO()
            with redirect_stdout(buf_status):
                rc_stat = cli_main(["--project", proj, "status"])
            self.assertEqual(rc_stat, 0)
            status_json = json.loads(buf_status.getvalue())
            self.assertEqual(status_json["papers"], 2)
            self.assertGreaterEqual(status_json["gaps"], 3)


if __name__ == "__main__":
    unittest.main()
