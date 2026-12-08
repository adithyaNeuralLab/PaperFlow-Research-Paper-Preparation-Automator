"""Advanced bibliography validation: DOI resolution, Crossref verification, author/journal normalization."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import re
from typing import Any, Callable
import urllib.parse
import urllib.request

from .dedup import title_similarity
from .models import Author, PaperRecord, normalize_text
from .storage import PrivacyConfig

JOURNAL_ABBREVIATION_MAP: dict[str, str] = {
    "adv. neural inf. process. syst.": "Advances in Neural Information Processing Systems",
    "neurips": "Advances in Neural Information Processing Systems",
    "nips": "Advances in Neural Information Processing Systems",
    "proc. icml": "International Conference on Machine Learning",
    "icml": "International Conference on Machine Learning",
    "proc. iclr": "International Conference on Learning Representations",
    "iclr": "International Conference on Learning Representations",
    "proc. cvpr": "IEEE/CVF Conference on Computer Vision and Pattern Recognition",
    "cvpr": "IEEE/CVF Conference on Computer Vision and Pattern Recognition",
    "proc. acl": "Annual Meeting of the Association for Computational Linguistics",
    "acl": "Annual Meeting of the Association for Computational Linguistics",
    "proc. emnlp": "Conference on Empirical Methods in Natural Language Processing",
    "emnlp": "Conference on Empirical Methods in Natural Language Processing",
    "j. mach. learn. res.": "Journal of Machine Learning Research",
    "jmlr": "Journal of Machine Learning Research",
    "ieee trans. pattern anal. mach. intell.": "IEEE Transactions on Pattern Analysis and Machine Intelligence",
    "tpami": "IEEE Transactions on Pattern Analysis and Machine Intelligence",
    "nat. mach. intell.": "Nature Machine Intelligence",
}


def normalize_author_name(author: Author) -> Author:
    """Normalize author capitalization and split 'Last, First' or initials cleanly."""
    raw = re.sub(r"\s+", " ", author.full_name).strip()
    if "," in raw:
        parts = [p.strip() for p in raw.split(",", 1)]
        last, first = parts[0], parts[1]
    else:
        tokens = raw.split()
        if len(tokens) <= 1:
            first, last = "", raw
        else:
            first, last = " ".join(tokens[:-1]), tokens[-1]

    def _cap(s: str) -> str:
        return " ".join(w if w.isupper() and len(w) <= 3 else w.capitalize() for w in s.split())

    first_n = _cap(first)
    last_n = _cap(last)
    full_n = f"{first_n} {last_n}".strip() if first_n else last_n
    return Author(full_name=full_n, first_name=first_n, last_name=last_n, affiliation=author.affiliation)


def normalize_venue_name(venue: str, expand_abbreviations: bool = True) -> str:
    """Standardize known conference/journal abbreviations and spacing."""
    cleaned = re.sub(r"\s+", " ", venue or "").strip()
    if not cleaned:
        return ""
    if expand_abbreviations:
        key = cleaned.lower().rstrip(",")
        if key in JOURNAL_ABBREVIATION_MAP:
            return JOURNAL_ABBREVIATION_MAP[key]
        norm_key = normalize_text(cleaned)
        for abbr, full in JOURNAL_ABBREVIATION_MAP.items():
            if normalize_text(abbr) == norm_key:
                return full
    return cleaned


@dataclass
class ValidationResult:
    """Result of verifying and normalizing a PaperRecord against Crossref/DOI."""

    paper_id: str
    doi: str
    doi_valid: bool
    verified_against_crossref: bool
    title_match_score: float = 0.0
    fields_completed: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _default_crossref_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "PaperFlow/0.2.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read()


def verify_and_enrich_record(
    record: PaperRecord,
    http_get: Callable[[str], bytes] | None = None,
    privacy: PrivacyConfig | None = None,
    normalize_names: bool = True,
) -> ValidationResult:
    """Validate DOI, normalize author/journal names, and complete missing metadata from Crossref."""
    warnings: list[str] = []
    completed: list[str] = []

    if normalize_names:
        record.authors = [normalize_author_name(a) for a in record.authors]
        if record.venue:
            norm_v = normalize_venue_name(record.venue)
            if norm_v != record.venue:
                record.venue = norm_v
                completed.append("venue_normalized")

    doi_valid = bool(record.doi and re.match(r"^10\.\d{4,9}/\S+$", record.doi))
    if record.doi and not doi_valid:
        warnings.append(f"Malformed DOI: {record.doi}")

    priv = privacy or PrivacyConfig()
    if not doi_valid or not priv.is_provider_allowed("crossref"):
        return ValidationResult(
            paper_id=record.paper_id,
            doi=record.doi,
            doi_valid=doi_valid,
            verified_against_crossref=False,
            fields_completed=completed,
            warnings=warnings,
        )

    fetcher = http_get or _default_crossref_get
    url = f"https://api.crossref.org/works/{urllib.parse.quote(record.doi)}"
    try:
        payload = json.loads(fetcher(url).decode("utf-8"))
        msg = payload.get("message", {})
    except Exception as exc:
        warnings.append(f"Crossref lookup failed: {exc}")
        return ValidationResult(
            paper_id=record.paper_id,
            doi=record.doi,
            doi_valid=doi_valid,
            verified_against_crossref=False,
            fields_completed=completed,
            warnings=warnings,
        )

    cr_titles = msg.get("title") or []
    cr_title = cr_titles[0] if cr_titles else ""
    sim = title_similarity(record.title, cr_title) if (record.title and cr_title) else (1.0 if cr_title else 0.0)
    if record.title and cr_title and sim < 0.70:
        warnings.append(f"Title mismatch with Crossref ('{record.title}' vs '{cr_title}')")

    if not record.title and cr_title:
        record.title = cr_title
        completed.append("title")
    if not record.authors and msg.get("author"):
        record.authors = [
            normalize_author_name(
                Author(
                    full_name=f"{a.get('given', '')} {a.get('family', '')}".strip(),
                    first_name=a.get("given", ""),
                    last_name=a.get("family", ""),
                )
            )
            for a in msg["author"]
        ]
        completed.append("authors")
    if not record.year:
        issued = msg.get("issued", {}).get("date-parts", [[None]])
        if issued and issued[0] and issued[0][0]:
            record.year = int(issued[0][0])
            completed.append("year")
    if not record.venue and msg.get("container-title"):
        record.venue = normalize_venue_name(msg["container-title"][0])
        completed.append("venue")
    if not record.volume and msg.get("volume"):
        record.volume = str(msg["volume"])
        completed.append("volume")
    if not record.issue and msg.get("issue"):
        record.issue = str(msg["issue"])
        completed.append("issue")
    if not record.pages and msg.get("page"):
        record.pages = str(msg["page"])
        completed.append("pages")
    if not record.publisher and msg.get("publisher"):
        record.publisher = str(msg["publisher"])
        completed.append("publisher")
    if not record.citation_count and msg.get("is-referenced-by-count") is not None:
        record.citation_count = int(msg["is-referenced-by-count"])
        completed.append("citation_count")

    return ValidationResult(
        paper_id=record.paper_id,
        doi=record.doi,
        doi_valid=True,
        verified_against_crossref=True,
        title_match_score=round(sim, 3),
        fields_completed=completed,
        warnings=warnings,
    )
