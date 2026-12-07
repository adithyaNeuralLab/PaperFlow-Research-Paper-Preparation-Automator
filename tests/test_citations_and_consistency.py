"""Tests for citation generation, bibliography parsing, and consistency checking."""

from pathlib import Path
import json
import tempfile
import unittest

from paperflow.bib_parser import parse_bibliography_file, parse_bibtex, parse_csl_json, parse_ris
from paperflow.citations import export_citations, format_citation, to_bibtex, to_csl_json, to_ris
from paperflow.consistency import check_consistency, extract_citation_keys_from_manuscript, format_consistency_report
from paperflow.models import Author, PaperRecord


class TestCitationsAndConsistency(unittest.TestCase):
    def setUp(self) -> None:
        self.records = [
            PaperRecord(
                paper_id="p1",
                title="Attention Is All You Need",
                authors=[Author("Ashish Vaswani"), Author("Noam Shazeer")],
                year=2017,
                venue="Advances in Neural Information Processing Systems",
                entry_type="inproceedings",
                volume="30",
                pages="5998--6008",
                doi="10.5555/3295222.3295349",
                citation_key="vaswani2017attention",
            ),
            PaperRecord(
                paper_id="p2",
                title="Language Models are Few-Shot Learners",
                authors=[Author("Tom B. Brown"), Author("Benjamin Mann")],
                year=2020,
                venue="NeurIPS",
                entry_type="inproceedings",
                arxiv_id="2005.14165",
                citation_key="brown2020language",
            ),
        ]

    def test_bibtex_ris_csl_roundtrip(self) -> None:
        bib = to_bibtex(self.records)
        self.assertIn("@inproceedings{vaswani2017attention,", bib)
        parsed_bib = parse_bibtex(bib)
        self.assertEqual(len(parsed_bib), 2)
        self.assertEqual(parsed_bib[0].citation_key, "vaswani2017attention")
        self.assertEqual(parsed_bib[0].year, 2017)

        ris = to_ris(self.records)
        self.assertIn("TY  - CONF", ris)
        parsed_ris = parse_ris(ris)
        self.assertEqual(len(parsed_ris), 2)
        self.assertEqual(parsed_ris[0].doi, "10.5555/3295222.3295349")

        csl = to_csl_json(self.records)
        csl_data = json.loads(csl)
        self.assertEqual(csl_data[0]["id"], "vaswani2017attention")
        parsed_csl = parse_csl_json(csl)
        self.assertEqual(len(parsed_csl), 2)
        self.assertEqual(parsed_csl[1].authors[0].last_name, "Brown")

    def test_formatted_citation_styles_and_export(self) -> None:
        apa = format_citation(self.records[0], "apa")
        ieee = format_citation(self.records[0], "ieee")
        mla = format_citation(self.records[0], "mla")
        chicago = format_citation(self.records[0], "chicago")

        self.assertIn("Vaswani, A.", apa)
        self.assertIn("(2017)", apa)
        self.assertIn("A. Vaswani and N. Shazeer", ieee)
        self.assertIn('"Attention Is All You Need."', mla)
        self.assertIn("2017.", chicago)

        with tempfile.TemporaryDirectory() as tmp:
            out = export_citations(self.records, Path(tmp) / "refs.bib", fmt="bibtex")
            self.assertTrue(out.exists())
            reloaded = parse_bibliography_file(out)
            self.assertEqual(len(reloaded), 2)

    def test_consistency_checks_and_manuscript_cross_reference(self) -> None:
        bad_records = [
            PaperRecord(
                paper_id="b1",
                title="MISSING VENUE AND DUPLICATE KEY",
                authors=[Author("Alice Smith"), Author("et al.")],
                year=2021,
                venue="",
                entry_type="article",
                citation_key="smith2020paper",
                doi="bad-doi",
            ),
            PaperRecord(
                paper_id="b2",
                title="Another Paper",
                authors=[Author("Bob Jones")],
                year=2022,
                venue="NeurIPS",
                entry_type="inproceedings",
                citation_key="smith2020paper",
            ),
            PaperRecord(
                paper_id="b3",
                title="Third Paper",
                authors=[Author("Carol Lee")],
                year=2022,
                venue="Advances in Neural Information Processing Systems",
                entry_type="inproceedings",
                citation_key="lee2022third",
            ),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            tex = Path(tmp) / "paper.tex"
            tex.write_text(
                r"We build on \cite{smith2020paper} and \citep{missing2025key}.",
                encoding="utf-8",
            )
            keys = extract_citation_keys_from_manuscript(tex.read_text(encoding="utf-8"))
            self.assertEqual(keys, ["smith2020paper", "missing2025key"])

            report = check_consistency(bad_records, manuscript_paths=[tex])
            codes = {i.code for i in report.issues}
            self.assertIn("DUPLICATE_CITATION_KEY", codes)
            self.assertIn("MISSING_REQUIRED_FIELD", codes)
            self.assertIn("KEY_YEAR_MISMATCH", codes)
            self.assertIn("TITLE_ALL_CAPS", codes)
            self.assertIn("TRUNCATED_AUTHOR_LIST", codes)
            self.assertIn("INVALID_DOI_FORMAT", codes)
            self.assertIn("INCONSISTENT_VENUE_SYNONYM", codes)
            self.assertIn("UNDEFINED_CITATION", codes)
            self.assertIn("UNCITED_ENTRY", codes)
            self.assertFalse(report.is_clean)

            md = format_consistency_report(report)
            self.assertIn("Bibliography Consistency Report", md)
            self.assertIn("UNDEFINED_CITATION", md)


if __name__ == "__main__":
    unittest.main()
