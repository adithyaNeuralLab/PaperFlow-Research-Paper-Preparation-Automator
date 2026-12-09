# PaperFlow – Research Paper Preparation Automator

**PaperFlow (v0.2.0)** is a zero-dependency Python package, extensible research automation suite, CLI tool, and lightweight web dashboard for the complete academic research workflow.

## Key Capabilities

### Core PDF & Bibliography Automation
- **PDF Organization (`paperflow.organizer`)**: Organizes PDFs by `year_topic`, `topic_year`, `year`, `topic`, `author`, `venue`, or `flat` with sanitized `Author_Year_Title.pdf` naming, collision handling, `copy`/`move`/`dry_run`, and duplicate-hash skipping.
- **Metadata & Content Extraction (`paperflow.pdf_reader`, `paperflow.metadata`, `paperflow.deep_extract`)**: Pure-Python PDF reader (Info dict, XMP, `FlateDecode` streams, optional `pypdf`) plus deep extraction of problem statements, research objectives, contributions, hypotheses, algorithms, mathematical equations, experimental results, tables, figures, captions, references, and pluggable **OCR** (`tesseract` + `pdftoppm` or `OCRPlugin`) for scanned PDFs.
- **Bibliography Importers (`paperflow.bib_parser`)**: Parses `.bib` (BibTeX), `.ris` (RIS), and `.json` (CSL-JSON).
- **Duplicate Reference Detection (`paperflow.dedup`)**: Multi-stage detection via SHA-256 hash, normalized DOI, arXiv ID, and fuzzy title + author + year similarity.
- **Citation Generation & Custom Templates (`paperflow.citations`)**: Exports **BibTeX**, **RIS**, **CSL-JSON**, **APA**, **IEEE**, **MLA**, **Chicago**, **Vancouver**, **Harvard**, **ACM**, **Nature**, **Springer**, **Elsevier**, and custom institutional/journal templates (`register_citation_template`).
- **Consistency Checking & Crossref Validation (`paperflow.consistency`, `paperflow.validation`)**: Audits required fields, duplicate keys, venue synonyms, manuscript `\cite{}`/`[@key]` cross-references, DOI resolution, Crossref metadata verification, author-name normalization, and journal abbreviation expansion.

### Discovery, AI NLP, Analytics & Knowledge Synthesis
- **Academic Discovery & Open-Access Retrieval (`paperflow.discovery`)**: Integrates **Semantic Scholar**, **Crossref**, **OpenAlex**, **arXiv**, and **PubMed** APIs to search and import papers, author profiles, citation counts, and open-access PDFs.
- **AI-Powered Summarization, Semantic Similarity & RAG Q&A (`paperflow.ai_nlp`)**: Structured multi-aspect summaries (`objectives`, `problem_statement`, `proposed_methodology`, `datasets`, `experimental_setup`, `results`, `limitations`, `future_scope`), cross-terminology semantic similarity detection, and library-wide Retrieval-Augmented Generation (RAG) Q&A with grounded source citations (supports pure-Python extractive/TF-IDF fallback or custom `AIModelPlugin`).
- **Citation Network & Research Analytics (`paperflow.analytics`)**: Forward/backward citation tracking, co-citation matrix, bibliographic coupling, PageRank influential-paper ranking, leading authors, institutions, publication trends, venues, and collaboration networks.
- **Research Gap Tracking & Recommender (`paperflow.gaps`, `paperflow.gap_recommender`)**: Automated limitation extraction, coverage analysis, status tracking (`open`/`in_progress`/`addressed`), and an intelligent cross-paper gap recommendation engine identifying unexplored `methodology × dataset × domain × evaluation` combinations.
- **Structured Literature-Review Tables & Draft Generator (`paperflow.review_table`, `paperflow.manuscript`)**: Synthesis tables exported to **Markdown**, **CSV**, **LaTeX**, **HTML**, and **JSON**, plus an automated literature-review prose draft generator with inline citation traceability.

### SLR, Manuscript Quality, Reproducibility, Storage & Visualization
- **Systematic Literature Review (SLR) (`paperflow.slr`)**: PRISMA 2020 workflow (`identification`, `duplicates_removed`, `screened`, `eligible`, `included`, `excluded`) with inclusion/exclusion criteria, Mermaid & SVG PRISMA flow diagrams, and configurable quality assessment checklists.
- **Timeline, Project Management & PDF Annotations (`paperflow.annotations`)**: Reading status tracking, milestones, deadlines, supervisor feedback, and searchable PDF highlights, bookmarks, comments, and sticky notes.
- **LaTeX / Overleaf & Manuscript Quality (`paperflow.manuscript`)**: Overleaf-compatible `.zip`/directory export, bibliography sync, automatic citation insertion, journal template validation (`IEEEtran`, `acmart`, `springer`, `elsevier`), abstract/section/recency/readability/grammar audits, missing-citation recommendations, and pluggable plagiarism checks.
- **Reproducibility, Benchmarks, Versions & Alerts (`paperflow.repro_datasets`, `paperflow.versions_alerts`)**: Tracks Git repos, code/data availability, hyperparameters, benchmarks, comparative experiment opportunities, paper version lineage (preprints, conference, journal extensions, corrections, retractions), and saved topic/author/gap alerts.
- **Enterprise Infrastructure & Web Dashboard (`paperflow.plugins`, `paperflow.pipeline_runner`, `paperflow.storage`, `paperflow.reports`, `paperflow.web_ui`)**: Plugin registry, parallel batch extraction, incremental indexing, caching, checkpoint recovery, profiling, structured logging, PBKDF2+SHA-256-CTR+HMAC encrypted local storage, privacy controls, backups, multi-project workspaces, interactive HTML reports (charts, citation graph, gap heatmap), and a lightweight web dashboard (`paperflow serve`).

## Installation

Requires Python 3.10+. Core functionality and the CLI require zero third-party dependencies.

```bash
pip install paperflow-automator
```

With optional PDF parser enhancement (`pypdf`):

```bash
pip install "paperflow-automator[pdf]"
```

Or install from source:

```bash
git clone https://github.com/adithyaNeuralLab/PaperFlow-Research-Paper-Preparation-Automator.git
cd PaperFlow-Research-Paper-Preparation-Automator
pip install -e .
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

# Ask questions across your entire PDF library (RAG)
answer = lib.ask("Which datasets are used to evaluate sparse transformers?")
print(answer.answer)

# Recommend unexplored research gaps across methodology x dataset x domain
recs = lib.recommend_gaps()

# Generate an interactive HTML dashboard report
lib.export_html_report("prepared_paper/interactive_report.html")
```

### Command-Line Interface

```bash
# Full pipeline
paperflow pipeline papers_inbox/ prepared_paper/ --deduplicate --manuscript draft.tex

# Discovery, RAG Q&A, Analytics & SLR
paperflow discover "retrieval augmented generation" --sources arxiv crossref --limit 5
paperflow summarize
paperflow ask "What are the main scalability limitations?"
paperflow network
paperflow analytics
paperflow gaps recommend --merge
paperflow slr --min-year 2020 --mermaid-out prisma.mmd
paperflow quality
paperflow manuscript draft.tex --overleaf-zip overleaf_bundle.zip
paperflow draft-review literature_review_draft.md
paperflow validate --offline
paperflow cite refs_vancouver.txt --format vancouver
paperflow html-report interactive_report.html
paperflow serve --port 8765
```

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## License

MIT License — see [LICENSE](LICENSE).
