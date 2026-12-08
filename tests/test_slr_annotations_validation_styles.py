"""Tests for SLR PRISMA workflow, quality checklists, annotations, timeline, validation, and citation styles."""

import json
import unittest

from paperflow.annotations import AnnotationStore, ResearchProjectTracker
from paperflow.citations import format_citation, register_citation_template
from paperflow.models import Author, PaperRecord
from paperflow.slr import PRISMAWorkflow, QualityChecklist, SLRCriteria
from paperflow.validation import normalize_author_name, normalize_venue_name, verify_and_enrich_record


class TestSLRAnnotationsValidationStyles(unittest.TestCase):
    def test_prisma_workflow_and_quality_checklist(self) -> None:
        papers = [
            PaperRecord(
                paper_id="s1",
                citation_key="a2023",
                title="Transformer Pruning",
                year=2023,
                venue="ICML",
                abstract="We propose pruning with ablation and confidence interval checks.",
                datasets=["ImageNet", "CIFAR-10"],
                metrics=["accuracy", "latency"],
                limitations=["High tuning cost"],
            ),
            PaperRecord(
                paper_id="s2",
                citation_key="b2023dup",
                title="Transformer Pruning",
                year=2023,
                doi="10.1000/same",
            ),
            PaperRecord(
                paper_id="s3",
                citation_key="c2015",
                title="Old Paper",
                year=2015,
                abstract="Excluded by min_year.",
            ),
        ]
        # Give s1 same DOI as s2 to verify duplicate screening inside PRISMA
        papers[0].doi = "10.1000/same"

        wf = PRISMAWorkflow(SLRCriteria(min_year=2020, required_keywords=["pruning"]))
        summary = wf.run_selection(papers)
        self.assertEqual(summary["counts"]["identified"], 3)
        self.assertEqual(summary["counts"]["duplicates_removed"], 1)
        self.assertEqual(summary["counts"]["excluded_screening"], 1)
        self.assertEqual(summary["counts"]["included"], 1)
        self.assertIn("flowchart TD", wf.render_mermaid_diagram())
        self.assertIn("<svg", wf.render_svg_diagram())

        qc = QualityChecklist()
        qa = qc.assess_paper(papers[0])
        self.assertEqual(qa.rating, "High")
        self.assertGreaterEqual(qa.percentage, 75.0)

    def test_annotations_and_research_project_tracker(self) -> None:
        store = AnnotationStore()
        store.add("p1", "highlight", page=3, quote="Sparse attention reduces memory", note="Key baseline idea", tags=["efficiency"])
        store.add("p1", "bookmark", page=7, note="Ablation table")
        self.assertEqual(len(store.for_paper("p1")), 2)
        self.assertEqual(len(store.search("efficiency")), 1)

        tracker = ResearchProjectTracker()
        rec = PaperRecord(paper_id="p1", title="Paper 1")
        tracker.set_reading_status(rec, "annotated")
        ms = tracker.add_milestone("Finish screening", "2026-12-20", linked_paper_ids=["p1"])
        tracker.complete_milestone(ms.milestone_id)
        fb = tracker.add_feedback("Prof. Smith", "Expand dataset comparison", paper_id="p1")
        tracker.resolve_feedback(fb.feedback_id)
        summary = tracker.reading_summary([rec])
        self.assertEqual(summary["completion_pct"], 100.0)
        self.assertEqual(summary["milestones_completed"], 1)
        self.assertEqual(summary["open_feedback"], 0)

    def test_validation_normalization_and_citation_styles(self) -> None:
        norm_a = normalize_author_name(Author("vaswani, ashish"))
        self.assertEqual(norm_a.full_name, "Ashish Vaswani")
        self.assertEqual(normalize_venue_name("neurips"), "Advances in Neural Information Processing Systems")

        cr_mock = {
            "message": {
                "title": ["Attention Is All You Need"],
                "author": [{"given": "Ashish", "family": "Vaswani"}],
                "issued": {"date-parts": [[2017]]},
                "container-title": ["Adv. Neural Inf. Process. Syst."],
                "volume": "30",
                "page": "5998-6008",
                "publisher": "Curran Associates",
                "is-referenced-by-count": 50000,
            }
        }
        rec = PaperRecord(
            paper_id="v1",
            title="",
            doi="10.5555/3295222.3295349",
            citation_key="vaswani2017attention",
        )
        res = verify_and_enrich_record(
            rec,
            http_get=lambda _url: json.dumps(cr_mock).encode("utf-8"),
        )
        self.assertTrue(res.verified_against_crossref)
        self.assertEqual(rec.title, "Attention Is All You Need")
        self.assertEqual(rec.year, 2017)
        self.assertEqual(rec.citation_count, 50000)

        # Test all new citation styles + custom template
        for style in ("vancouver", "harvard", "acm", "nature", "springer", "elsevier"):
            formatted = format_citation(rec, style=style)
            self.assertIn("Attention Is All You Need", formatted)
            self.assertIn("2017", formatted)

        register_citation_template("my_lab", "[{key}] {authors} ({year}) - {title}")
        self.assertEqual(
            format_citation(rec, "my_lab"),
            "[vaswani2017attention] Vaswani, Ashish (2017) - Attention Is All You Need",
        )


if __name__ == "__main__":
    unittest.main()
