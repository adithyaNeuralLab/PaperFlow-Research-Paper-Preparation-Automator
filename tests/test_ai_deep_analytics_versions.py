"""Tests for AI summarization, RAG Q&A, semantic similarity, deep extraction, OCR, citation networks, and versions/alerts."""

from pathlib import Path
import tempfile
import unittest

from paperflow.ai_nlp import PaperRAGIndex, find_semantically_similar, semantic_similarity, summarize_paper
from paperflow.analytics import CitationGraph, compute_research_analytics
from paperflow.deep_extract import extract_deep_elements, is_scanned_pdf, run_ocr_on_pdf
from paperflow.models import Author, PaperRecord
from paperflow.versions_alerts import AlertManager, VersionTracker
from tests.helpers import create_synthetic_pdf


class _FakeOCRPlugin:
    name = "fake-ocr"

    def extract_text(self, pdf_path: Path) -> str:
        return "Recognized scanned text about clinical transformers."


class TestAIDeepAnalyticsVersions(unittest.TestCase):
    def setUp(self) -> None:
        self.p1 = PaperRecord(
            paper_id="p1",
            citation_key="vaswani2017attention",
            title="Attention Is All You Need",
            authors=[Author("Ashish Vaswani", affiliation="Google"), Author("Noam Shazeer", affiliation="Google")],
            year=2017,
            venue="NeurIPS",
            doi="10.5555/attn",
            citation_count=1000,
            abstract=(
                "We aim to replace recurrence with self-attention for sequence transduction. "
                "Existing recurrent models suffer from sequential computation bottlenecks. "
                "We propose the Transformer architecture evaluated on WMT14 achieving 28.4 BLEU. "
                "However, quadratic memory cost remains a limitation for long sequences. "
                "In future work, we plan to investigate sparse attention."
            ),
        )
        self.p2 = PaperRecord(
            paper_id="p2",
            citation_key="lewis2020rag",
            title="Dense Retrieval for Knowledge-Intensive QA",
            authors=[Author("Patrick Lewis", affiliation="Meta"), Author("Ashish Vaswani", affiliation="Google")],
            year=2020,
            venue="NeurIPS",
            citations_out=["p1"],
            citation_count=400,
            abstract=(
                "We study retrieval-augmented generation using multi-head attention models on SQuAD. "
                "Results demonstrate significant accuracy gains over closed-book baselines."
            ),
        )
        self.p3 = PaperRecord(
            paper_id="p3",
            citation_key="kim2023seq",
            title="Fast Sequence Transduction with Multi-Head Networks",
            authors=[Author("Minho Kim", affiliation="KAIST")],
            year=2023,
            venue="ICML",
            citations_out=["p1", "p2"],
            citation_count=50,
            abstract=(
                "We investigate sequence transduction using multi-head mechanisms without recurrent layers. "
                "Objective: reduce latency while preserving BLEU."
            ),
        )

    def test_summarize_rag_and_semantic_similarity(self) -> None:
        summary = summarize_paper(self.p1)
        self.assertIn("self-attention", summary.objectives.lower())
        self.assertIn("bottleneck", summary.problem_statement.lower())
        self.assertIn("transformer", summary.proposed_methodology.lower())
        self.assertIn("28.4", summary.results)
        self.assertIn("limitation", summary.limitations.lower())
        self.assertIn("future work", summary.future_scope.lower())

        # Semantic similarity detects conceptual overlap between "Attention/Transformer" (p1) and "Sequence Transduction/Multi-Head" (p3)
        sim_1_3 = semantic_similarity(self.p1, self.p3)
        self.assertGreater(sim_1_3, 0.25)
        sims = find_semantically_similar(self.p1, [self.p1, self.p2, self.p3], top_k=2)
        self.assertEqual(len(sims), 2)

        # RAG Q&A
        rag = PaperRAGIndex()
        rag.index_papers([self.p1, self.p2, self.p3])
        ans = rag.ask("What limitation does the Transformer have for long sequences?")
        self.assertIn("vaswani2017attention", ans.answer)
        self.assertGreaterEqual(len(ans.sources), 1)

    def test_deep_extraction_and_ocr(self) -> None:
        text = (
            "Objective: We aim to design an interpretable medical classifier.\n"
            "Core challenge: existing approaches fail under distribution shift.\n"
            "Our contribution: we introduce a calibrated graph network.\n"
            "We hypothesize that contrastive regularization improves robustness.\n"
            "Algorithm 1: Adaptive Graph Calibration\n"
            "Table 1: Accuracy comparison on MIMIC-III.\n"
            "Figure 1: Architecture overview.\n"
            "$$L = \\sum_{i} y_i \\log p_i$$\n"
            "Our method achieves 92.4% accuracy on MIMIC-III.\n"
            "Future work will explore federated clinical deployment.\n"
            "References\n"
            "[1] Vaswani et al. Attention Is All You Need. 2017.\n"
        )
        res = extract_deep_elements(text)
        self.assertTrue(res.objectives)
        self.assertTrue(res.problem_statements)
        self.assertTrue(res.contributions)
        self.assertTrue(res.hypotheses)
        self.assertEqual(len(res.algorithms), 1)
        self.assertEqual(len(res.tables), 1)
        self.assertEqual(len(res.figures), 1)
        self.assertEqual(len(res.captions), 2)
        self.assertEqual(len(res.equations), 1)
        self.assertTrue(res.experimental_results)
        self.assertTrue(res.future_work)
        self.assertEqual(len(res.references), 1)

        with tempfile.TemporaryDirectory() as tmp:
            blank_pdf = create_synthetic_pdf(Path(tmp) / "scan.pdf", [""])
            self.assertTrue(is_scanned_pdf(blank_pdf))
            ocr_res = run_ocr_on_pdf(blank_pdf, ocr_plugin=_FakeOCRPlugin())
            self.assertTrue(ocr_res["ok"])
            self.assertIn("clinical transformers", ocr_res["text"])

    def test_citation_network_analytics_versions_and_alerts(self) -> None:
        graph = CitationGraph.from_papers([self.p1, self.p2, self.p3])
        self.assertEqual(set(graph.forward_citations("p1")), {"p2", "p3"})
        self.assertEqual(set(graph.backward_citations("p3")), {"p1", "p2"})
        self.assertIn(("p2", "p3"), graph.bibliographic_coupling())
        influential = graph.influential_papers()
        self.assertEqual(influential[0]["paper_id"], "p1")

        analytics = compute_research_analytics([self.p1, self.p2, self.p3])
        self.assertEqual(analytics["top_authors"][0]["author"], "Ashish Vaswani")
        self.assertEqual(analytics["top_venues"][0]["venue"], "NeurIPS")
        self.assertTrue(analytics["collaboration_network"])

        # Version tracking
        pre = PaperRecord(paper_id="v1", title="Sparse Routing", arxiv_id="2301.0001v1", year=2023)
        conf = PaperRecord(paper_id="v2", title="Sparse Routing", venue="ICML", entry_type="inproceedings", year=2023)
        retracted = PaperRecord(paper_id="v3", title="RETRACTED: Sparse Routing", year=2024)
        vgroups = VersionTracker.group_versions([pre, conf, retracted])
        self.assertEqual(len(vgroups), 1)
        self.assertEqual(len(VersionTracker.flagged_retractions([pre, conf, retracted])), 1)

        # Alerts
        am = AlertManager()
        am.add_subscription("Transformers Watch", keywords=["self-attention"], venues=["NeurIPS"], min_year=2017)
        matches = am.match_papers([self.p1, self.p2, self.p3])
        self.assertGreaterEqual(len(matches), 2)


if __name__ == "__main__":
    unittest.main()
