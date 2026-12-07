"""Bibliography and manuscript citation consistency checker."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re

from .dedup import detect_duplicate_papers
from .models import ConsistencyIssue, ConsistencyReport, PaperRecord, normalize_text

REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "article": ("title", "author", "journal", "year"),
    "inproceedings": ("title", "author", "booktitle", "year"),
    "incollection": ("title", "author", "booktitle", "year"),
    "book": ("title", "author", "publisher", "year"),
    "techreport": ("title", "author", "year"),
    "phdthesis": ("title", "author", "year"),
    "misc": ("title", "author", "year"),
}

VENUE_SYNONYM_GROUPS: tuple[set[str], ...] = (
    {"neurips", "nips", "advances in neural information processing systems"},
    {"icml", "international conference on machine learning"},
    {"iclr", "international conference on learning representations"},
    {"cvpr", "ieee conference on computer vision and pattern recognition", "ieee cvf conference on computer vision and pattern recognition"},
    {"acl", "annual meeting of the association for computational linguistics"},
    {"emnlp", "empirical methods in natural language processing"},
    {"aaai", "aaai conference on artificial intelligence"},
    {"jmlr", "journal of machine learning research"},
    {"tpami", "ieee transactions on pattern analysis and machine intelligence"},
)


def extract_citation_keys_from_manuscript(text: str) -> list[str]:
    """Extract citation keys from LaTeX (\\cite{a,b}) and Pandoc Markdown ([@key])."""
    keys: list[str] = []
    # LaTeX \cite, \citep, \citet, \citeauthor, etc.
    for m in re.finditer(r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{([^}]+)\}", text):
        for raw_key in m.group(1).split(","):
            k = raw_key.strip()
            if k:
                keys.append(k)

    # Pandoc / Quarto [@key1; @key2]
    for m in re.finditer(r"\[([^\[\]]*@[A-Za-z0-9_:\-]+[^\[\]]*)\]", text):
        for km in re.finditer(r"@([A-Za-z0-9_:\-]+)", m.group(1)):
            keys.append(km.group(1))

    return keys


def _has_field(rec: PaperRecord, field: str) -> bool:
    if field == "title":
        return bool(rec.title.strip())
    if field == "author":
        return len(rec.authors) > 0
    if field in ("journal", "booktitle"):
        return bool(rec.venue.strip())
    if field == "publisher":
        return bool((rec.publisher or rec.venue).strip())
    if field == "year":
        return rec.year is not None
    return False


def check_consistency(
    records: list[PaperRecord],
    manuscript_paths: list[str | Path] | None = None,
) -> ConsistencyReport:
    """Run comprehensive consistency checks on a bibliography/library.

    Optionally cross-checks citation keys against one or more LaTeX/Markdown manuscripts.
    """
    issues: list[ConsistencyIssue] = []
    current_year = datetime.now().year + 1

    # 1. Duplicate citation keys
    key_counts: dict[str, list[PaperRecord]] = {}
    for rec in records:
        if rec.citation_key:
            key_counts.setdefault(rec.citation_key, []).append(rec)
        else:
            issues.append(
                ConsistencyIssue(
                    code="MISSING_CITATION_KEY",
                    severity="warning",
                    message=f"Record '{rec.title or rec.paper_id}' has no citation key.",
                    paper_id=rec.paper_id,
                    field_name="citation_key",
                    suggestion="Run citation key generation or assign a unique key.",
                )
            )

    for key, recs in key_counts.items():
        if len(recs) > 1:
            issues.append(
                ConsistencyIssue(
                    code="DUPLICATE_CITATION_KEY",
                    severity="error",
                    message=f"Citation key '{key}' is used by {len(recs)} entries.",
                    citation_key=key,
                    paper_id=recs[0].paper_id,
                    field_name="citation_key",
                    suggestion="Disambiguate keys (e.g., append 'a', 'b').",
                )
            )

    # 2. Per-record field & formatting checks
    venue_variants: dict[str, set[str]] = {}
    for rec in records:
        etype = (rec.entry_type or "article").lower()
        req = REQUIRED_FIELDS.get(etype, ("title", "author", "year"))
        for fname in req:
            if not _has_field(rec, fname):
                issues.append(
                    ConsistencyIssue(
                        code="MISSING_REQUIRED_FIELD",
                        severity="error",
                        message=f"Entry '{rec.citation_key or rec.paper_id}' (@{etype}) is missing required field '{fname}'.",
                        paper_id=rec.paper_id,
                        citation_key=rec.citation_key,
                        field_name=fname,
                        suggestion=f"Populate '{fname}' for this @{etype} entry.",
                    )
                )

        if not rec.doi and not rec.url and not rec.arxiv_id:
            issues.append(
                ConsistencyIssue(
                    code="MISSING_IDENTIFIER",
                    severity="info",
                    message=f"Entry '{rec.citation_key or rec.paper_id}' has no DOI, arXiv ID, or URL.",
                    paper_id=rec.paper_id,
                    citation_key=rec.citation_key,
                    field_name="doi",
                    suggestion="Add a DOI, arXiv ID, or stable URL for reproducibility.",
                )
            )

        if rec.doi and not re.match(r"^10\.\d{4,9}/\S+$", rec.doi):
            issues.append(
                ConsistencyIssue(
                    code="INVALID_DOI_FORMAT",
                    severity="warning",
                    message=f"DOI '{rec.doi}' in '{rec.citation_key or rec.paper_id}' does not match standard 10.xxxx/... format.",
                    paper_id=rec.paper_id,
                    citation_key=rec.citation_key,
                    field_name="doi",
                )
            )

        if rec.year is not None:
            if rec.year < 1900 or rec.year > current_year:
                issues.append(
                    ConsistencyIssue(
                        code="IMPLAUSIBLE_YEAR",
                        severity="warning",
                        message=f"Year {rec.year} in '{rec.citation_key or rec.paper_id}' is outside [1900, {current_year}].",
                        paper_id=rec.paper_id,
                        citation_key=rec.citation_key,
                        field_name="year",
                    )
                )
            if rec.citation_key:
                key_year_m = re.search(r"(19\d{2}|20\d{2})", rec.citation_key)
                if key_year_m and int(key_year_m.group(1)) != rec.year:
                    issues.append(
                        ConsistencyIssue(
                            code="KEY_YEAR_MISMATCH",
                            severity="warning",
                            message=f"Citation key '{rec.citation_key}' embeds year {key_year_m.group(1)} but record year is {rec.year}.",
                            paper_id=rec.paper_id,
                            citation_key=rec.citation_key,
                            field_name="year",
                            suggestion="Regenerate citation key or verify publication year.",
                        )
                    )

        if rec.title:
            if rec.title.isupper() and len(rec.title) > 10:
                issues.append(
                    ConsistencyIssue(
                        code="TITLE_ALL_CAPS",
                        severity="warning",
                        message=f"Title in '{rec.citation_key or rec.paper_id}' is ALL CAPS.",
                        paper_id=rec.paper_id,
                        citation_key=rec.citation_key,
                        field_name="title",
                        suggestion="Convert title to title case or sentence case.",
                    )
                )
            elif rec.title.islower() and len(rec.title) > 10:
                issues.append(
                    ConsistencyIssue(
                        code="TITLE_ALL_LOWERCASE",
                        severity="warning",
                        message=f"Title in '{rec.citation_key or rec.paper_id}' is entirely lowercase.",
                        paper_id=rec.paper_id,
                        citation_key=rec.citation_key,
                        field_name="title",
                        suggestion="Capitalize title properly.",
                    )
                )

        # Author checks
        for author in rec.authors:
            if "et al" in author.full_name.lower():
                issues.append(
                    ConsistencyIssue(
                        code="TRUNCATED_AUTHOR_LIST",
                        severity="warning",
                        message=f"Entry '{rec.citation_key or rec.paper_id}' contains 'et al.' in structured author list.",
                        paper_id=rec.paper_id,
                        citation_key=rec.citation_key,
                        field_name="author",
                        suggestion="List all authors explicitly in bibliography data (formatting handles truncation).",
                    )
                )

        if rec.venue:
            norm_v = normalize_text(rec.venue)
            venue_variants.setdefault(norm_v, set()).add(rec.venue.strip())

    # 3. Venue naming inconsistencies across bibliography
    for norm_v, variants in venue_variants.items():
        if len(variants) > 1:
            issues.append(
                ConsistencyIssue(
                    code="INCONSISTENT_VENUE_CASING",
                    severity="warning",
                    message=f"Venue '{norm_v}' appears with inconsistent casing/punctuation: {sorted(variants)}.",
                    field_name="venue",
                    suggestion="Standardize venue spelling across all entries.",
                )
            )

    # Check synonym mixing (e.g. "NeurIPS" vs "Advances in Neural Information Processing Systems")
    present_norm_venues = set(venue_variants.keys())
    for syn_group in VENUE_SYNONYM_GROUPS:
        matched = [v for v in present_norm_venues if v in syn_group]
        if len(matched) > 1:
            raw_forms = sorted({raw for m in matched for raw in venue_variants[m]})
            issues.append(
                ConsistencyIssue(
                    code="INCONSISTENT_VENUE_SYNONYM",
                    severity="warning",
                    message=f"Same conference/journal is named inconsistently across entries: {raw_forms}.",
                    field_name="venue",
                    suggestion="Use one canonical venue format (either abbreviated or full name) consistently.",
                )
            )

    # 4. Duplicate reference detection
    dup_groups = detect_duplicate_papers(records)
    for grp in dup_groups:
        issues.append(
            ConsistencyIssue(
                code="DUPLICATE_REFERENCE",
                severity="warning",
                message=f"Potential duplicate entries ({grp.match_reason}, confidence {grp.confidence}): members={grp.member_ids}.",
                paper_id=grp.canonical_id,
                suggestion=f"Merge into canonical record '{grp.canonical_id}'.",
            )
        )

    # 5. Cross-check against manuscript files if provided
    if manuscript_paths:
        defined_keys = {r.citation_key for r in records if r.citation_key}
        cited_keys: set[str] = set()
        for mpath in manuscript_paths:
            p = Path(mpath)
            if p.exists():
                text = p.read_text(encoding="utf-8")
                cited_keys.update(extract_citation_keys_from_manuscript(text))

        for ck in sorted(cited_keys - defined_keys):
            issues.append(
                ConsistencyIssue(
                    code="UNDEFINED_CITATION",
                    severity="error",
                    message=f"Manuscript cites undefined key '{ck}' not found in bibliography.",
                    citation_key=ck,
                    suggestion="Add the missing entry or fix the citation key typo.",
                )
            )

        for dk in sorted(defined_keys - cited_keys):
            issues.append(
                ConsistencyIssue(
                    code="UNCITED_ENTRY",
                    severity="info",
                    message=f"Bibliography entry '{dk}' is never cited in the provided manuscript(s).",
                    citation_key=dk,
                    suggestion="Remove unused entry or verify if a citation is missing.",
                )
            )

    return ConsistencyReport(total_entries=len(records), issues=issues)


def format_consistency_report(report: ConsistencyReport) -> str:
    """Format a ConsistencyReport as readable Markdown."""
    lines = [
        "# Bibliography Consistency Report",
        "",
        f"- **Total entries:** {report.total_entries}",
        f"- **Errors:** {report.error_count}",
        f"- **Warnings:** {report.warning_count}",
        f"- **Info:** {report.info_count}",
        f"- **Status:** {'CLEAN' if report.is_clean else 'ISSUES FOUND'}",
        "",
    ]
    if not report.issues:
        lines.append("No consistency issues detected.")
        return "\n".join(lines) + "\n"

    lines.append("## Issues")
    lines.append("")
    for issue in report.issues:
        sev = issue.severity.upper()
        loc = f" [{issue.citation_key}]" if issue.citation_key else ""
        lines.append(f"- **[{sev}]** `{issue.code}`{loc}: {issue.message}")
        if issue.suggestion:
            lines.append(f"  - *Suggestion:* {issue.suggestion}")
    return "\n".join(lines) + "\n"
