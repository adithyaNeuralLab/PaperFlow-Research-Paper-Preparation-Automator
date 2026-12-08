"""Research timeline, project management, milestones, supervisor feedback, and PDF annotations."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
from typing import Any

from .models import PaperRecord, utc_now_iso

VALID_READING_STATUSES = ("unread", "skimming", "reading", "annotated", "synthesized")


@dataclass
class Milestone:
    """A research timeline milestone with deadline and completion status."""

    milestone_id: str
    title: str
    due_date: str  # ISO date e.g. 2026-12-31
    status: str = "pending"  # pending, in_progress, completed, overdue
    description: str = ""
    linked_paper_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Milestone:
        return cls(**data)


@dataclass
class SupervisorFeedback:
    """Feedback item from a supervisor or co-author linked to a milestone or paper."""

    feedback_id: str
    reviewer: str
    comment: str
    paper_id: str = ""
    milestone_id: str = ""
    resolved: bool = False
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SupervisorFeedback:
        return cls(**data)


@dataclass
class PDFAnnotation:
    """PDF annotation supporting highlights, bookmarks, comments, and sticky notes."""

    annotation_id: str
    paper_id: str
    kind: str  # highlight, bookmark, comment, sticky_note
    page: int = 1
    quote: str = ""
    note: str = ""
    color: str = "yellow"
    tags: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PDFAnnotation:
        return cls(**data)


class AnnotationStore:
    """Manages searchable PDF annotations across a paper library."""

    VALID_KINDS = ("highlight", "bookmark", "comment", "sticky_note")

    def __init__(self, annotations: list[PDFAnnotation] | None = None) -> None:
        self.annotations: list[PDFAnnotation] = annotations or []

    def add(
        self,
        paper_id: str,
        kind: str,
        page: int = 1,
        quote: str = "",
        note: str = "",
        color: str = "yellow",
        tags: list[str] | None = None,
    ) -> PDFAnnotation:
        if kind not in self.VALID_KINDS:
            raise ValueError(f"Invalid annotation kind '{kind}'. Expected one of {self.VALID_KINDS}")
        seed = f"{paper_id}:{kind}:{page}:{quote}:{note}:{len(self.annotations)}"
        aid = "ann_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]
        ann = PDFAnnotation(
            annotation_id=aid,
            paper_id=paper_id,
            kind=kind,
            page=max(1, page),
            quote=quote,
            note=note,
            color=color,
            tags=list(tags or []),
        )
        self.annotations.append(ann)
        return ann

    def for_paper(self, paper_id: str) -> list[PDFAnnotation]:
        return [a for a in self.annotations if a.paper_id == paper_id]

    def search(self, query: str) -> list[PDFAnnotation]:
        q = query.lower().strip()
        return [
            a for a in self.annotations
            if q in a.quote.lower() or q in a.note.lower() or any(q in t.lower() for t in a.tags)
        ]


class ResearchProjectTracker:
    """Tracks reading progress, milestones, deadlines, and supervisor feedback."""

    def __init__(
        self,
        milestones: list[Milestone] | None = None,
        feedback: list[SupervisorFeedback] | None = None,
    ) -> None:
        self.milestones: list[Milestone] = milestones or []
        self.feedback: list[SupervisorFeedback] = feedback or []

    @staticmethod
    def set_reading_status(record: PaperRecord, status: str) -> PaperRecord:
        if status not in VALID_READING_STATUSES:
            raise ValueError(f"Invalid reading status '{status}'. Expected one of {VALID_READING_STATUSES}")
        record.reading_status = status
        return record

    def add_milestone(
        self,
        title: str,
        due_date: str,
        description: str = "",
        linked_paper_ids: list[str] | None = None,
    ) -> Milestone:
        mid = "ms_" + hashlib.sha1(f"{title}:{due_date}".encode("utf-8")).hexdigest()[:8]
        ms = Milestone(
            milestone_id=mid,
            title=title,
            due_date=due_date,
            description=description,
            linked_paper_ids=list(linked_paper_ids or []),
        )
        self.milestones = [m for m in self.milestones if m.milestone_id != mid]
        self.milestones.append(ms)
        return ms

    def complete_milestone(self, milestone_id: str) -> Milestone:
        for m in self.milestones:
            if m.milestone_id == milestone_id:
                m.status = "completed"
                return m
        raise KeyError(f"Milestone not found: {milestone_id}")

    def add_feedback(
        self,
        reviewer: str,
        comment: str,
        paper_id: str = "",
        milestone_id: str = "",
    ) -> SupervisorFeedback:
        fid = "fb_" + hashlib.sha1(f"{reviewer}:{comment}:{len(self.feedback)}".encode("utf-8")).hexdigest()[:8]
        fb = SupervisorFeedback(
            feedback_id=fid,
            reviewer=reviewer,
            comment=comment,
            paper_id=paper_id,
            milestone_id=milestone_id,
        )
        self.feedback.append(fb)
        return fb

    def resolve_feedback(self, feedback_id: str) -> SupervisorFeedback:
        for fb in self.feedback:
            if fb.feedback_id == feedback_id:
                fb.resolved = True
                return fb
        raise KeyError(f"Feedback not found: {feedback_id}")

    def reading_summary(self, records: list[PaperRecord]) -> dict[str, Any]:
        counts = {s: 0 for s in VALID_READING_STATUSES}
        for r in records:
            st = r.reading_status if r.reading_status in counts else "unread"
            counts[st] += 1
        completed = counts["annotated"] + counts["synthesized"]
        total = len(records)
        return {
            "total_papers": total,
            "by_status": counts,
            "completion_pct": round((completed / total) * 100.0, 1) if total else 0.0,
            "milestones_total": len(self.milestones),
            "milestones_completed": sum(1 for m in self.milestones if m.status == "completed"),
            "open_feedback": sum(1 for f in self.feedback if not f.resolved),
        }
