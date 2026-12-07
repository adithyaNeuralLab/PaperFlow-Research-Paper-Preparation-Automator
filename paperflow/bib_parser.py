"""Parsers for BibTeX (.bib), RIS (.ris), and CSL-JSON (.json) bibliography files."""

from __future__ import annotations

from pathlib import Path
import json
import re

from .metadata import generate_citation_key, parse_authors_string
from .models import Author, PaperRecord


def _strip_outer_delimiters(val: str) -> str:
    val = val.strip()
    if (val.startswith("{") and val.endswith("}")) or (val.startswith('"') and val.endswith('"')):
        val = val[1:-1]
    # Collapse nested single braces used for capitalization protection
    val = re.sub(r"\{([^{}]*)\}", r"\1", val)
    return re.sub(r"\s+", " ", val).strip()


def parse_bibtex(content: str) -> list[PaperRecord]:
    """Parse BibTeX content into a list of PaperRecord objects."""
    records: list[PaperRecord] = []
    i = 0
    n = len(content)

    while i < n:
        at_idx = content.find("@", i)
        if at_idx == -1:
            break
        m = re.match(r"@([A-Za-z]+)\s*([{(])", content[at_idx:])
        if not m:
            i = at_idx + 1
            continue
        entry_type = m.group(1).lower()
        open_ch = m.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        body_start = at_idx + m.end()
        depth = 1
        j = body_start
        while j < n and depth > 0:
            ch = content[j]
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
            j += 1
        body = content[body_start : j - 1].strip()
        i = j

        if entry_type in ("comment", "preamble", "string"):
            continue

        comma_idx = body.find(",")
        if comma_idx == -1:
            continue
        cite_key = body[:comma_idx].strip()
        fields_str = body[comma_idx + 1 :]

        fields: dict[str, str] = {}
        k = 0
        fn = len(fields_str)
        while k < fn:
            while k < fn and fields_str[k] in " \t\r\n,":
                k += 1
            if k >= fn:
                break
            eq_idx = fields_str.find("=", k)
            if eq_idx == -1:
                break
            fname = fields_str[k:eq_idx].strip().lower()
            v_start = eq_idx + 1
            while v_start < fn and fields_str[v_start] in " \t\r\n":
                v_start += 1
            if v_start >= fn:
                break

            if fields_str[v_start] == "{":
                b_depth = 1
                v_end = v_start + 1
                while v_end < fn and b_depth > 0:
                    if fields_str[v_end] == "{":
                        b_depth += 1
                    elif fields_str[v_end] == "}":
                        b_depth -= 1
                    v_end += 1
                raw_val = fields_str[v_start:v_end]
                k = v_end
            elif fields_str[v_start] == '"':
                v_end = v_start + 1
                while v_end < fn:
                    if fields_str[v_end] == '"' and fields_str[v_end - 1] != "\\":
                        v_end += 1
                        break
                    v_end += 1
                raw_val = fields_str[v_start:v_end]
                k = v_end
            else:
                v_end = v_start
                while v_end < fn and fields_str[v_end] not in ",\r\n":
                    v_end += 1
                raw_val = fields_str[v_start:v_end]
                k = v_end

            fields[fname] = _strip_outer_delimiters(raw_val)

        authors = parse_authors_string(fields.get("author", ""))
        year_val: int | None = None
        if fields.get("year") and fields["year"].isdigit():
            year_val = int(fields["year"])

        venue = fields.get("journal") or fields.get("booktitle") or fields.get("publisher") or ""
        kws = [kw.strip() for kw in re.split(r"[;,]", fields.get("keywords", "")) if kw.strip()]
        arxiv_id = fields.get("eprint", "")
        if not arxiv_id and "arxiv" in fields.get("url", "").lower():
            arxiv_id = fields["url"]

        rec = PaperRecord(
            title=fields.get("title", ""),
            authors=authors,
            year=year_val,
            venue=venue,
            entry_type=entry_type,
            doi=fields.get("doi", ""),
            arxiv_id=arxiv_id,
            url=fields.get("url", ""),
            volume=fields.get("volume", ""),
            issue=fields.get("number", ""),
            pages=fields.get("pages", ""),
            publisher=fields.get("publisher", ""),
            abstract=fields.get("abstract", ""),
            keywords=kws,
            citation_key=cite_key,
            notes=fields.get("note", ""),
        )
        if not rec.citation_key:
            rec.citation_key = generate_citation_key(rec)
        records.append(rec)

    return records


def parse_ris(content: str) -> list[PaperRecord]:
    """Parse RIS formatted bibliography content into PaperRecord objects."""
    records: list[PaperRecord] = []
    current: dict[str, list[str]] = {}

    ris_type_map = {
        "JOUR": "article",
        "CONF": "inproceedings",
        "CPAPER": "inproceedings",
        "BOOK": "book",
        "CHAP": "incollection",
        "RPRT": "techreport",
        "THES": "phdthesis",
        "UNPB": "misc",
    }

    for raw_line in content.splitlines():
        line = raw_line.rstrip("\r\n")
        m = re.match(r"^([A-Z0-9]{2})\s{1,2}-\s?(.*)$", line)
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "ER":
            if current:
                authors = [Author(full_name=a) for a in current.get("AU", []) + current.get("A1", [])]
                yr_raw = (current.get("PY") or current.get("Y1") or [""])[0]
                yr_m = re.search(r"\d{4}", yr_raw)
                year_val = int(yr_m.group(0)) if yr_m else None
                pages = ""
                sp = (current.get("SP") or [""])[0]
                ep = (current.get("EP") or [""])[0]
                if sp and ep:
                    pages = f"{sp}--{ep}"
                elif sp:
                    pages = sp
                ty = (current.get("TY") or ["JOUR"])[0].upper()
                rec = PaperRecord(
                    title=(current.get("TI") or current.get("T1") or [""])[0],
                    authors=authors,
                    year=year_val,
                    venue=(current.get("JO") or current.get("JF") or current.get("T2") or [""])[0],
                    entry_type=ris_type_map.get(ty, "article"),
                    doi=(current.get("DO") or [""])[0],
                    url=(current.get("UR") or [""])[0],
                    volume=(current.get("VL") or [""])[0],
                    issue=(current.get("IS") or [""])[0],
                    pages=pages,
                    publisher=(current.get("PB") or [""])[0],
                    abstract=(current.get("AB") or current.get("N2") or [""])[0],
                    keywords=current.get("KW", []),
                )
                rec.citation_key = generate_citation_key(rec)
                records.append(rec)
                current = {}
        else:
            current.setdefault(tag, []).append(val)

    return records


def parse_csl_json(content: str) -> list[PaperRecord]:
    """Parse CSL-JSON array/object into PaperRecord objects."""
    data = json.loads(content)
    items = data if isinstance(data, list) else data.get("items", [data])
    records: list[PaperRecord] = []

    csl_type_map = {
        "article-journal": "article",
        "paper-conference": "inproceedings",
        "book": "book",
        "chapter": "incollection",
        "report": "techreport",
        "thesis": "phdthesis",
        "manuscript": "misc",
    }

    for item in items:
        authors: list[Author] = []
        for a in item.get("author", []):
            if isinstance(a, dict):
                given = a.get("given", "")
                family = a.get("family", "")
                literal = a.get("literal", "")
                full = literal or f"{given} {family}".strip()
                authors.append(Author(full_name=full, first_name=given, last_name=family))
            elif isinstance(a, str):
                authors.append(Author(full_name=a))

        year_val: int | None = None
        date_parts = item.get("issued", {}).get("date-parts", [])
        if date_parts and date_parts[0]:
            try:
                year_val = int(date_parts[0][0])
            except (TypeError, ValueError):
                pass

        rec = PaperRecord(
            title=item.get("title", ""),
            authors=authors,
            year=year_val,
            venue=item.get("container-title", ""),
            entry_type=csl_type_map.get(item.get("type", ""), "article"),
            doi=item.get("DOI", ""),
            url=item.get("URL", ""),
            volume=str(item.get("volume", "")),
            issue=str(item.get("issue", "")),
            pages=str(item.get("page", "")),
            publisher=item.get("publisher", ""),
            abstract=item.get("abstract", ""),
            citation_key=item.get("id", ""),
        )
        if not rec.citation_key:
            rec.citation_key = generate_citation_key(rec)
        records.append(rec)

    return records


def parse_bibliography_file(path: str | Path) -> list[PaperRecord]:
    """Parse a .bib, .ris, or .json (CSL-JSON) bibliography file."""
    p = Path(path)
    content = p.read_text(encoding="utf-8")
    ext = p.suffix.lower()
    if ext == ".bib":
        return parse_bibtex(content)
    if ext == ".ris":
        return parse_ris(content)
    if ext == ".json":
        return parse_csl_json(content)
    raise ValueError(f"Unsupported bibliography format: {p.suffix}")
