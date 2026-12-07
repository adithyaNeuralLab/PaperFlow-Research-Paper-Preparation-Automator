"""Tests for research gap tracking and structured literature-review tables."""

from pathlib import Path
import csv
import json
import tempfile
import unittest

from paperflow.gaps import (
    analyze_coverage_gaps,
    extract_gaps_from_papers,
    format_gaps_report,
    update_gap_status,
)
from paperflow.models import Author, PaperRecord, ResearchGap
from paperflow.review_table import (
    build_review_rows,
    export_review_table,
    render_review_table_csv,
    render_review_table_html,
    render_review_table_latex,
    render_review_table_markdown,
)


class TestGapsAndReviewTable(unittest.TestCase):
    def setUp(self) -> None:
        self.papers = [
            PaperRecord(
                paper_id="p1",
                citation_key="doe2023sparse",
                title="Sparse Attention for Long Documents",
                authors=[Author("Jane Doe"), Author("Alex Kim")],
                year=2023,
                venue="ICML",
                topic="Efficient Transformers",
                abstract=(
                    "We propose a sparse transformer architecture evaluated on SQuAD and GLUE using F1 and accuracy. "
                    "Our method achieves strong results. "
                    "However, our approach does not scale well to ultra-long contexts due to memory constraints."
                ),
            ),
            PaperRecord(
                paper_id="p2",
                citation_key="patel2024rag",
                title="Retrieval-Augmented Medical QA",
                authors=[Author("Raj Patel")],
                year=2024,
                venue="ACL",
                topic="Medical NLP",
                abstract=(
                    "We apply retrieval-augmented generation on PubMed and MIMIC-III using ROUGE-L. "
                    "Results indicate substantial gains over baselines. "
                    "There remains a lack of annotated benchmark datasets for multilingual clinical evaluation."
                ),
            ),
        ]

    def test_gap_extraction_coverage_and_status(self) -> None:
        gaps = extract_gaps_from_papers(self.papers)
        self.assertEqual(len(gaps), 2)
        categories = {g.category for g in gaps}
        self.assertIn("scalability", categories)
        self.assertIn("dataset", categories)

        updated = update_gap_status(gaps, gaps[0].gap_id, "in_progress")
        self.assertEqual(updated.status, "in_progress")

        cov = analyze_coverage_gaps(self.papers)
        self.assertEqual(cov["total_papers"], 2)
        self.assertIn("Efficient Transformers", cov["underrepresented_topics"])

        md = format_gaps_report(gaps, coverage=cov)
        self.assertIn("Research Gaps Tracker", md)
        self.assertIn("in_progress", md)

        manual = ResearchGap(
            gap_id="gap_manual",
            title="Missing fairness audit",
            description="No demographic subgroup breakdown.",
            category="evaluation",
            priority="high",
            related_paper_ids=["p2"],
        )
        gaps.append(manual)
        self.assertEqual(len(gaps), 3)

    def test_review_table_all_formats(self) -> None:
        rows = build_review_rows(self.papers, sort_by="year", descending=True)
        self.assertEqual([r.citation_key for r in rows], ["patel2024rag", "doe2023sparse"])
        self.assertIn("PubMed", rows[0].datasets)
        self.assertIn("ROUGE-L", rows[0].metrics)
        self.assertIn("SQuAD", rows[1].datasets)
        self.assertIn("transformer", rows[1].methodology.lower())

        md = render_review_table_markdown(rows)
        self.assertIn("| Key | Authors | Year |", md)
        self.assertIn("patel2024rag", md)

        csv_text = render_review_table_csv(rows)
        parsed_csv = list(csv.reader(csv_text.splitlines()))
        self.assertEqual(len(parsed_csv), 3)

        tex = render_review_table_latex(rows)
        self.assertIn(r"\begin{table*}", tex)
        self.assertIn(r"\end{tabular}", tex)

        html_text = render_review_table_html(rows)
        self.assertIn("<table>", html_text)
        self.assertIn("<td>patel2024rag</td>", html_text)

        with tempfile.TemporaryDirectory() as tmp:
            json_path = export_review_table(self.papers, Path(tmp) / "review.json", fmt="json")
            data = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(len(data), 2)


if __name__ == "__main__":
    unittest.main()
