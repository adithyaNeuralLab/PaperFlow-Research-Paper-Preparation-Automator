"""Tests for PDF reading and academic metadata extraction."""

from pathlib import Path
import tempfile
import unittest

from paperflow.metadata import extract_metadata, generate_citation_key, parse_authors_string
from paperflow.pdf_reader import read_pdf
from tests.helpers import create_synthetic_pdf


class TestPDFAndMetadata(unittest.TestCase):
    def test_read_compressed_pdf_with_info_and_xmp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "Vaswani_2017_Attention.pdf"
            create_synthetic_pdf(
                pdf,
                lines=[
                    "Attention Is All You Need",
                    "Ashish Vaswani, Noam Shazeer, Niki Parmar",
                    "Published in NeurIPS 2017",
                    "Abstract",
                    "The dominant sequence transduction models are based on complex recurrent networks.",
                    "However, sequential computation limits parallelization across training examples.",
                    "1. Introduction",
                    "Recurrent models factor computation along symbol positions.",
                    "References",
                    "[1] Bahdanau et al. Neural Machine Translation. ICLR 2015.",
                    "[2] Hochreiter and Schmidhuber. Long Short-Term Memory. 1997.",
                ],
                title="Attention Is All You Need",
                author="Ashish Vaswani; Noam Shazeer; Niki Parmar",
                keywords="Transformers, Self-Attention, NLP",
                creation_date="D:20170612100000Z",
                compress=True,
                xmp_doi="10.5555/3295222.3295349",
            )

            raw = read_pdf(pdf)
            self.assertEqual(raw.page_count, 1)
            self.assertEqual(raw.info["Title"], "Attention Is All You Need")
            self.assertEqual(raw.xmp["doi"], "10.5555/3295222.3295349")
            self.assertIn("sequence transduction models", raw.text)

            rec = extract_metadata(pdf)
            self.assertEqual(rec.title, "Attention Is All You Need")
            self.assertEqual(rec.year, 2017)
            self.assertEqual(len(rec.authors), 3)
            self.assertEqual(rec.authors[0].last_name, "Vaswani")
            self.assertEqual(rec.doi, "10.5555/3295222.3295349")
            self.assertEqual(rec.venue, "NeurIPS 2017")
            self.assertEqual(rec.entry_type, "inproceedings")
            self.assertIn("Transformers", rec.keywords)
            self.assertEqual(len(rec.references), 2)
            self.assertEqual(rec.citation_key, "vaswani2017attention")

    def test_uncompressed_pdf_heuristic_extraction_without_info(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "2305.12345.pdf"
            create_synthetic_pdf(
                pdf,
                lines=[
                    "Scaling Sparse Mixture Models",
                    "Jane Doe, John Smith",
                    "arXiv:2305.12345v2",
                    "Abstract",
                    "We study sparse routing on ImageNet and achieve state-of-the-art accuracy.",
                    "Keywords: Mixture of Experts, Scaling",
                ],
                compress=False,
            )

            rec = extract_metadata(pdf)
            self.assertEqual(rec.title, "Scaling Sparse Mixture Models")
            self.assertEqual(rec.arxiv_id, "2305.12345v2")
            self.assertEqual(rec.year, 2023)
            self.assertEqual([a.last_name for a in rec.authors], ["Doe", "Smith"])
            self.assertIn("ImageNet", rec.abstract)
            self.assertIn("Mixture of Experts", rec.keywords)

    def test_parse_authors_and_citation_key_collision(self) -> None:
        authors = parse_authors_string("Alice Smith, Bob Jones, and Carol Lee")
        self.assertEqual([a.last_name for a in authors], ["Smith", "Jones", "Lee"])
        key = generate_citation_key(
            extract_metadata_record := type("R", (), {"first_author_last_name": "Smith", "year": 2022, "title": "The Deep Learning Survey"})(),
            existing_keys={"smith2022deep"},
        )
        self.assertEqual(key, "smith2022deepa")
        self.assertIsNotNone(extract_metadata_record)


if __name__ == "__main__":
    unittest.main()
