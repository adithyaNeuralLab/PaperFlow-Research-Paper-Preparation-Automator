"""High-level PaperLibrary project manager and end-to-end automation pipeline."""

from __future__ import annotations

from pathlib import Path
import json
from typing import Any

from .ai_nlp import PaperRAGIndex, PaperSummary, RAGAnswer, find_semantically_similar, summarize_paper
from .analytics import CitationGraph, compute_research_analytics
from .annotations import AnnotationStore, Milestone, PDFAnnotation, ResearchProjectTracker, SupervisorFeedback
from .bib_parser import parse_bibliography_file
from .citations import ensure_unique_citation_keys, export_citations
from .consistency import check_consistency, format_consistency_report
from .dedup import detect_duplicate_papers
from .deep_extract import DeepExtractionResult, extract_deep_elements
from .discovery import DiscoveryClient
from .gap_recommender import GapRecommendation, recommend_research_gaps
from .gaps import (
    analyze_coverage_gaps,
    extract_gaps_from_papers,
    format_gaps_report,
    update_gap_status,
    upsert_gap,
)
from .manuscript import (
    analyze_manuscript_quality,
    export_overleaf_bundle,
    generate_literature_review_draft,
    recommend_missing_citations,
)
from .metadata import extract_metadata
from .models import (
    ConsistencyReport,
    DuplicateGroup,
    OrganizationAction,
    PaperRecord,
    ResearchGap,
    utc_now_iso,
)
from .organizer import organize_papers
from .pipeline_runner import CheckpointManager, IncrementalIndex, Profiler, batch_extract_pdfs
from .plugins import AIModelPlugin, PlagiarismCheckerPlugin
from .reports import compute_dashboard_summary, export_interactive_report
from .repro_datasets import ReproducibilityProfile, analyze_datasets_and_benchmarks, extract_reproducibility_profile
from .review_table import enrich_review_fields, export_review_table
from .slr import PRISMAWorkflow, QualityAssessment, QualityChecklist, SLRCriteria
from .storage import BackupManager, EncryptedProjectStore, PrivacyConfig
from .validation import ValidationResult, verify_and_enrich_record
from .versions_alerts import AlertManager, AlertMatch, AlertSubscription, PaperVersionLink, VersionTracker


class PaperLibrary:
    """Persistent workspace managing papers, discovery, RAG Q&A, SLR, annotations, citations, gaps, and reports."""

    def __init__(
        self,
        project_file: str | Path = "paperflow.json",
        passphrase: str | None = None,
    ) -> None:
        self.project_file = Path(project_file)
        self.passphrase = passphrase
        self.papers: list[PaperRecord] = []
        self.gaps: list[ResearchGap] = []
        self.annotations = AnnotationStore()
        self.project_tracker = ResearchProjectTracker()
        self.alert_manager = AlertManager()
        self.privacy = PrivacyConfig()
        self.updated_at: str = utc_now_iso()
        if self.project_file.exists():
            self.load()

    def load(self) -> None:
        """Load library state from project_file (supports plaintext JSON or encrypted .pflow.enc)."""
        if self.passphrase:
            data = EncryptedProjectStore.load_encrypted(self.project_file, self.passphrase)
        else:
            raw_text = self.project_file.read_text(encoding="utf-8")
            data = json.loads(raw_text)
        self.papers = [PaperRecord.from_dict(p) for p in data.get("papers", [])]
        self.gaps = [ResearchGap.from_dict(g) for g in data.get("gaps", [])]
        self.annotations = AnnotationStore(
            [PDFAnnotation.from_dict(a) for a in data.get("annotations", [])]
        )
        self.project_tracker = ResearchProjectTracker(
            milestones=[Milestone.from_dict(m) for m in data.get("milestones", [])],
            feedback=[SupervisorFeedback.from_dict(f) for f in data.get("feedback", [])],
        )
        self.alert_manager = AlertManager(
            [AlertSubscription.from_dict(s) for s in data.get("alerts", [])]
        )
        if "privacy" in data:
            self.privacy = PrivacyConfig.from_dict(data["privacy"])
        self.updated_at = data.get("updated_at", utc_now_iso())

    def save(self, include_full_text: bool = True, auto_backup: bool = False) -> Path:
        """Persist library state to project_file (plaintext JSON or encrypted if passphrase is set)."""
        if auto_backup and self.project_file.exists():
            BackupManager(self.project_file.parent / ".paperflow_backups").create_backup(self.project_file)
        self.updated_at = utc_now_iso()
        payload = {
            "version": "0.2.0",
            "updated_at": self.updated_at,
            "privacy": self.privacy.to_dict(),
            "papers": [p.to_dict(include_full_text=include_full_text) for p in self.papers],
            "gaps": [g.to_dict() for g in self.gaps],
            "annotations": [a.to_dict() for a in self.annotations.annotations],
            "milestones": [m.to_dict() for m in self.project_tracker.milestones],
            "feedback": [f.to_dict() for f in self.project_tracker.feedback],
            "alerts": [s.to_dict() for s in self.alert_manager.subscriptions],
        }
        self.project_file.parent.mkdir(parents=True, exist_ok=True)
        if self.passphrase:
            return EncryptedProjectStore.save_encrypted(payload, self.project_file, self.passphrase)
        self.project_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return self.project_file

    def get_paper(self, paper_or_key: str) -> PaperRecord | None:
        """Look up a paper by paper_id or citation_key."""
        for p in self.papers:
            if p.paper_id == paper_or_key or p.citation_key == paper_or_key:
                return p
        return None

    def add_paper(self, record: PaperRecord, auto_enrich: bool = True) -> PaperRecord:
        """Add or update a PaperRecord in the library."""
        if auto_enrich:
            enrich_review_fields(record)
        for idx, existing in enumerate(self.papers):
            if existing.paper_id == record.paper_id:
                self.papers[idx] = record
                ensure_unique_citation_keys(self.papers)
                return record
        self.papers.append(record)
        ensure_unique_citation_keys(self.papers)
        return record

    def ingest_pdfs(self, source: str | Path, recursive: bool = True, topic: str = "") -> list[PaperRecord]:
        """Ingest a single PDF or directory of PDFs into the library."""
        src = Path(source)
        if not src.exists():
            raise FileNotFoundError(f"Source path not found: {src}")
        if src.is_file():
            pdf_files = [src]
        else:
            pattern = "**/*.pdf" if recursive else "*.pdf"
            pdf_files = sorted(src.glob(pattern))

        added: list[PaperRecord] = []
        for pdf in pdf_files:
            rec = extract_metadata(pdf, topic=topic)
            self.add_paper(rec)
            added.append(rec)
        return added

    def batch_ingest_pdfs(
        self,
        source: str | Path,
        recursive: bool = True,
        topic: str = "",
        max_workers: int = 4,
        incremental: bool = True,
    ) -> dict[str, Any]:
        """Parallel batch PDF ingestion with incremental indexing, checkpointing, and profiling."""
        src = Path(source)
        if not src.exists():
            raise FileNotFoundError(f"Source path not found: {src}")
        pdf_files = [src] if src.is_file() else sorted(src.glob("**/*.pdf" if recursive else "*.pdf"))
        profiler = Profiler()
        idx = IncrementalIndex(self.project_file.parent / ".paperflow_index.json") if incremental else None
        ckpt = CheckpointManager(self.project_file.parent / ".paperflow_checkpoint.json")
        with profiler.track("batch_extract", item_count=len(pdf_files)):
            extracted, errors = batch_extract_pdfs(
                pdf_files,
                topic=topic,
                max_workers=max_workers,
                incremental_index=idx,
                checkpoint=ckpt,
            )
        for rec in extracted:
            self.add_paper(rec)
        if not errors:
            ckpt.clear()
        return {
            "ingested": len(extracted),
            "errors": errors,
            "profile": profiler.summary(),
        }

    def ingest_bibliography(self, bib_path: str | Path) -> list[PaperRecord]:
        """Import records from a .bib, .ris, or CSL-JSON file."""
        imported = parse_bibliography_file(bib_path)
        for rec in imported:
            self.add_paper(rec)
        return imported

    def discover_papers(
        self,
        query: str,
        sources: list[str] | None = None,
        limit_per_source: int = 5,
        auto_import: bool = True,
        client: DiscoveryClient | None = None,
    ) -> list[PaperRecord]:
        """Search academic APIs (Semantic Scholar, Crossref, OpenAlex, arXiv, PubMed) and optionally import."""
        disc = client or DiscoveryClient(privacy=self.privacy)
        found = disc.search(query, sources=sources, limit_per_source=limit_per_source)
        if auto_import:
            for rec in found:
                self.add_paper(rec)
        return found

    def fetch_open_access_pdfs(
        self,
        dest_dir: str | Path,
        client: DiscoveryClient | None = None,
    ) -> list[Path]:
        """Download available open-access PDFs for papers lacking a local source_path."""
        disc = client or DiscoveryClient(privacy=self.privacy)
        downloaded: list[Path] = []
        for rec in self.papers:
            if rec.source_path and Path(rec.source_path).exists():
                continue
            try:
                saved = disc.download_full_text_pdf(rec, dest_dir)
                if saved:
                    downloaded.append(saved)
            except Exception:
                continue
        return downloaded

    def summarize_all(self, ai_model: AIModelPlugin | None = None) -> list[PaperSummary]:
        """Generate structured multi-aspect summaries for all papers in the library."""
        return [summarize_paper(p, ai_model=ai_model) for p in self.papers]

    def extract_deep_all(self) -> list[DeepExtractionResult]:
        """Extract objectives, hypotheses, equations, algorithms, tables, figures, and results."""
        return [extract_deep_elements(p) for p in self.papers]

    def ask(
        self,
        question: str,
        top_k: int = 4,
        ai_model: AIModelPlugin | None = None,
    ) -> RAGAnswer:
        """Ask a question across the entire PDF library using RAG."""
        rag = PaperRAGIndex()
        rag.index_papers(self.papers)
        return rag.ask(question, top_k=top_k, ai_model=ai_model)

    def find_similar(self, paper_or_key: str, top_k: int = 5) -> list[dict[str, Any]]:
        """Find semantically related papers even across different terminology."""
        target = self.get_paper(paper_or_key)
        if not target:
            raise KeyError(f"Paper not found: {paper_or_key}")
        return find_semantically_similar(target, self.papers, top_k=top_k)

    def citation_graph(self) -> CitationGraph:
        """Build the internal citation graph across the library."""
        return CitationGraph.from_papers(self.papers)

    def research_analytics(self) -> dict[str, Any]:
        """Compute author, institution, venue, trend, and collaboration analytics."""
        return compute_research_analytics(self.papers)

    def organize(
        self,
        output_dir: str | Path,
        strategy: str = "year_topic",
        mode: str = "copy",
        dry_run: bool = False,
        skip_duplicates_by_hash: bool = True,
    ) -> list[OrganizationAction]:
        """Organize all PDFs in the library into output_dir."""
        return organize_papers(
            self.papers,
            output_dir=output_dir,
            strategy=strategy,
            mode=mode,
            dry_run=dry_run,
            skip_duplicates_by_hash=skip_duplicates_by_hash,
        )

    def find_duplicates(self, title_threshold: float = 0.86) -> list[DuplicateGroup]:
        """Detect duplicate references across the library."""
        return detect_duplicate_papers(self.papers, title_threshold=title_threshold)

    def deduplicate(self, title_threshold: float = 0.86) -> list[DuplicateGroup]:
        """Detect duplicates and remove non-canonical duplicate records, merging tags/notes/gaps."""
        groups = self.find_duplicates(title_threshold=title_threshold)
        if not groups:
            return []

        by_id = {p.paper_id: p for p in self.papers}
        remove_ids: set[str] = set()

        for grp in groups:
            canon = by_id.get(grp.canonical_id)
            if not canon:
                continue
            for mid in grp.member_ids:
                if mid == grp.canonical_id:
                    continue
                dup = by_id.get(mid)
                if not dup:
                    continue
                if not canon.doi and dup.doi:
                    canon.doi = dup.doi
                if not canon.arxiv_id and dup.arxiv_id:
                    canon.arxiv_id = dup.arxiv_id
                if not canon.abstract and dup.abstract:
                    canon.abstract = dup.abstract
                if not canon.source_path and dup.source_path:
                    canon.source_path = dup.source_path
                    canon.file_hash = dup.file_hash
                for kw in dup.keywords:
                    if kw not in canon.keywords:
                        canon.keywords.append(kw)
                for tag in dup.tags:
                    if tag not in canon.tags:
                        canon.tags.append(tag)
                if dup.notes and dup.notes not in canon.notes:
                    canon.notes = f"{canon.notes}\n{dup.notes}".strip()
                for gap in self.gaps:
                    if mid in gap.related_paper_ids:
                        gap.related_paper_ids = [
                            grp.canonical_id if pid == mid else pid for pid in gap.related_paper_ids
                        ]
                        gap.related_paper_ids = list(dict.fromkeys(gap.related_paper_ids))
                remove_ids.add(mid)

        self.papers = [p for p in self.papers if p.paper_id not in remove_ids]
        ensure_unique_citation_keys(self.papers)
        return groups

    def export_citations(self, output_path: str | Path, fmt: str = "bibtex") -> Path:
        """Generate a citation file in any supported format."""
        return export_citations(self.papers, output_path=output_path, fmt=fmt)

    def check_consistency(
        self,
        manuscript_paths: list[str | Path] | None = None,
    ) -> ConsistencyReport:
        """Run bibliography consistency checks on the library."""
        return check_consistency(self.papers, manuscript_paths=manuscript_paths)

    def validate_bibliography(self, http_get: Any = None) -> list[ValidationResult]:
        """Validate DOIs, normalize authors/venues, and complete missing fields via Crossref."""
        results = [
            verify_and_enrich_record(p, http_get=http_get, privacy=self.privacy)
            for p in self.papers
        ]
        ensure_unique_citation_keys(self.papers)
        return results

    def discover_gaps(self, merge: bool = True) -> list[ResearchGap]:
        """Extract candidate research gaps from library papers."""
        discovered = extract_gaps_from_papers(self.papers)
        if merge:
            for gap in discovered:
                upsert_gap(self.gaps, gap)
        return discovered

    def recommend_gaps(self, max_recommendations: int = 10, merge_to_tracker: bool = False) -> list[GapRecommendation]:
        """Recommend unexplored methodology/dataset/domain/metric combinations."""
        recs = recommend_research_gaps(self.papers, max_recommendations=max_recommendations)
        if merge_to_tracker:
            for rec in recs:
                upsert_gap(self.gaps, rec.to_research_gap())
        return recs

    def add_gap(self, gap: ResearchGap) -> ResearchGap:
        """Add or update a manually defined research gap."""
        upsert_gap(self.gaps, gap)
        return gap

    def set_gap_status(self, gap_id: str, status: str) -> ResearchGap:
        """Update status of a tracked gap."""
        return update_gap_status(self.gaps, gap_id=gap_id, status=status)

    def analyze_coverage(self) -> dict[str, object]:
        """Return topic, year, methodology, and dataset coverage statistics."""
        return analyze_coverage_gaps(self.papers)

    def export_gaps_report(self, output_path: str | Path, fmt: str = "markdown") -> Path:
        """Export tracked research gaps and coverage summary to Markdown or JSON."""
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        coverage = self.analyze_coverage()
        if fmt.lower() == "json":
            content = json.dumps(
                {"coverage": coverage, "gaps": [g.to_dict() for g in self.gaps]},
                indent=2,
                ensure_ascii=False,
            ) + "\n"
        else:
            content = format_gaps_report(self.gaps, coverage=coverage)
        out.write_text(content, encoding="utf-8")
        return out

    def export_review_table(
        self,
        output_path: str | Path,
        fmt: str = "markdown",
        sort_by: str = "year",
        descending: bool = True,
    ) -> Path:
        """Produce a structured literature-review table in markdown, csv, latex, html, or json."""
        return export_review_table(
            self.papers,
            output_path=output_path,
            fmt=fmt,
            sort_by=sort_by,
            descending=descending,
        )

    def run_slr_prisma(self, criteria: SLRCriteria | None = None) -> PRISMAWorkflow:
        """Execute a PRISMA systematic literature review screening workflow."""
        wf = PRISMAWorkflow(criteria=criteria)
        wf.run_selection(self.papers)
        return wf

    def assess_quality(self, checklist: QualityChecklist | None = None) -> list[QualityAssessment]:
        """Assess all papers against the configured quality checklist."""
        qc = checklist or QualityChecklist()
        return [qc.assess_paper(p) for p in self.papers]

    def analyze_manuscript(
        self,
        manuscript_path: str | Path,
        keywords: list[str] | None = None,
        plagiarism_plugin: PlagiarismCheckerPlugin | None = None,
    ) -> dict[str, Any]:
        """Run comprehensive manuscript quality & missing-citation analysis."""
        text = Path(manuscript_path).read_text(encoding="utf-8")
        quality = analyze_manuscript_quality(
            text, records=self.papers, keywords=keywords, plagiarism_plugin=plagiarism_plugin
        )
        missing_cites = recommend_missing_citations(text, self.papers)
        return {"quality": quality, "missing_citation_recommendations": missing_cites}

    def export_overleaf(
        self,
        tex_path: str | Path,
        output_path: str | Path,
        as_zip: bool = True,
    ) -> Path:
        """Export an Overleaf-ready directory or zip bundle synced with library BibTeX."""
        tex_content = Path(tex_path).read_text(encoding="utf-8")
        return export_overleaf_bundle(tex_content, self.papers, output_path, as_zip=as_zip)

    def generate_review_draft(
        self,
        group_by: str = "topic",
        citation_style: str = "latex",
        ai_model: AIModelPlugin | None = None,
    ) -> str:
        """Generate an automated literature-review prose draft with citation traceability."""
        return generate_literature_review_draft(
            self.papers, group_by=group_by, citation_style=citation_style, ai_model=ai_model
        )

    def track_reproducibility(self) -> list[ReproducibilityProfile]:
        """Extract and compute reproducibility scores across the library."""
        return [extract_reproducibility_profile(p) for p in self.papers]

    def benchmark_analytics(self) -> dict[str, Any]:
        """Analyze datasets, emerging benchmarks, metrics, and comparative opportunities."""
        return analyze_datasets_and_benchmarks(self.papers)

    def track_versions(self) -> dict[str, list[PaperVersionLink]]:
        """Group paper versions (preprints, conference, journal, corrections, retractions)."""
        return VersionTracker.group_versions(self.papers)

    def check_alerts(self, candidate_papers: list[PaperRecord] | None = None) -> list[AlertMatch]:
        """Match saved alert subscriptions against candidate papers (or library papers)."""
        return self.alert_manager.match_papers(candidate_papers if candidate_papers is not None else self.papers)

    def dashboard_summary(self) -> dict[str, Any]:
        """Return personalized research dashboard KPIs and analytics."""
        return compute_dashboard_summary(self.papers, gaps=self.gaps, tracker=self.project_tracker)

    def export_html_report(self, output_path: str | Path, title: str = "PaperFlow Interactive Research Report") -> Path:
        """Export a self-contained interactive HTML report with charts, network graph, and gap heatmap."""
        return export_interactive_report(
            self.papers,
            output_path=output_path,
            gaps=self.gaps,
            tracker=self.project_tracker,
            title=title,
        )

    def run_pipeline(
        self,
        pdf_dir: str | Path,
        output_dir: str | Path,
        strategy: str = "year_topic",
        organize_mode: str = "copy",
        deduplicate_library: bool = False,
        manuscript_paths: list[str | Path] | None = None,
    ) -> dict[str, object]:
        """Run the full PaperFlow preparation pipeline end-to-end."""
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)

        ingested = self.ingest_pdfs(pdf_dir)
        duplicates = self.deduplicate() if deduplicate_library else self.find_duplicates()
        org_actions = self.organize(out / "organized_pdfs", strategy=strategy, mode=organize_mode)
        bib_path = self.export_citations(out / "references.bib", fmt="bibtex")
        csl_path = self.export_citations(out / "references.json", fmt="csl-json")
        report = self.check_consistency(manuscript_paths=manuscript_paths)
        report_path = out / "consistency_report.md"
        report_path.write_text(format_consistency_report(report), encoding="utf-8")

        self.discover_gaps(merge=True)
        gaps_path = self.export_gaps_report(out / "research_gaps.md", fmt="markdown")
        review_md_path = self.export_review_table(out / "literature_review.md", fmt="markdown")
        review_csv_path = self.export_review_table(out / "literature_review.csv", fmt="csv")
        html_report_path = self.export_html_report(out / "interactive_report.html")
        self.save()

        return {
            "ingested_count": len(ingested),
            "total_papers": len(self.papers),
            "duplicate_groups": len(duplicates),
            "organized_actions": len(org_actions),
            "consistency_errors": report.error_count,
            "consistency_warnings": report.warning_count,
            "gaps_tracked": len(self.gaps),
            "artifacts": {
                "project_file": str(self.project_file),
                "bibtex": str(bib_path),
                "csl_json": str(csl_path),
                "consistency_report": str(report_path),
                "research_gaps": str(gaps_path),
                "review_table_md": str(review_md_path),
                "review_table_csv": str(review_csv_path),
                "interactive_html": str(html_report_path),
            },
        }
