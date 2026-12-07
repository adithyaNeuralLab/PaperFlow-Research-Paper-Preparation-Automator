"""Tests for PDF organization and duplicate reference detection."""

from pathlib import Path
import tempfile
import unittest

from paperflow.dedup import detect_duplicate_papers, detect_duplicate_reference_strings
from paperflow.models import Author, PaperRecord
from paperflow.organizer import build_target_filename, organize_papers
from tests.helpers import create_synthetic_pdf


class TestOrganizerAndDedup(unittest.TestCase):
    def test_organize_strategies_and_collision_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            p1 = create_synthetic_pdf(tmp_path / "in" / "a.pdf", ["Paper A"], title="Deep Learning")
            p2 = create_synthetic_pdf(tmp_path / "in" / "b.pdf", ["Paper B"], title="Deep Learning")

            r1 = PaperRecord(
                title="Deep Learning",
                authors=[Author("Ian Goodfellow")],
                year=2016,
                topic="Vision",
                source_path=str(p1),
                file_hash="hash1",
            )
            r2 = PaperRecord(
                title="Deep Learning",
                authors=[Author("Ian Goodfellow")],
                year=2016,
                topic="Vision",
                source_path=str(p2),
                file_hash="hash2",
            )

            dry_actions = organize_papers([r1, r2], tmp_path / "out", strategy="year_topic", dry_run=True)
            self.assertEqual(len(dry_actions), 2)
            self.assertEqual(dry_actions[0].status, "planned")
            self.assertFalse((tmp_path / "out").exists())

            actions = organize_papers([r1, r2], tmp_path / "out", strategy="year_topic", mode="copy")
            self.assertEqual([a.status for a in actions], ["completed", "completed"])
            t1 = Path(actions[0].target_path)
            t2 = Path(actions[1].target_path)
            self.assertTrue(t1.exists() and t2.exists())
            self.assertNotEqual(t1, t2)
            self.assertIn("2016", str(t1))
            self.assertIn("Vision", str(t1))
            self.assertTrue(t2.name.endswith("_2.pdf"))

    def test_organize_skips_exact_hash_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            p1 = create_synthetic_pdf(tmp_path / "in" / "a.pdf", ["Same Content"])
            p2 = create_synthetic_pdf(tmp_path / "in" / "b.pdf", ["Same Content"])
            r1 = PaperRecord(title="Same", year=2024, source_path=str(p1), file_hash="identicalhash")
            r2 = PaperRecord(title="Same Copy", year=2024, source_path=str(p2), file_hash="identicalhash")

            actions = organize_papers([r1, r2], tmp_path / "out", strategy="flat", mode="move")
            self.assertEqual(actions[0].status, "completed")
            self.assertEqual(actions[1].status, "skipped")
            self.assertTrue(Path(actions[0].target_path).exists())
            self.assertFalse(p1.exists())

    def test_build_target_filename_sanitization(self) -> None:
        rec = PaperRecord(
            title="A Survey on Graph/Neural: Networks?",
            authors=[Author("José García-López")],
            year=2023,
        )
        name = build_target_filename(rec)
        self.assertEqual(name, "Garcia_Lopez_2023_Survey_GraphNeural_Networks.pdf")

    def test_duplicate_detection_across_reasons(self) -> None:
        r_doi_1 = PaperRecord(
            paper_id="p1",
            title="BERT Pre-training",
            authors=[Author("Jacob Devlin")],
            year=2019,
            doi="10.18653/v1/N19-1423",
            venue="NAACL",
            abstract="Full abstract here.",
        )
        r_doi_2 = PaperRecord(
            paper_id="p2",
            title="BERT: Pretraining of Deep Bidirectional Transformers",
            authors=[Author("J. Devlin")],
            doi="https://doi.org/10.18653/v1/N19-1423",
        )
        r_arxiv_1 = PaperRecord(
            paper_id="p3",
            title="LoRA Low Rank Adaptation",
            authors=[Author("Edward Hu")],
            year=2021,
            arxiv_id="2106.09685v1",
        )
        r_arxiv_2 = PaperRecord(
            paper_id="p4",
            title="LoRA: Low-Rank Adaptation of Large Language Models",
            authors=[Author("Edward J. Hu")],
            year=2022,
            arxiv_id="arXiv:2106.09685v2",
            venue="ICLR",
        )
        r_fuzzy_1 = PaperRecord(
            paper_id="p5",
            title="Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks",
            authors=[Author("Patrick Lewis")],
            year=2020,
            venue="NeurIPS",
        )
        r_fuzzy_2 = PaperRecord(
            paper_id="p6",
            title="Retrieval Augmented Generation for Knowledge Intensive NLP Tasks!",
            authors=[Author("P. Lewis")],
            year=2020,
        )
        r_unique = PaperRecord(
            paper_id="p7",
            title="Completely Unrelated Quantum Chemistry Study",
            authors=[Author("Marie Curie")],
            year=2024,
        )

        groups = detect_duplicate_papers([r_doi_1, r_doi_2, r_arxiv_1, r_arxiv_2, r_fuzzy_1, r_fuzzy_2, r_unique])
        self.assertEqual(len(groups), 3)
        reasons = {g.match_reason for g in groups}
        self.assertEqual(reasons, {"doi", "arxiv_id", "fuzzy_title_author"})

        # Check canonical picking prefers richer metadata
        by_member = {tuple(sorted(g.member_ids)): g for g in groups}
        self.assertEqual(by_member[("p1", "p2")].canonical_id, "p1")
        self.assertEqual(by_member[("p3", "p4")].canonical_id, "p4")
        self.assertEqual(by_member[("p5", "p6")].canonical_id, "p5")

    def test_duplicate_reference_strings(self) -> None:
        refs = [
            "Vaswani, A. et al. Attention Is All You Need. NeurIPS 2017.",
            "Vaswani, A., et al. Attention is all you need, NeurIPS, 2017.",
            "Devlin, J. et al. BERT: Pre-training of Deep Bidirectional Transformers. NAACL 2019.",
        ]
        dups = detect_duplicate_reference_strings(refs)
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0]["indices"], [0, 1])


if __name__ == "__main__":
    unittest.main()
