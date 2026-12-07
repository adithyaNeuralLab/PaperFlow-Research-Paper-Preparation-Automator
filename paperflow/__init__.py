"""PaperFlow – Research Paper Preparation Automator."""

from .bib_parser import parse_bibliography_file, parse_bibtex, parse_csl_json, parse_ris
from .citations import ensure_unique_citation_keys, export_citations, format_citation, to_bibtex, to_csl_json, to_ris
from .consistency import check_consistency, extract_citation_keys_from_manuscript, format_consistency_report
from .dedup import detect_duplicate_papers, detect_duplicate_reference_strings, title_similarity
from .gaps import analyze_coverage_gaps, extract_gaps_from_papers, format_gaps_report
from .library import PaperLibrary
from .metadata import extract_metadata, extract_metadata_from_raw, generate_citation_key
from .models import (
    Author,
    ConsistencyIssue,
    ConsistencyReport,
    DuplicateGroup,
    OrganizationAction,
    PaperRecord,
    ResearchGap,
    ReviewRow,
)
from .organizer import build_target_filename, organize_papers
from .pdf_reader import RawPDFContent, read_pdf
from .review_table import (
    build_review_rows,
    enrich_review_fields,
    export_review_table,
    render_review_table_csv,
    render_review_table_html,
    render_review_table_latex,
    render_review_table_markdown,
)

__version__ = "0.1.0"

__all__ = [
    "Author",
    "ConsistencyIssue",
    "ConsistencyReport",
    "DuplicateGroup",
    "OrganizationAction",
    "PaperLibrary",
    "PaperRecord",
    "RawPDFContent",
    "ResearchGap",
    "ReviewRow",
    "analyze_coverage_gaps",
    "build_review_rows",
    "build_target_filename",
    "check_consistency",
    "detect_duplicate_papers",
    "detect_duplicate_reference_strings",
    "enrich_review_fields",
    "ensure_unique_citation_keys",
    "export_citations",
    "export_review_table",
    "extract_citation_keys_from_manuscript",
    "extract_gaps_from_papers",
    "extract_metadata",
    "extract_metadata_from_raw",
    "format_citation",
    "format_consistency_report",
    "format_gaps_report",
    "generate_citation_key",
    "organize_papers",
    "parse_bibliography_file",
    "parse_bibtex",
    "parse_csl_json",
    "parse_ris",
    "read_pdf",
    "render_review_table_csv",
    "render_review_table_html",
    "render_review_table_latex",
    "render_review_table_markdown",
    "title_similarity",
    "to_bibtex",
    "to_csl_json",
    "to_ris",
]
