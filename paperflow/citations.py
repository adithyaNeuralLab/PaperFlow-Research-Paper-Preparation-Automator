"""Citation file generation (BibTeX, RIS, CSL-JSON) and formatted reference styles."""

from __future__ import annotations

from pathlib import Path
import json
import re

from .metadata import generate_citation_key
from .models import PaperRecord
from .plugins import default_registry

CUSTOM_TEMPLATES: dict[str, str] = {}


def register_citation_template(name: str, template: str) -> None:
    """Register a custom institutional or journal citation template.

    Available placeholders: {authors}, {year}, {title}, {venue}, {volume}, {issue}, {pages}, {doi}, {url}, {key}
    """
    CUSTOM_TEMPLATES[name.lower()] = template


def format_with_template(record: PaperRecord, template: str) -> str:
    """Format a PaperRecord using a placeholder template string."""
    authors_str = ", ".join(a.format_last_first() for a in record.authors) if record.authors else "Anonymous"
    rendered = template.format(
        authors=authors_str,
        year=str(record.year) if record.year else "n.d.",
        title=record.title or "Untitled",
        venue=record.venue or "",
        volume=record.volume or "",
        issue=record.issue or "",
        pages=record.pages or "",
        doi=record.doi or "",
        url=record.url or "",
        key=record.citation_key or record.paper_id,
    )
    return re.sub(r"\s+", " ", rendered).strip()


def ensure_unique_citation_keys(records: list[PaperRecord]) -> None:
    """Assign or deduplicate citation keys across all records in place."""
    used: set[str] = set()
    for rec in records:
        key = re.sub(r"[^A-Za-z0-9_:\-]", "", rec.citation_key or "")
        if not key or key in used:
            key = generate_citation_key(rec, existing_keys=used)
        rec.citation_key = key
        used.add(key)


def _escape_bibtex(text: str) -> str:
    """Escape special LaTeX characters for BibTeX field values."""
    replacements = {
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
    }
    out = text
    for char, esc in replacements.items():
        # Avoid double escaping
        out = re.sub(r"(?<!\\)" + re.escape(char), esc, out)
    return out


def _protect_bibtex_title_acronyms(title: str) -> str:
    """Wrap uppercase acronyms or CamelCase words in braces for BibTeX preservation."""
    tokens = title.split(" ")
    protected: list[str] = []
    for tok in tokens:
        if re.search(r"[A-Z]{2,}", tok) and not (tok.startswith("{") and tok.endswith("}")):
            protected.append(f"{{{tok}}}")
        else:
            protected.append(tok)
    return " ".join(protected)


def to_bibtex(records: list[PaperRecord]) -> str:
    """Render a list of PaperRecords as a BibTeX (.bib) string."""
    ensure_unique_citation_keys(records)
    entries: list[str] = []

    for rec in records:
        etype = rec.entry_type or "article"
        lines = [f"@{etype}{{{rec.citation_key},"]

        if rec.title:
            title_val = _protect_bibtex_title_acronyms(_escape_bibtex(rec.title))
            lines.append(f"  title = {{{title_val}}},")
        if rec.authors:
            author_str = " and ".join(a.format_last_first() for a in rec.authors)
            lines.append(f"  author = {{{_escape_bibtex(author_str)}}},")
        if rec.year:
            lines.append(f"  year = {{{rec.year}}},")
        if rec.venue:
            venue_field = "booktitle" if etype in ("inproceedings", "incollection") else "journal"
            lines.append(f"  {venue_field} = {{{_escape_bibtex(rec.venue)}}},")
        if rec.volume:
            lines.append(f"  volume = {{{rec.volume}}},")
        if rec.issue:
            lines.append(f"  number = {{{rec.issue}}},")
        if rec.pages:
            lines.append(f"  pages = {{{rec.pages}}},")
        if rec.publisher:
            lines.append(f"  publisher = {{{_escape_bibtex(rec.publisher)}}},")
        if rec.doi:
            lines.append(f"  doi = {{{rec.doi}}},")
        if rec.arxiv_id:
            lines.append(f"  eprint = {{{rec.arxiv_id}}},")
            lines.append("  archivePrefix = {arXiv},")
        if rec.url:
            lines.append(f"  url = {{{rec.url}}},")
        if rec.keywords:
            lines.append(f"  keywords = {{{_escape_bibtex(', '.join(rec.keywords))}}},")
        if rec.abstract:
            lines.append(f"  abstract = {{{_escape_bibtex(rec.abstract)}}},")

        # Strip trailing comma on last field
        if len(lines) > 1 and lines[-1].endswith(","):
            lines[-1] = lines[-1][:-1]
        lines.append("}")
        entries.append("\n".join(lines))

    return "\n\n".join(entries) + ("\n" if entries else "")


def to_ris(records: list[PaperRecord]) -> str:
    """Render a list of PaperRecords in RIS (.ris) format."""
    ris_type_map = {
        "article": "JOUR",
        "inproceedings": "CONF",
        "incollection": "CHAP",
        "book": "BOOK",
        "techreport": "RPRT",
        "phdthesis": "THES",
        "misc": "UNPB",
    }
    blocks: list[str] = []
    for rec in records:
        lines = [f"TY  - {ris_type_map.get(rec.entry_type, 'JOUR')}"]
        if rec.title:
            lines.append(f"TI  - {rec.title}")
        for author in rec.authors:
            lines.append(f"AU  - {author.format_last_first()}")
        if rec.year:
            lines.append(f"PY  - {rec.year}")
        if rec.venue:
            tag = "T2" if rec.entry_type in ("inproceedings", "incollection") else "JO"
            lines.append(f"{tag}  - {rec.venue}")
        if rec.volume:
            lines.append(f"VL  - {rec.volume}")
        if rec.issue:
            lines.append(f"IS  - {rec.issue}")
        if rec.pages:
            parts = re.split(r"--|-", rec.pages, maxsplit=1)
            lines.append(f"SP  - {parts[0].strip()}")
            if len(parts) > 1 and parts[1].strip():
                lines.append(f"EP  - {parts[1].strip()}")
        if rec.publisher:
            lines.append(f"PB  - {rec.publisher}")
        if rec.doi:
            lines.append(f"DO  - {rec.doi}")
        if rec.url:
            lines.append(f"UR  - {rec.url}")
        for kw in rec.keywords:
            lines.append(f"KW  - {kw}")
        if rec.abstract:
            lines.append(f"AB  - {rec.abstract}")
        lines.append("ER  - ")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def to_csl_json(records: list[PaperRecord]) -> str:
    """Render PaperRecords as a CSL-JSON string."""
    ensure_unique_citation_keys(records)
    csl_type_map = {
        "article": "article-journal",
        "inproceedings": "paper-conference",
        "incollection": "chapter",
        "book": "book",
        "techreport": "report",
        "phdthesis": "thesis",
        "misc": "manuscript",
    }
    items = []
    for rec in records:
        item: dict[str, object] = {
            "id": rec.citation_key,
            "type": csl_type_map.get(rec.entry_type, "article-journal"),
            "title": rec.title,
        }
        if rec.authors:
            item["author"] = [
                {"family": a.last_name or a.full_name, "given": a.first_name}
                for a in rec.authors
            ]
        if rec.year:
            item["issued"] = {"date-parts": [[rec.year]]}
        if rec.venue:
            item["container-title"] = rec.venue
        if rec.volume:
            item["volume"] = rec.volume
        if rec.issue:
            item["issue"] = rec.issue
        if rec.pages:
            item["page"] = rec.pages
        if rec.publisher:
            item["publisher"] = rec.publisher
        if rec.doi:
            item["DOI"] = rec.doi
        if rec.url:
            item["URL"] = rec.url
        if rec.abstract:
            item["abstract"] = rec.abstract
        items.append(item)
    return json.dumps(items, indent=2, ensure_ascii=False) + "\n"


def _initials(first_name: str) -> str:
    parts = [p.strip() for p in re.split(r"[\s\-]+", first_name) if p.strip()]
    return " ".join(f"{p[0].upper()}." for p in parts)


def _compact_initials(first_name: str) -> str:
    parts = [p.strip() for p in re.split(r"[\s\-]+", first_name) if p.strip()]
    return "".join(p[0].upper() for p in parts)


def format_citation(record: PaperRecord, style: str = "apa") -> str:
    """Format a PaperRecord into APA, IEEE, MLA, Chicago, Vancouver, Harvard, ACM, Nature, Springer, Elsevier, or custom style."""
    style_low = style.lower()
    year_str = str(record.year) if record.year else "n.d."
    title_str = record.title or "Untitled"
    venue_str = record.venue or ""

    if style_low in CUSTOM_TEMPLATES:
        return format_with_template(record, CUSTOM_TEMPLATES[style_low])

    plugin = default_registry.get("citation_formatter", style_low)
    if plugin is not None:
        return plugin(record) if callable(plugin) else plugin.format(record)

    if style_low == "apa":
        if not record.authors:
            auth_str = "Anonymous"
        elif len(record.authors) == 1:
            a = record.authors[0]
            auth_str = f"{a.last_name}, {_initials(a.first_name)}".strip(", ")
        elif len(record.authors) <= 20:
            formatted = [f"{a.last_name}, {_initials(a.first_name)}".strip(", ") for a in record.authors]
            auth_str = ", ".join(formatted[:-1]) + ", & " + formatted[-1]
        else:
            formatted = [f"{a.last_name}, {_initials(a.first_name)}".strip(", ") for a in record.authors[:19]]
            last = record.authors[-1]
            auth_str = ", ".join(formatted) + f", ... {last.last_name}, {_initials(last.first_name)}"
        parts = [f"{auth_str} ({year_str}).", f"{title_str}."]
        if venue_str:
            v = venue_str
            if record.volume:
                v += f", {record.volume}"
                if record.issue:
                    v += f"({record.issue})"
            if record.pages:
                v += f", {record.pages}"
            parts.append(f"{v}.")
        if record.doi:
            parts.append(f"https://doi.org/{record.doi}")
        elif record.url:
            parts.append(record.url)
        return " ".join(parts)

    if style_low == "ieee":
        if not record.authors:
            auth_str = "Anonymous"
        elif len(record.authors) <= 6:
            formatted = [
                f"{_initials(a.first_name)} {a.last_name}".strip()
                for a in record.authors
            ]
            if len(formatted) == 1:
                auth_str = formatted[0]
            elif len(formatted) == 2:
                auth_str = f"{formatted[0]} and {formatted[1]}"
            else:
                auth_str = ", ".join(formatted[:-1]) + ", and " + formatted[-1]
        else:
            first = record.authors[0]
            auth_str = f"{_initials(first.first_name)} {first.last_name} et al.".strip()
        parts = [f"{auth_str},", f'"{title_str},"']
        if venue_str:
            parts.append(f"{venue_str},")
        if record.volume:
            parts.append(f"vol. {record.volume},")
        if record.issue:
            parts.append(f"no. {record.issue},")
        if record.pages:
            parts.append(f"pp. {record.pages},")
        parts.append(f"{year_str}.")
        if record.doi:
            parts.append(f"doi: {record.doi}.")
        return " ".join(parts)

    if style_low == "mla":
        if not record.authors:
            auth_str = "Anonymous"
        elif len(record.authors) == 1:
            auth_str = record.authors[0].format_last_first()
        elif len(record.authors) == 2:
            auth_str = f"{record.authors[0].format_last_first()}, and {record.authors[1].format_first_last()}"
        else:
            auth_str = f"{record.authors[0].format_last_first()}, et al."
        parts = [f"{auth_str}.", f'"{title_str}."']
        if venue_str:
            parts.append(f"{venue_str},")
        if record.volume:
            parts.append(f"vol. {record.volume},")
        if record.issue:
            parts.append(f"no. {record.issue},")
        parts.append(f"{year_str}" + (f", pp. {record.pages}." if record.pages else "."))
        if record.doi:
            parts.append(f"https://doi.org/{record.doi}.")
        return " ".join(parts)

    if style_low == "chicago":
        if not record.authors:
            auth_str = "Anonymous"
        elif len(record.authors) == 1:
            auth_str = record.authors[0].format_last_first()
        else:
            auth_str = f"{record.authors[0].format_last_first()}, and " + ", ".join(
                a.format_first_last() for a in record.authors[1:]
            )
        parts = [f"{auth_str}.", f"{year_str}.", f'"{title_str}."']
        if venue_str:
            v = venue_str
            if record.volume:
                v += f" {record.volume}"
                if record.issue:
                    v += f", no. {record.issue}"
            if record.pages:
                v += f": {record.pages}"
            parts.append(f"{v}.")
        if record.doi:
            parts.append(f"https://doi.org/{record.doi}.")
        return " ".join(parts)

    if style_low == "vancouver":
        if not record.authors:
            auth_str = "Anonymous"
        elif len(record.authors) <= 6:
            auth_str = ", ".join(f"{a.last_name} {_compact_initials(a.first_name)}".strip() for a in record.authors)
        else:
            auth_str = ", ".join(f"{a.last_name} {_compact_initials(a.first_name)}".strip() for a in record.authors[:6]) + ", et al"
        parts = [f"{auth_str}.", f"{title_str}."]
        if venue_str:
            v = f"{venue_str}. {year_str}"
            if record.volume:
                v += f";{record.volume}"
                if record.issue:
                    v += f"({record.issue})"
            if record.pages:
                v += f":{record.pages}"
            parts.append(f"{v}.")
        else:
            parts.append(f"{year_str}.")
        if record.doi:
            parts.append(f"doi:{record.doi}")
        return " ".join(parts)

    if style_low == "harvard":
        if not record.authors:
            auth_str = "Anonymous"
        elif len(record.authors) == 1:
            a = record.authors[0]
            auth_str = f"{a.last_name}, {_initials(a.first_name)}".strip(", ")
        elif len(record.authors) <= 3:
            formatted = [f"{a.last_name}, {_initials(a.first_name)}".strip(", ") for a in record.authors]
            auth_str = ", ".join(formatted[:-1]) + " and " + formatted[-1]
        else:
            a = record.authors[0]
            auth_str = f"{a.last_name}, {_initials(a.first_name)} et al.".strip()
        parts = [f"{auth_str} ({year_str})", f"'{title_str}',"]
        if venue_str:
            v = venue_str
            if record.volume:
                v += f", {record.volume}"
                if record.issue:
                    v += f"({record.issue})"
            if record.pages:
                v += f", pp. {record.pages}"
            parts.append(f"{v}.")
        if record.doi:
            parts.append(f"Available at: https://doi.org/{record.doi}.")
        return " ".join(parts)

    if style_low == "acm":
        if not record.authors:
            auth_str = "Anonymous"
        elif len(record.authors) == 1:
            auth_str = record.authors[0].format_first_last()
        elif len(record.authors) == 2:
            auth_str = f"{record.authors[0].format_first_last()} and {record.authors[1].format_first_last()}"
        else:
            auth_str = ", ".join(a.format_first_last() for a in record.authors[:-1]) + ", and " + record.authors[-1].format_first_last()
        parts = [f"{auth_str}.", f"{year_str}.", f"{title_str}."]
        if venue_str:
            v = f"In {venue_str}" if record.entry_type == "inproceedings" else venue_str
            if record.volume:
                v += f" {record.volume}"
                if record.issue:
                    v += f", {record.issue}"
            if record.pages:
                v += f", {record.pages}"
            parts.append(f"{v}.")
        if record.doi:
            parts.append(f"https://doi.org/{record.doi}")
        return " ".join(parts)

    if style_low == "nature":
        if not record.authors:
            auth_str = "Anonymous"
        elif len(record.authors) <= 5:
            auth_str = ", ".join(f"{a.last_name}, {_initials(a.first_name)}".strip(", ") for a in record.authors)
        else:
            a = record.authors[0]
            auth_str = f"{a.last_name}, {_initials(a.first_name)} et al.".strip()
        parts = [auth_str, f"{title_str}."]
        if venue_str:
            v = venue_str
            if record.volume:
                v += f" {record.volume},"
            if record.pages:
                v += f" {record.pages}"
            parts.append(f"{v} ({year_str}).")
        else:
            parts.append(f"({year_str}).")
        if record.doi:
            parts.append(f"https://doi.org/{record.doi}")
        return " ".join(parts)

    if style_low == "springer":
        if not record.authors:
            auth_str = "Anonymous"
        else:
            auth_str = ", ".join(f"{a.last_name}, {_compact_initials(a.first_name)}.".strip() for a in record.authors)
        parts = [f"{auth_str}:", f"{title_str}."]
        if venue_str:
            v = venue_str
            if record.volume:
                v += f" {record.volume},"
            if record.pages:
                v += f" {record.pages}"
            parts.append(f"{v} ({year_str}).")
        else:
            parts.append(f"({year_str}).")
        if record.doi:
            parts.append(f"https://doi.org/{record.doi}")
        return " ".join(parts)

    if style_low == "elsevier":
        if not record.authors:
            auth_str = "Anonymous"
        else:
            auth_str = ", ".join(f"{_initials(a.first_name)} {a.last_name}".strip() for a in record.authors)
        parts = [f"{auth_str},", f"{title_str},"]
        if venue_str:
            v = venue_str
            if record.volume:
                v += f" {record.volume}"
            parts.append(f"{v} ({year_str})")
        else:
            parts.append(f"({year_str})")
        if record.pages:
            parts.append(f"{record.pages}.")
        else:
            parts[-1] += "."
        if record.doi:
            parts.append(f"https://doi.org/{record.doi}.")
        return " ".join(parts)

    raise ValueError(
        f"Unsupported citation style '{style}'. Supported: apa, ieee, mla, chicago, vancouver, harvard, acm, nature, springer, elsevier"
    )


def export_citations(
    records: list[PaperRecord],
    output_path: str | Path,
    fmt: str = "bibtex",
) -> Path:
    """Export PaperRecords to a citation file in the requested format."""
    fmt_low = fmt.lower()
    text_styles = {"apa", "ieee", "mla", "chicago", "vancouver", "harvard", "acm", "nature", "springer", "elsevier"}
    numbered_styles = {"ieee", "vancouver", "nature", "acm", "elsevier"}
    if fmt_low in ("bib", "bibtex"):
        content = to_bibtex(records)
    elif fmt_low == "ris":
        content = to_ris(records)
    elif fmt_low in ("csl", "csl-json", "json"):
        content = to_csl_json(records)
    elif fmt_low in text_styles or fmt_low in CUSTOM_TEMPLATES or default_registry.get("citation_formatter", fmt_low):
        lines = []
        for idx, rec in enumerate(records, start=1):
            formatted = format_citation(rec, style=fmt_low)
            prefix = f"[{idx}] " if fmt_low in numbered_styles else ""
            lines.append(f"{prefix}{formatted}")
        content = "\n".join(lines) + ("\n" if lines else "")
    else:
        raise ValueError(f"Unsupported export format: {fmt}")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")
    return out
