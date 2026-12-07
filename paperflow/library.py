"""High-level PaperLibrary project manager and end-to-end automation pipeline."""

from __future__ import annotations

from pathlib import Path
import json

from .bib_parser import parse_bibliography_file
from .citations import ensure_unique_citation_keys, export_citations
from .consistency import check_consistency, format_consistency_report
from .dedup import detect_duplicate_papers
from .gaps import (
    analyze_coverage_gaps,
    extract_gaps_from_papers,
    format_gaps_report,
    update_gap_status,
    upsert_gap,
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
from .review_table import enrich_review_fields, export_review_table


class PaperLibrary:
    """Persistent workspace managing papers, citations, consistency, gaps, and review tables."""

    def __init__(self, project_file: str | Path = "paperflow.json") -> None:
        self.project_file = Path(project_file)
        self.papers: list[PaperRecord] = []
        self.gaps: list[ResearchGap] = []
        self.updated_at: str = utc_now_iso()
        if self.project_file.exists():
            self.load()

    def load(self) -> None:
        """Load library state from project_file."""
        data = json.loads(self.project_file.read_text(encoding="utf-8"))
        self.papers = [PaperRecord.from_dict(p) for p in data.get("papers", [])]
        self.gaps = [ResearchGap.from_dict(g) for g in data.get("gaps", [])]
        self.updated_at = data.get("updated_at", utc_now_iso())

    def save(self, include_full_text: bool = True) -> Path:
        """Persist library state to project_file."""
        self.updated_at = utc_now_iso()
        payload = {
            "version": "0.1.0",
            "updated_at": self.updated_at,
            "papers": [p.to_dict(include_full_text=include_full_text) for p in self.papers],
            "gaps": [g.to_dict() for g in self.gaps],
        }
        self.project_file.parent.mkdir(parents=True, exist_ok=True)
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

    def ingest_bibliography(self, bib_path: str | Path) -> list[PaperRecord]:
        """Import records from a .bib, .ris, or CSL-JSON file."""
        imported = parse_bibliography_file(bib_path)
        for rec in imported:
            self.add_paper(rec)
        return imported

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
                # Merge supplementary metadata into canonical record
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
                # Remap gap links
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
        """Generate a citation file (bibtex, ris, csl-json, apa, ieee, mla, chicago)."""
        return export_citations(self.papers, output_path=output_path, fmt=fmt)

    def check_consistency(
        self,
        manuscript_paths: list[str | Path] | None = None,
    ) -> ConsistencyReport:
        """Run bibliography consistency checks on the library."""
        return check_consistency(self.papers, manuscript_paths=manuscript_paths)

    def discover_gaps(self, merge: bool = True) -> list[ResearchGap]:
        """Extract candidate research gaps from library papers."""
        discovered = extract_gaps_from_papers(self.papers)
        if merge:
            for gap in discovered:
                upsert_gap(self.gaps, gap)
        return discovered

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
            },
        }
