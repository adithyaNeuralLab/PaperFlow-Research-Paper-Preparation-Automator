# PaperFlow – Research Paper Preparation Automator

**PaperFlow** is a zero-dependency Python package and CLI tool designed to automate the end-to-end research paper preparation workflow — from organizing raw PDFs to producing publication-ready bibliographies, consistency audits, research gap trackers, and structured literature-review synthesis tables.

## Key Features

1. **PDF Organization (`paperflow.organizer`)**
   - Organizes research PDFs into structured hierarchies (`year_topic`, `topic_year`, `year`, `topic`, `author`, `venue`, or `flat`).
   - Generates clean canonical filenames (`Author_Year_ShortTitle.pdf`), handles naming collisions safely, supports `copy` / `move` / `dry_run`, and skips exact SHA-256 duplicates.

2. **Metadata Extraction (`paperflow.pdf_reader`, `paperflow.metadata`, `paperflow.bib_parser`)**
   - Built-in pure-Python PDF parser extracting PDF Info dictionaries, embedded XMP packets, SHA-256 hashes, page counts, and `FlateDecode` or uncompressed content streams (with optional `pypdf` enhancement).
   - Heuristic extraction of title, authors, publication year, DOI, arXiv ID, venue, abstract, keywords, and reference lists, plus filename fallback hints.
   - Imports existing `.bib` (BibTeX), `.ris` (RIS), and `.json` (CSL-JSON) bibliography files.

3. **Duplicate Reference Detection (`paperflow.dedup`)**
   - Multi-stage duplicate clustering using SHA-256 file hashes, normalized DOIs, arXiv IDs, and blended fuzzy title + author + year matching.
   - Automatically selects the richest canonical record and merges tags, notes, identifiers, and gap links.
   - Also detects duplicate raw reference strings.

4. **Citation Generation (`paperflow.citations`)**
   - Deterministic, collision-free citation keys (`vaswani2017attention`).
   - Exports **BibTeX** (`.bib` with acronym bracing & LaTeX escaping), **RIS** (`.ris`), **CSL-JSON** (`.json`), and formatted **APA**, **IEEE**, **MLA**, and **Chicago** reference lists.

5. **Bibliography Consistency Checking (`paperflow.consistency`)**
   - Audits missing required fields per entry type (`@article`, `@inproceedings`, `@book`, etc.), duplicate citation keys, invalid DOIs, implausible years, key-year mismatches, ALL-CAPS/lowercase titles, truncated `et al.` author lists, and inconsistent venue naming/synonyms (e.g., `NeurIPS` vs `Advances in Neural Information Processing Systems`).
   - Cross-checks LaTeX (`\cite{...}`, `\citep{...}`, `\citet{...}`) and Pandoc Markdown (`[@key]`) manuscripts to flag undefined citation keys and uncited bibliography entries.

6. **Research Gap Tracking (`paperflow.gaps`)**
   - Automatically discovers candidate research gaps and limitations from paper abstracts and bodies, classifying them across `methodology`, `dataset`, `evaluation`, `scalability`, `theory`, and `domain`.
   - Tracks manual and auto-discovered gaps (`open`, `in_progress`, `addressed`), analyzes topic/year/dataset coverage, and exports Markdown or JSON reports.

7. **Structured Literature-Review Tables (`paperflow.review_table`)**
   - Auto-enriches and compares papers across `citation_key`, `authors`, `year`, `venue`, `title`, `methodology`, `datasets`, `metrics`, `key_findings`, and `limitations`.
   - Exports synthesis tables to **Markdown**, **CSV**, **LaTeX** (`tabular`), **HTML**, and **JSON**.

## Installation

Requires Python 3.10+. Core functionality uses only the Python standard library.

```bash
git clone https://github.com/adithyaNeuralLab/PaperFlow-Research-Paper-Preparation-Automator.git
cd PaperFlow-Research-Paper-Preparation-Automator
pip install -e .
```

Optional PDF backend enhancement (`pypdf`):

```bash
pip install -e ".[pdf]"
```

## Quick Start

### Python API

```python
from paperflow import PaperLibrary

lib = PaperLibrary("paperflow.json")
summary = lib.run_pipeline(
    pdf_dir="papers_inbox/",
    output_dir="prepared_paper/",
    strategy="year_topic",
    deduplicate_library=True,
    manuscript_paths=["manuscript.tex"],
)
print(summary)
```

### Command-Line Interface

```bash
# Run the full end-to-end pipeline
paperflow pipeline papers_inbox/ prepared_paper/ --deduplicate --manuscript draft.tex

# Or run individual stages
paperflow init
paperflow ingest papers_inbox/ --topic "Transformers"
paperflow ingest existing_refs.bib
paperflow dedup --merge
paperflow organize prepared_paper/pdfs --strategy year_topic
paperflow cite prepared_paper/references.bib --format bibtex
paperflow cite prepared_paper/references_apa.txt --format apa
paperflow check --manuscript draft.tex --output prepared_paper/consistency_report.md
paperflow gaps discover
paperflow gaps add --title "Low-resource multilingual evaluation" --category domain --priority high
paperflow gaps export prepared_paper/research_gaps.md
paperflow review-table prepared_paper/literature_review.md --format markdown
paperflow review-table prepared_paper/literature_review.tex --format latex
paperflow status
```

## Project Structure

```text
paperflow/
├── __init__.py       # Public API exports
├── __main__.py       # `python -m paperflow` entry point
├── models.py         # Core dataclasses and normalization utilities
├── pdf_reader.py     # Pure-Python PDF reader (+ optional pypdf support)
├── metadata.py       # Academic metadata extraction & citation key generation
├── bib_parser.py     # BibTeX, RIS, and CSL-JSON importers
├── organizer.py      # PDF organization and filename sanitization
├── dedup.py          # Exact & fuzzy duplicate paper/reference detection
├── citations.py      # BibTeX, RIS, CSL-JSON, APA, IEEE, MLA, Chicago exporters
├── consistency.py    # Bibliography & manuscript citation consistency checker
├── gaps.py           # Research gap extraction, tracking, and coverage analysis
├── review_table.py   # Structured literature-review table builders & exporters
├── library.py        # Persistent PaperLibrary project & pipeline manager
└── cli.py            # Command-line interface
tests/                # Unit & end-to-end integration tests
```

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## License

MIT License — see [LICENSE](LICENSE).
