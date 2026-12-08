"""PaperFlow – Research Paper Preparation Automator."""

from .ai_nlp import PaperRAGIndex, PaperSummary, RAGAnswer, find_semantically_similar, semantic_similarity, summarize_paper
from .analytics import CitationGraph, compute_research_analytics
from .annotations import AnnotationStore, Milestone, PDFAnnotation, ResearchProjectTracker, SupervisorFeedback
from .bib_parser import parse_bibliography_file, parse_bibtex, parse_csl_json, parse_ris
from .citations import (
    ensure_unique_citation_keys,
    export_citations,
    format_citation,
    format_with_template,
    register_citation_template,
    to_bibtex,
    to_csl_json,
    to_ris,
)
from .consistency import check_consistency, extract_citation_keys_from_manuscript, format_consistency_report
from .dedup import detect_duplicate_papers, detect_duplicate_reference_strings, title_similarity
from .deep_extract import DeepExtractionResult, extract_deep_elements, is_scanned_pdf, run_ocr_on_pdf
from .discovery import AuthorProfile, DiscoveryClient
from .gap_recommender import GapRecommendation, build_coverage_matrix, recommend_research_gaps
from .gaps import analyze_coverage_gaps, extract_gaps_from_papers, format_gaps_report
from .library import PaperLibrary
from .manuscript import (
    analyze_manuscript_quality,
    export_overleaf_bundle,
    generate_literature_review_draft,
    insert_citations,
    recommend_missing_citations,
    sync_latex_bibliography,
    validate_latex_template,
)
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
from .pipeline_runner import CheckpointManager, IncrementalIndex, Profiler, ResponseCache, batch_extract_pdfs
from .plugins import PluginRegistry, default_registry, register_citation_formatter, register_plugin
from .reports import compute_dashboard_summary, export_interactive_report, render_interactive_html_report
from .repro_datasets import ReproducibilityProfile, analyze_datasets_and_benchmarks, extract_reproducibility_profile
from .review_table import (
    build_review_rows,
    enrich_review_fields,
    export_review_table,
    render_review_table_csv,
    render_review_table_html,
    render_review_table_latex,
    render_review_table_markdown,
)
from .slr import PRISMAWorkflow, QualityAssessment, QualityChecklist, SLRCriteria
from .storage import BackupManager, EncryptedProjectStore, PrivacyConfig, WorkspaceManager
from .validation import ValidationResult, normalize_author_name, normalize_venue_name, verify_and_enrich_record
from .versions_alerts import AlertManager, AlertMatch, AlertSubscription, PaperVersionLink, VersionTracker
from .web_ui import PaperFlowWebServer

__version__ = "0.2.0"

__all__ = [
    "AlertManager",
    "AlertMatch",
    "AlertSubscription",
    "AnnotationStore",
    "Author",
    "AuthorProfile",
    "BackupManager",
    "CheckpointManager",
    "CitationGraph",
    "ConsistencyIssue",
    "ConsistencyReport",
    "DeepExtractionResult",
    "DiscoveryClient",
    "DuplicateGroup",
    "EncryptedProjectStore",
    "GapRecommendation",
    "IncrementalIndex",
    "Milestone",
    "OrganizationAction",
    "PDFAnnotation",
    "PRISMAWorkflow",
    "PaperFlowWebServer",
    "PaperLibrary",
    "PaperRAGIndex",
    "PaperRecord",
    "PaperSummary",
    "PaperVersionLink",
    "PluginRegistry",
    "PrivacyConfig",
    "Profiler",
    "QualityAssessment",
    "QualityChecklist",
    "RAGAnswer",
    "RawPDFContent",
    "ReproducibilityProfile",
    "ResearchGap",
    "ResearchProjectTracker",
    "ResponseCache",
    "ReviewRow",
    "SLRCriteria",
    "SupervisorFeedback",
    "ValidationResult",
    "VersionTracker",
    "WorkspaceManager",
    "analyze_coverage_gaps",
    "analyze_datasets_and_benchmarks",
    "analyze_manuscript_quality",
    "batch_extract_pdfs",
    "build_coverage_matrix",
    "build_review_rows",
    "build_target_filename",
    "check_consistency",
    "compute_dashboard_summary",
    "compute_research_analytics",
    "default_registry",
    "detect_duplicate_papers",
    "detect_duplicate_reference_strings",
    "enrich_review_fields",
    "ensure_unique_citation_keys",
    "export_citations",
    "export_interactive_report",
    "export_overleaf_bundle",
    "export_review_table",
    "extract_citation_keys_from_manuscript",
    "extract_deep_elements",
    "extract_gaps_from_papers",
    "extract_metadata",
    "extract_metadata_from_raw",
    "extract_reproducibility_profile",
    "find_semantically_similar",
    "format_citation",
    "format_consistency_report",
    "format_gaps_report",
    "format_with_template",
    "generate_citation_key",
    "generate_literature_review_draft",
    "insert_citations",
    "is_scanned_pdf",
    "normalize_author_name",
    "normalize_venue_name",
    "organize_papers",
    "parse_bibliography_file",
    "parse_bibtex",
    "parse_csl_json",
    "parse_ris",
    "read_pdf",
    "recommend_missing_citations",
    "recommend_research_gaps",
    "register_citation_formatter",
    "register_citation_template",
    "register_plugin",
    "render_interactive_html_report",
    "render_review_table_csv",
    "render_review_table_html",
    "render_review_table_latex",
    "render_review_table_markdown",
    "run_ocr_on_pdf",
    "semantic_similarity",
    "summarize_paper",
    "sync_latex_bibliography",
    "title_similarity",
    "to_bibtex",
    "to_csl_json",
    "to_ris",
    "validate_latex_template",
    "verify_and_enrich_record",
]
