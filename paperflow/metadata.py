"""Academic metadata extraction from PDF content and filenames."""

from __future__ import annotations

from pathlib import Path
import re

from .models import Author, PaperRecord, normalize_text
from .pdf_reader import RawPDFContent, read_pdf

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", re.IGNORECASE)
ARXIV_RE = re.compile(r"(?:arXiv:\s*|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5}(?:v\d+)?)", re.IGNORECASE)
YEAR_RE = re.compile(r"\b(19\d{2}|20[0-3]\d)\b")
PDF_DATE_RE = re.compile(r"D:(\d{4})")

KNOWN_VENUES = (
    "NeurIPS",
    "Advances in Neural Information Processing Systems",
    "ICML",
    "International Conference on Machine Learning",
    "ICLR",
    "International Conference on Learning Representations",
    "CVPR",
    "ICCV",
    "ECCV",
    "ACL",
    "EMNLP",
    "NAACL",
    "AAAI",
    "IJCAI",
    "KDD",
    "SIGIR",
    "WWW",
    "Nature",
    "Science",
    "PNAS",
    "JMLR",
    "Journal of Machine Learning Research",
    "IEEE Transactions on Pattern Analysis and Machine Intelligence",
    "TPAMI",
    "arXiv",
)

STOP_HEADINGS = {
    "abstract",
    "introduction",
    "keywords",
    "index terms",
    "preprint",
    "published as a conference paper",
    "accepted",
    "proceedings",
}


def parse_authors_string(raw: str) -> list[Author]:
    """Parse an author string separated by ';', 'and', or commas into Author objects."""
    if not raw:
        return []
    text = re.sub(r"\s+", " ", raw).strip()
    # Remove affiliation markers like 1, *, †
    text = re.sub(r"[\*\†\‡]+", "", text)

    if ";" in text:
        parts = [p.strip() for p in text.split(";") if p.strip()]
    elif " and " in text:
        # Handle "A, B, and C" or "A and B"
        comma_and = re.split(r",\s*and\s+|\s+and\s+", text)
        parts = []
        for chunk in comma_and:
            # If chunk looks like "Last, First" (2 tokens around comma), keep whole; else split commas
            if "," in chunk:
                sub = [s.strip() for s in chunk.split(",") if s.strip()]
                if len(sub) == 2 and len(sub[0].split()) == 1 and len(sub[1].split()) <= 2 and ";" not in raw:
                    # Ambiguous: could be "Last, First" or "Alice Smith, Bob Jones"
                    if len(sub[1].split()) >= 2:
                        parts.extend(sub)
                    else:
                        parts.append(chunk)
                else:
                    parts.extend(sub)
            else:
                parts.append(chunk)
    elif "," in text:
        segments = [s.strip() for s in text.split(",") if s.strip()]
        # If every segment has >= 2 words, treat as "First Last, First Last"
        if len(segments) >= 2 and all(len(s.split()) >= 2 for s in segments):
            parts = segments
        elif len(segments) == 2 and len(segments[0].split()) == 1:
            # Single "Last, First"
            parts = [text]
        else:
            parts = segments
    else:
        parts = [text]

    authors: list[Author] = []
    for p in parts:
        cleaned = re.sub(r"\d+$", "", p).strip(" ,;")
        if cleaned and len(cleaned) > 1:
            authors.append(Author(full_name=cleaned))
    return authors


def _parse_filename_hints(path: Path) -> dict[str, object]:
    """Extract fallback metadata hints from PDF filename patterns."""
    stem = path.stem
    hints: dict[str, object] = {}

    arxiv_m = re.search(r"(\d{4}\.\d{4,5}(?:v\d+)?)", stem)
    if arxiv_m:
        hints["arxiv_id"] = arxiv_m.group(1)

    year_m = YEAR_RE.search(stem)
    if year_m:
        hints["year"] = int(year_m.group(1))

    # Pattern: Author_Year_Title or Author - Year - Title
    structured = re.match(
        r"^([A-Za-z][A-Za-z\-']+)[_\-\s]+(19\d{2}|20[0-3]\d)[_\-\s]+(.+)$",
        stem,
    )
    if structured:
        hints["first_author"] = structured.group(1).replace("_", " ").strip()
        hints["year"] = int(structured.group(2))
        hints["title"] = re.sub(r"[_\-]+", " ", structured.group(3)).strip()
    else:
        # Clean stem as last-resort title
        cleaned = re.sub(r"[_\-]+", " ", stem).strip()
        if cleaned and not re.fullmatch(r"\d{4}\.\d{4,5}(v\d+)?", cleaned):
            hints["fallback_title"] = cleaned

    return hints


def _extract_abstract(text: str) -> str:
    """Extract the abstract section from paper text."""
    if not text:
        return ""
    m = re.search(
        r"(?is)\babstract\b[\s:\.\-\n]+(.*?)(?=\n\s*(?:\d+[\.\s]+)?(?:introduction|keywords|index terms|1\s+introduction|background)\b|\Z)",
        text,
    )
    if m:
        abstract = re.sub(r"\s+", " ", m.group(1)).strip()
        return abstract[:2500]
    return ""


def _extract_keywords(text: str, info_keywords: str = "") -> list[str]:
    """Extract keywords from text or PDF Info dictionary."""
    kws: list[str] = []
    if info_keywords:
        kws.extend([k.strip() for k in re.split(r"[;,]", info_keywords) if k.strip()])
    m = re.search(
        r"(?im)^(?:keywords|index terms)\s*[:\-]\s*(.+?)(?:\n\s*\n|\n(?:1\.?\s+introduction|abstract)\b|\Z)",
        text,
        re.DOTALL,
    )
    if m:
        raw_kw = re.sub(r"\s+", " ", m.group(1)).strip()
        for part in re.split(r"[;,\u2022·]", raw_kw):
            cleaned = part.strip(" .")
            if cleaned and cleaned.lower() not in {k.lower() for k in kws}:
                kws.append(cleaned)
    return kws[:15]


def _extract_venue(text: str, info: dict[str, str]) -> str:
    """Infer publication venue from text or PDF metadata."""
    head = "\n".join(text.splitlines()[:40]) if text else ""
    combined = f"{info.get('Subject', '')}\n{head}"

    # Explicit venue line
    m = re.search(
        r"(?im)^(?:published\s+(?:in|at)|in\s+proceedings\s+of|accepted\s+(?:at|to)|venue|journal|conference)\s*[:\-]?\s*(.+)$",
        combined,
    )
    if m:
        candidate = m.group(1).strip(" .")
        if 3 <= len(candidate) <= 120:
            return candidate

    for venue in KNOWN_VENUES:
        if re.search(r"\b" + re.escape(venue) + r"\b", combined, re.IGNORECASE):
            return venue
    return ""


def _extract_references(text: str) -> list[str]:
    """Extract individual reference strings from a References/Bibliography section."""
    if not text:
        return []
    m = re.search(r"(?im)^\s*(?:\d+\.?\s*)?(?:references|bibliography)\s*$", text)
    if not m:
        return []
    ref_body = text[m.end() :].strip()
    if not ref_body:
        return []

    # Split on numbered markers [1] or 1. at line starts
    numbered = re.split(r"(?m)^\s*(?:\[\d+\]|\d+\.)\s+", ref_body)
    cleaned_refs = [re.sub(r"\s+", " ", r).strip() for r in numbered if len(r.strip()) > 15]
    if cleaned_refs:
        return cleaned_refs

    # Fallback: split on blank lines
    paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", ref_body) if len(p.strip()) > 15]
    return paras


def _extract_title_and_authors_from_text(text: str) -> tuple[str, list[Author]]:
    """Heuristically identify title and authors from the opening lines of extracted text."""
    if not text:
        return "", []
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]

    title_lines: list[str] = []
    author_line_idx = -1

    for idx, line in enumerate(lines[:15]):
        low = line.lower().strip(":.")
        if low in STOP_HEADINGS or low.startswith("abstract"):
            break
        if DOI_RE.search(line) or ARXIV_RE.search(line) or "@" in line:
            if not title_lines:
                continue
            break
        if re.match(r"^(?:published|accepted|proceedings|preprint|volume|vol\.)", low):
            continue

        if not title_lines:
            title_lines.append(line)
        else:
            # Determine if this line looks like an author line vs title continuation
            looks_like_authors = (
                "," in line
                or " and " in line.lower()
                or ";" in line
                or re.search(r"\b[A-Z]\.\s*[A-Z][a-z]+", line) is not None
            )
            if looks_like_authors or len(title_lines) >= 2:
                author_line_idx = idx
                break
            title_lines.append(line)

    title = " ".join(title_lines).strip()
    authors: list[Author] = []
    if 0 <= author_line_idx < len(lines):
        # Collect consecutive author lines before affiliation/abstract
        cand_lines: list[str] = []
        for ln in lines[author_line_idx : author_line_idx + 3]:
            low = ln.lower()
            if (
                low.startswith("abstract")
                or "@" in ln
                or DOI_RE.search(ln)
                or ARXIV_RE.search(ln)
                or re.match(r"^(?:published|accepted|proceedings|preprint)\b", low)
                or any(
                    w in low for w in ("university", "institute", "department", "laboratory", "google", "meta", "microsoft")
                )
            ):
                break
            cand_lines.append(ln)
        if cand_lines:
            authors = parse_authors_string(", ".join(cand_lines))
    return title, authors


def generate_citation_key(record: PaperRecord, existing_keys: set[str] | None = None) -> str:
    """Generate a deterministic, collision-free BibTeX citation key like 'vaswani2017attention'."""
    existing = existing_keys or set()
    author_part = normalize_text(record.first_author_last_name).replace(" ", "") or "anon"
    year_part = str(record.year) if record.year else "nd"

    stop_words = {"a", "an", "the", "of", "on", "in", "for", "to", "with", "and", "or", "via", "using", "by"}
    title_words = [w for w in normalize_text(record.title).split() if w not in stop_words]
    kw_part = title_words[0] if title_words else "paper"

    base = f"{author_part}{year_part}{kw_part}"
    base = re.sub(r"[^a-z0-9]", "", base) or "paper"

    if base not in existing:
        return base
    suffix_ord = ord("a")
    while True:
        cand = f"{base}{chr(suffix_ord)}"
        if cand not in existing:
            return cand
        suffix_ord += 1
        if suffix_ord > ord("z"):
            idx = 2
            while f"{base}{idx}" in existing:
                idx += 1
            return f"{base}{idx}"


def extract_metadata_from_raw(raw: RawPDFContent, topic: str = "") -> PaperRecord:
    """Build a structured PaperRecord from RawPDFContent."""
    path = Path(raw.path)
    hints = _parse_filename_hints(path)
    text = raw.text or ""
    info = raw.info or {}
    xmp = raw.xmp or {}

    text_title, text_authors = _extract_title_and_authors_from_text(text)

    # Title resolution priority: Info Title (if non-generic) > XMP title > text title > filename
    info_title = info.get("Title", "").strip()
    if info_title.lower() in {"untitled", "microsoft word", "document", ""}:
        info_title = ""
    title = info_title or xmp.get("title", "") or text_title or str(hints.get("title") or hints.get("fallback_title") or path.stem)

    # Author resolution
    authors: list[Author] = []
    if info.get("Author"):
        authors = parse_authors_string(info["Author"])
    elif xmp.get("author"):
        authors = parse_authors_string(xmp["author"])
    elif text_authors:
        authors = text_authors
    elif hints.get("first_author"):
        authors = [Author(full_name=str(hints["first_author"]))]

    # DOI & arXiv ID
    doi = xmp.get("doi", "")
    if not doi:
        doi_m = DOI_RE.search(f"{info.get('Subject', '')}\n{text[:4000]}")
        if doi_m:
            doi = doi_m.group(1)

    arxiv_id = ""
    arxiv_m = ARXIV_RE.search(f"{info.get('Subject', '')}\n{text[:4000]}")
    if arxiv_m:
        arxiv_id = arxiv_m.group(1)
    elif hints.get("arxiv_id"):
        arxiv_id = str(hints["arxiv_id"])

    # Year resolution
    year: int | None = None
    # Prefer year in text header (first 2000 chars) or xmp date or filename or PDF CreationDate
    header_years = [int(y) for y in YEAR_RE.findall(text[:2000]) if 1950 <= int(y) <= 2035]
    if header_years:
        year = header_years[0]
    elif hints.get("year"):
        year = int(hints["year"])  # type: ignore[arg-type]
    elif xmp.get("date"):
        ym = YEAR_RE.search(xmp["date"])
        if ym:
            year = int(ym.group(1))
    elif info.get("CreationDate"):
        dm = PDF_DATE_RE.search(info["CreationDate"])
        if dm:
            year = int(dm.group(1))
    elif arxiv_id and re.match(r"\d{4}\.", arxiv_id):
        yy = int(arxiv_id[:2])
        year = 2000 + yy if yy <= 35 else 1900 + yy

    abstract = _extract_abstract(text) or xmp.get("description", "")
    keywords = _extract_keywords(text, info.get("Keywords", "") or xmp.get("keywords", ""))
    venue = _extract_venue(text, info)
    references = _extract_references(text)

    entry_type = "article"
    if arxiv_id and not venue:
        venue = "arXiv preprint"
        entry_type = "misc"
    elif venue and any(k in venue.lower() for k in ("conference", "proceedings", "neurips", "icml", "iclr", "cvpr", "acl", "emnlp", "aaai", "kdd")):
        entry_type = "inproceedings"

    record = PaperRecord(
        title=re.sub(r"\s+", " ", title).strip(),
        authors=authors,
        year=year,
        venue=venue,
        entry_type=entry_type,
        doi=doi,
        arxiv_id=arxiv_id,
        url=f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id and not doi else (f"https://doi.org/{doi}" if doi else ""),
        abstract=abstract,
        keywords=keywords,
        topic=topic or (keywords[0] if keywords else ""),
        source_path=str(path.resolve()),
        file_hash=raw.file_hash,
        full_text=text,
        references=references,
    )
    record.citation_key = generate_citation_key(record)
    return record


def extract_metadata(pdf_path: str | Path, topic: str = "") -> PaperRecord:
    """Read a PDF file and extract a structured PaperRecord."""
    raw = read_pdf(pdf_path)
    return extract_metadata_from_raw(raw, topic=topic)
