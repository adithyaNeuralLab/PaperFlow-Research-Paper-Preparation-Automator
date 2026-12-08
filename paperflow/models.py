"""Core data models for PaperFlow."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any
import hashlib
import re
import unicodedata


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_text(text: str) -> str:
    """Normalize unicode text by stripping accents, punctuation, and extra whitespace."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", ascii_text.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


@dataclass
class Author:
    """Represents a paper author with parsed name components."""

    full_name: str
    first_name: str = ""
    last_name: str = ""
    affiliation: str = ""

    def __post_init__(self) -> None:
        self.full_name = re.sub(r"\s+", " ", self.full_name).strip()
        if self.full_name and (not self.last_name or not self.first_name):
            first, last = self._split_name(self.full_name)
            if not self.first_name:
                self.first_name = first
            if not self.last_name:
                self.last_name = last
        if not self.full_name and (self.first_name or self.last_name):
            self.full_name = f"{self.first_name} {self.last_name}".strip()

    @staticmethod
    def _split_name(name: str) -> tuple[str, str]:
        if "," in name:
            parts = [p.strip() for p in name.split(",", 1)]
            return parts[1], parts[0]
        tokens = name.split()
        if len(tokens) == 1:
            return "", tokens[0]
        return " ".join(tokens[:-1]), tokens[-1]

    def format_last_first(self) -> str:
        """Return 'Last, First' representation."""
        if self.first_name and self.last_name:
            return f"{self.last_name}, {self.first_name}"
        return self.full_name

    def format_first_last(self) -> str:
        """Return 'First Last' representation."""
        if self.first_name and self.last_name:
            return f"{self.first_name} {self.last_name}"
        return self.full_name

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | str) -> Author:
        if isinstance(data, str):
            return cls(full_name=data)
        return cls(
            full_name=data.get("full_name", ""),
            first_name=data.get("first_name", ""),
            last_name=data.get("last_name", ""),
            affiliation=data.get("affiliation", ""),
        )


@dataclass
class PaperRecord:
    """Canonical representation of a research paper or bibliography reference."""

    paper_id: str = ""
    title: str = ""
    authors: list[Author] = field(default_factory=list)
    year: int | None = None
    venue: str = ""
    entry_type: str = "article"
    doi: str = ""
    arxiv_id: str = ""
    url: str = ""
    volume: str = ""
    issue: str = ""
    pages: str = ""
    publisher: str = ""
    abstract: str = ""
    keywords: list[str] = field(default_factory=list)
    topic: str = ""
    citation_key: str = ""
    source_path: str = ""
    organized_path: str = ""
    file_hash: str = ""
    full_text: str = ""
    references: list[str] = field(default_factory=list)
    methodology: str = ""
    datasets: list[str] = field(default_factory=list)
    metrics: list[str] = field(default_factory=list)
    key_findings: str = ""
    limitations: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    notes: str = ""
    citation_count: int = 0
    influential_citation_count: int = 0
    open_access_url: str = ""
    pdf_url: str = ""
    citations_in: list[str] = field(default_factory=list)
    citations_out: list[str] = field(default_factory=list)
    affiliations: list[str] = field(default_factory=list)
    reading_status: str = "unread"
    retraction_status: str = "active"
    version_group_id: str = ""
    version_stage: str = ""
    summary: dict[str, Any] = field(default_factory=dict)
    extracted_elements: dict[str, Any] = field(default_factory=dict)
    reproducibility: dict[str, Any] = field(default_factory=dict)
    added_at: str = field(default_factory=utc_now_iso)

    def __post_init__(self) -> None:
        self.authors = [
            a if isinstance(a, Author) else Author.from_dict(a)
            for a in self.authors
        ]
        self.doi = self._clean_doi(self.doi)
        self.arxiv_id = self._clean_arxiv(self.arxiv_id)
        if not self.paper_id:
            self.paper_id = self._generate_id()

    @staticmethod
    def _clean_doi(doi: str) -> str:
        if not doi:
            return ""
        cleaned = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi.strip(), flags=re.IGNORECASE)
        return cleaned.rstrip(".,;)")

    @staticmethod
    def _clean_arxiv(arxiv_id: str) -> str:
        if not arxiv_id:
            return ""
        cleaned = re.sub(r"^(arXiv:|https?://arxiv\.org/(abs|pdf)/)", "", arxiv_id.strip(), flags=re.IGNORECASE)
        cleaned = re.sub(r"\.pdf$", "", cleaned, flags=re.IGNORECASE)
        return cleaned.rstrip(".,;)")

    def _generate_id(self) -> str:
        seed = "|".join([
            self.file_hash,
            self.doi.lower(),
            self.arxiv_id.lower(),
            normalize_text(self.title),
            str(self.year or ""),
            self.source_path,
        ])
        if not seed.strip("|"):
            seed = utc_now_iso()
        return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]

    @property
    def first_author_last_name(self) -> str:
        if not self.authors:
            return "unknown"
        return self.authors[0].last_name or self.authors[0].full_name or "unknown"

    def metadata_richness_score(self) -> int:
        """Score how complete this record's metadata is (used to pick canonical duplicates)."""
        score = 0
        if self.title:
            score += 3
        if self.authors:
            score += 2 + min(len(self.authors), 3)
        if self.year:
            score += 2
        if self.venue:
            score += 2
        if self.doi:
            score += 4
        if self.arxiv_id:
            score += 2
        if self.abstract:
            score += 2
        if self.pages or self.volume:
            score += 1
        if self.source_path or self.organized_path:
            score += 2
        if self.keywords:
            score += 1
        return score

    def to_dict(self, include_full_text: bool = True) -> dict[str, Any]:
        data = asdict(self)
        if not include_full_text:
            data["full_text"] = ""
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PaperRecord:
        authors = [Author.from_dict(a) for a in data.get("authors", [])]
        return cls(
            paper_id=data.get("paper_id", ""),
            title=data.get("title", ""),
            authors=authors,
            year=data.get("year"),
            venue=data.get("venue", ""),
            entry_type=data.get("entry_type", "article"),
            doi=data.get("doi", ""),
            arxiv_id=data.get("arxiv_id", ""),
            url=data.get("url", ""),
            volume=data.get("volume", ""),
            issue=data.get("issue", ""),
            pages=data.get("pages", ""),
            publisher=data.get("publisher", ""),
            abstract=data.get("abstract", ""),
            keywords=list(data.get("keywords", [])),
            topic=data.get("topic", ""),
            citation_key=data.get("citation_key", ""),
            source_path=data.get("source_path", ""),
            organized_path=data.get("organized_path", ""),
            file_hash=data.get("file_hash", ""),
            full_text=data.get("full_text", ""),
            references=list(data.get("references", [])),
            methodology=data.get("methodology", ""),
            datasets=list(data.get("datasets", [])),
            metrics=list(data.get("metrics", [])),
            key_findings=data.get("key_findings", ""),
            limitations=list(data.get("limitations", [])),
            tags=list(data.get("tags", [])),
            notes=data.get("notes", ""),
            citation_count=int(data.get("citation_count", 0) or 0),
            influential_citation_count=int(data.get("influential_citation_count", 0) or 0),
            open_access_url=data.get("open_access_url", ""),
            pdf_url=data.get("pdf_url", ""),
            citations_in=list(data.get("citations_in", [])),
            citations_out=list(data.get("citations_out", [])),
            affiliations=list(data.get("affiliations", [])),
            reading_status=data.get("reading_status", "unread"),
            retraction_status=data.get("retraction_status", "active"),
            version_group_id=data.get("version_group_id", ""),
            version_stage=data.get("version_stage", ""),
            summary=dict(data.get("summary", {})),
            extracted_elements=dict(data.get("extracted_elements", {})),
            reproducibility=dict(data.get("reproducibility", {})),
            added_at=data.get("added_at", utc_now_iso()),
        )


@dataclass
class OrganizationAction:
    """Represents a planned or executed file organization step."""

    paper_id: str
    source_path: str
    target_path: str
    mode: str  # "copy" or "move"
    status: str = "planned"  # "planned", "completed", "skipped", "error"
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DuplicateGroup:
    """A group of duplicate or near-duplicate paper/reference records."""

    group_id: str
    canonical_id: str
    member_ids: list[str]
    match_reason: str  # "file_hash", "doi", "arxiv_id", "fuzzy_title_author"
    confidence: float
    details: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ConsistencyIssue:
    """A single bibliography or citation consistency issue."""

    code: str
    severity: str  # "error", "warning", "info"
    message: str
    paper_id: str = ""
    citation_key: str = ""
    field_name: str = ""
    suggestion: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ConsistencyReport:
    """Aggregated bibliography consistency check report."""

    total_entries: int
    issues: list[ConsistencyIssue] = field(default_factory=list)
    checked_at: str = field(default_factory=utc_now_iso)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "warning")

    @property
    def info_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "info")

    @property
    def is_clean(self) -> bool:
        return self.error_count == 0 and self.warning_count == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_entries": self.total_entries,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "info_count": self.info_count,
            "is_clean": self.is_clean,
            "checked_at": self.checked_at,
            "issues": [i.to_dict() for i in self.issues],
        }


@dataclass
class ResearchGap:
    """A tracked research gap linked to literature evidence."""

    gap_id: str
    title: str
    description: str
    category: str = "methodology"  # methodology, dataset, evaluation, theory, scalability, domain
    priority: str = "medium"  # high, medium, low
    status: str = "open"  # open, in_progress, addressed
    related_paper_ids: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    proposed_direction: str = ""
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ResearchGap:
        return cls(
            gap_id=data["gap_id"],
            title=data["title"],
            description=data.get("description", ""),
            category=data.get("category", "methodology"),
            priority=data.get("priority", "medium"),
            status=data.get("status", "open"),
            related_paper_ids=list(data.get("related_paper_ids", [])),
            evidence=list(data.get("evidence", [])),
            proposed_direction=data.get("proposed_direction", ""),
            created_at=data.get("created_at", utc_now_iso()),
        )


@dataclass
class ReviewRow:
    """A single structured row in a literature review synthesis table."""

    paper_id: str
    citation_key: str
    authors: str
    year: str
    venue: str
    title: str
    topic: str
    methodology: str
    datasets: str
    metrics: str
    key_findings: str
    limitations: str
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
