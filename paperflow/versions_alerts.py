"""Paper version management, retraction tracking, and research publication alerts."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import re
from typing import Any

from .dedup import title_similarity
from .models import PaperRecord, ResearchGap, normalize_text, utc_now_iso


@dataclass
class PaperVersionLink:
    """Represents a version relationship within a paper's publication lifecycle."""

    version_group_id: str
    paper_id: str
    stage: str  # preprint, conference, journal_extension, revision, correction, retraction
    year: int | None = None
    venue: str = ""
    doi: str = ""
    arxiv_id: str = ""
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class VersionTracker:
    """Tracks paper versions across preprints, conference papers, journal extensions, corrections, and retractions."""

    STAGE_ORDER = {
        "preprint": 1,
        "conference": 2,
        "journal_extension": 3,
        "revision": 4,
        "correction": 5,
        "retraction": 6,
    }

    @classmethod
    def infer_stage(cls, record: PaperRecord) -> str:
        if record.retraction_status == "retracted" or "retract" in (record.title or "").lower():
            return "retraction"
        if "erratum" in (record.title or "").lower() or "corrigendum" in (record.title or "").lower():
            return "correction"
        if record.version_stage:
            return record.version_stage
        if record.arxiv_id and (not record.venue or "arxiv" in record.venue.lower()):
            return "preprint"
        if record.entry_type == "inproceedings":
            return "conference"
        if record.entry_type == "article" and record.venue:
            return "journal_extension"
        return "revision"

    @classmethod
    def group_versions(cls, records: list[PaperRecord], threshold: float = 0.80) -> dict[str, list[PaperVersionLink]]:
        """Cluster records representing versions of the same work and assign version_group_id."""
        groups: list[list[PaperRecord]] = []
        for rec in records:
            placed = False
            for grp in groups:
                anchor = grp[0]
                same_arxiv = bool(
                    rec.arxiv_id
                    and anchor.arxiv_id
                    and re.sub(r"v\d+$", "", rec.arxiv_id) == re.sub(r"v\d+$", "", anchor.arxiv_id)
                )
                clean_rec_title = re.sub(r"^(?:retracted|erratum|corrigendum|correction)\s*:\s*", "", rec.title, flags=re.I)
                clean_anc_title = re.sub(r"^(?:retracted|erratum|corrigendum|correction)\s*:\s*", "", anchor.title, flags=re.I)
                sim = title_similarity(clean_rec_title, clean_anc_title)
                if same_arxiv or sim >= threshold:
                    grp.append(rec)
                    placed = True
                    break
            if not placed:
                groups.append([rec])

        result: dict[str, list[PaperVersionLink]] = {}
        for grp in groups:
            gid = grp[0].version_group_id or ("vg_" + hashlib.sha1(normalize_text(grp[0].title).encode("utf-8")).hexdigest()[:8])
            links: list[PaperVersionLink] = []
            for rec in grp:
                stage = cls.infer_stage(rec)
                rec.version_group_id = gid
                rec.version_stage = stage
                if stage == "retraction":
                    rec.retraction_status = "retracted"
                elif stage == "correction" and rec.retraction_status == "active":
                    rec.retraction_status = "corrected"
                links.append(
                    PaperVersionLink(
                        version_group_id=gid,
                        paper_id=rec.paper_id,
                        stage=stage,
                        year=rec.year,
                        venue=rec.venue,
                        doi=rec.doi,
                        arxiv_id=rec.arxiv_id,
                    )
                )
            links.sort(key=lambda lk: (lk.year or 0, cls.STAGE_ORDER.get(lk.stage, 99)))
            result[gid] = links
        return result

    @staticmethod
    def flagged_retractions(records: list[PaperRecord]) -> list[PaperRecord]:
        return [r for r in records if r.retraction_status in ("retracted", "corrected")]


@dataclass
class AlertSubscription:
    """Saved research alert matching topics, keywords, authors, venues, or research gaps."""

    alert_id: str
    name: str
    keywords: list[str] = field(default_factory=list)
    authors: list[str] = field(default_factory=list)
    venues: list[str] = field(default_factory=list)
    min_year: int | None = None
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AlertSubscription:
        return cls(
            alert_id=data["alert_id"],
            name=data["name"],
            keywords=list(data.get("keywords", [])),
            authors=list(data.get("authors", [])),
            venues=list(data.get("venues", [])),
            min_year=data.get("min_year"),
            created_at=data.get("created_at", utc_now_iso()),
        )


@dataclass
class AlertMatch:
    """Notification produced when a paper matches a saved AlertSubscription."""

    alert_id: str
    alert_name: str
    paper_id: str
    title: str
    matched_terms: list[str]
    score: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AlertManager:
    """Manages saved alert subscriptions and evaluates new papers against them."""

    def __init__(self, subscriptions: list[AlertSubscription] | None = None) -> None:
        self.subscriptions: list[AlertSubscription] = subscriptions or []

    def add_subscription(
        self,
        name: str,
        keywords: list[str] | None = None,
        authors: list[str] | None = None,
        venues: list[str] | None = None,
        min_year: int | None = None,
    ) -> AlertSubscription:
        aid = "alert_" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
        sub = AlertSubscription(
            alert_id=aid,
            name=name,
            keywords=list(keywords or []),
            authors=list(authors or []),
            venues=list(venues or []),
            min_year=min_year,
        )
        self.subscriptions = [s for s in self.subscriptions if s.alert_id != aid]
        self.subscriptions.append(sub)
        return sub

    def subscribe_to_gap(self, gap: ResearchGap, min_year: int | None = None) -> AlertSubscription:
        """Create an alert subscription automatically from a tracked ResearchGap."""
        tokens = [w for w in normalize_text(gap.title).split() if len(w) >= 4][:6]
        return self.add_subscription(
            name=f"Gap: {gap.title[:50]}",
            keywords=tokens,
            min_year=min_year,
        )

    def match_papers(self, candidates: list[PaperRecord]) -> list[AlertMatch]:
        """Evaluate candidate papers against all saved subscriptions."""
        matches: list[AlertMatch] = []
        for sub in self.subscriptions:
            for rec in candidates:
                if sub.min_year and rec.year and rec.year < sub.min_year:
                    continue
                matched_terms: list[str] = []
                haystack = normalize_text(
                    " ".join([rec.title, rec.abstract, rec.topic, " ".join(rec.keywords)])
                )
                for kw in sub.keywords:
                    nkw = normalize_text(kw)
                    if nkw and nkw in haystack:
                        matched_terms.append(f"kw:{kw}")
                author_hay = normalize_text(" ".join(a.full_name for a in rec.authors))
                for auth in sub.authors:
                    na = normalize_text(auth)
                    if na and na in author_hay:
                        matched_terms.append(f"author:{auth}")
                venue_hay = normalize_text(rec.venue)
                for ven in sub.venues:
                    nv = normalize_text(ven)
                    if nv and nv in venue_hay:
                        matched_terms.append(f"venue:{ven}")

                if matched_terms:
                    denom = max(1, len(sub.keywords) + len(sub.authors) + len(sub.venues))
                    score = round(min(1.0, len(matched_terms) / denom), 3)
                    matches.append(
                        AlertMatch(
                            alert_id=sub.alert_id,
                            alert_name=sub.name,
                            paper_id=rec.paper_id,
                            title=rec.title,
                            matched_terms=matched_terms,
                            score=score,
                        )
                    )
        matches.sort(key=lambda m: m.score, reverse=True)
        return matches
