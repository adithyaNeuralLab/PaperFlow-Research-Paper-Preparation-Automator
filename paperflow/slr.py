"""Systematic Literature Review (SLR) PRISMA workflow and quality assessment checklists."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .dedup import detect_duplicate_papers
from .models import PaperRecord, normalize_text, utc_now_iso


@dataclass
class SLRCriteria:
    """Configurable inclusion and exclusion criteria for PRISMA screening."""

    min_year: int | None = None
    max_year: int | None = None
    required_keywords: list[str] = field(default_factory=list)
    excluded_keywords: list[str] = field(default_factory=list)
    allowed_venues: list[str] = field(default_factory=list)
    require_abstract: bool = False
    exclude_retracted: bool = True

    def evaluate(self, record: PaperRecord) -> tuple[bool, list[str]]:
        """Return (included, reasons_if_excluded)."""
        reasons: list[str] = []
        if self.exclude_retracted and record.retraction_status == "retracted":
            reasons.append("Retracted publication")
        if self.min_year and (record.year is None or record.year < self.min_year):
            reasons.append(f"Year {record.year} < min_year {self.min_year}")
        if self.max_year and record.year is not None and record.year > self.max_year:
            reasons.append(f"Year {record.year} > max_year {self.max_year}")
        if self.require_abstract and not record.abstract.strip():
            reasons.append("Missing abstract")

        haystack = normalize_text(
            " ".join([record.title, record.abstract, record.topic, " ".join(record.keywords)])
        )
        if self.required_keywords:
            if not any(normalize_text(kw) in haystack for kw in self.required_keywords):
                reasons.append(f"Missing required keywords: {self.required_keywords}")
        for ekw in self.excluded_keywords:
            if normalize_text(ekw) in haystack:
                reasons.append(f"Contains excluded keyword: '{ekw}'")
        if self.allowed_venues:
            v_norm = normalize_text(record.venue)
            if not any(normalize_text(av) in v_norm for av in self.allowed_venues):
                reasons.append(f"Venue '{record.venue}' not in allowed_venues")

        return (len(reasons) == 0), reasons


@dataclass
class PRISMAStudyRecord:
    """Tracks a single study's progression through PRISMA stages."""

    paper_id: str
    title: str
    stage: str = "identified"  # identified, duplicate_removed, screened, eligible, included, excluded
    decision_reason: str = ""
    source_database: str = "local"
    updated_at: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PRISMAWorkflow:
    """Manages PRISMA identification, duplicate screening, eligibility, inclusion, and flow diagrams."""

    def __init__(self, criteria: SLRCriteria | None = None) -> None:
        self.criteria = criteria or SLRCriteria()
        self.studies: dict[str, PRISMAStudyRecord] = {}
        self.counts: dict[str, int] = {
            "identified": 0,
            "duplicates_removed": 0,
            "screened": 0,
            "excluded_screening": 0,
            "full_text_assessed": 0,
            "excluded_eligibility": 0,
            "included": 0,
        }

    def run_selection(self, records: list[PaperRecord], source_database: str = "library") -> dict[str, Any]:
        """Execute identification -> duplicate removal -> screening -> eligibility -> inclusion."""
        self.studies = {}
        self.counts = {k: 0 for k in self.counts}
        self.counts["identified"] = len(records)

        for rec in records:
            self.studies[rec.paper_id] = PRISMAStudyRecord(
                paper_id=rec.paper_id,
                title=rec.title,
                stage="identified",
                source_database=source_database,
            )

        # Duplicate screening
        dup_groups = detect_duplicate_papers(records)
        dup_remove_ids: set[str] = set()
        for grp in dup_groups:
            for mid in grp.member_ids:
                if mid != grp.canonical_id:
                    dup_remove_ids.add(mid)
                    self.studies[mid].stage = "duplicate_removed"
                    self.studies[mid].decision_reason = f"Duplicate of {grp.canonical_id} ({grp.match_reason})"

        self.counts["duplicates_removed"] = len(dup_remove_ids)
        unique_records = [r for r in records if r.paper_id not in dup_remove_ids]
        self.counts["screened"] = len(unique_records)

        eligible_records: list[PaperRecord] = []
        for rec in unique_records:
            ok, reasons = self.criteria.evaluate(rec)
            if ok:
                self.studies[rec.paper_id].stage = "eligible"
                eligible_records.append(rec)
            else:
                self.studies[rec.paper_id].stage = "excluded"
                self.studies[rec.paper_id].decision_reason = "; ".join(reasons)
                self.counts["excluded_screening"] += 1

        self.counts["full_text_assessed"] = len(eligible_records)
        for rec in eligible_records:
            # Final eligibility: if full_text or abstract exists when required, include
            self.studies[rec.paper_id].stage = "included"
            self.studies[rec.paper_id].decision_reason = "Meets all inclusion criteria"
            self.counts["included"] += 1

        return self.summary()

    def override_decision(self, paper_id: str, stage: str, reason: str = "") -> None:
        if paper_id not in self.studies:
            raise KeyError(f"Paper '{paper_id}' not in PRISMA workflow")
        prev = self.studies[paper_id].stage
        self.studies[paper_id].stage = stage
        self.studies[paper_id].decision_reason = reason
        if prev == "included" and stage == "excluded":
            self.counts["included"] = max(0, self.counts["included"] - 1)
            self.counts["excluded_eligibility"] += 1
        elif prev != "included" and stage == "included":
            self.counts["included"] += 1

    def summary(self) -> dict[str, Any]:
        return {
            "counts": dict(self.counts),
            "studies": [s.to_dict() for s in self.studies.values()],
        }

    def render_mermaid_diagram(self) -> str:
        """Render a PRISMA 2020 flow diagram in Mermaid syntax."""
        c = self.counts
        return "\n".join([
            "flowchart TD",
            f'    ID["Identification: Records identified (n = {c["identified"]})"]',
            f'    DUP["Duplicates removed (n = {c["duplicates_removed"]})"]',
            f'    SCR["Screening: Records screened (n = {c["screened"]})"]',
            f'    EXS["Excluded during screening (n = {c["excluded_screening"]})"]',
            f'    ELG["Eligibility: Full-text assessed (n = {c["full_text_assessed"]})"]',
            f'    EXE["Excluded at eligibility (n = {c["excluded_eligibility"]})"]',
            f'    INC["Included: Studies included in review (n = {c["included"]})"]',
            "    ID --> DUP",
            "    ID --> SCR",
            "    SCR --> EXS",
            "    SCR --> ELG",
            "    ELG --> EXE",
            "    ELG --> INC",
        ])

    def render_svg_diagram(self) -> str:
        """Render a standalone SVG PRISMA flow diagram."""
        c = self.counts
        boxes = [
            (40, 20, 320, 46, f"Identified: n = {c['identified']}", "#eef2ff"),
            (420, 20, 280, 46, f"Duplicates removed: n = {c['duplicates_removed']}", "#fef3c7"),
            (40, 100, 320, 46, f"Records screened: n = {c['screened']}", "#e0f2fe"),
            (420, 100, 280, 46, f"Excluded (screening): n = {c['excluded_screening']}", "#fee2e2"),
            (40, 180, 320, 46, f"Full-text assessed: n = {c['full_text_assessed']}", "#e0f2fe"),
            (420, 180, 280, 46, f"Excluded (eligibility): n = {c['excluded_eligibility']}", "#fee2e2"),
            (40, 260, 320, 46, f"Studies included: n = {c['included']}", "#dcfce7"),
        ]
        svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="740" height="330" font-family="sans-serif" font-size="13">']
        # Arrows
        for y1, y2 in ((66, 100), (146, 180), (226, 260)):
            svg.append(f'<line x1="200" y1="{y1}" x2="200" y2="{y2}" stroke="#475569" stroke-width="2"/>')
        for y in (43, 123, 203):
            svg.append(f'<line x1="360" y1="{y}" x2="420" y2="{y}" stroke="#475569" stroke-width="2"/>')
        for x, y, w, h, label, fill in boxes:
            svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{fill}" stroke="#334155"/>')
            svg.append(f'<text x="{x + 14}" y="{y + 28}" fill="#0f172a">{label}</text>')
        svg.append("</svg>")
        return "\n".join(svg)


DEFAULT_QUALITY_CRITERIA: list[dict[str, Any]] = [
    {"id": "methodology", "label": "Methodology Rigor", "weight": 1.0, "max_score": 2},
    {"id": "reproducibility", "label": "Reproducibility & Code/Data Availability", "weight": 1.0, "max_score": 2},
    {"id": "dataset_suitability", "label": "Dataset Suitability & Diversity", "weight": 1.0, "max_score": 2},
    {"id": "experimental_design", "label": "Experimental Design & Baselines", "weight": 1.0, "max_score": 2},
    {"id": "statistical_validity", "label": "Statistical Validity & Significance", "weight": 1.0, "max_score": 2},
    {"id": "reporting_quality", "label": "Reporting Clarity & Limitations Disclosure", "weight": 1.0, "max_score": 2},
]


@dataclass
class QualityAssessment:
    """Quality checklist evaluation for a single PaperRecord."""

    paper_id: str
    citation_key: str
    scores: dict[str, float]
    max_possible: float
    total_score: float
    percentage: float
    rating: str  # High, Moderate, Low
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class QualityChecklist:
    """Configurable quality assessment evaluator for research papers."""

    def __init__(self, criteria: list[dict[str, Any]] | None = None) -> None:
        self.criteria = criteria or list(DEFAULT_QUALITY_CRITERIA)

    def assess_paper(
        self,
        record: PaperRecord,
        manual_scores: dict[str, float] | None = None,
        notes: str = "",
    ) -> QualityAssessment:
        """Evaluate a paper automatically from metadata/text or explicit manual criterion scores."""
        scores: dict[str, float] = {}
        corpus = f"{record.abstract}\n{record.full_text}".lower()

        auto_signals = {
            "methodology": 2.0 if (record.methodology or "propose" in corpus) else 1.0,
            "reproducibility": 2.0 if (record.reproducibility.get("git_repo") or "github.com" in corpus or "reproduc" in corpus) else (1.0 if record.datasets else 0.5),
            "dataset_suitability": 2.0 if len(record.datasets) >= 2 else (1.0 if len(record.datasets) == 1 else 0.5),
            "experimental_design": 2.0 if ("ablation" in corpus or "baseline" in corpus or len(record.metrics) >= 2) else 1.0,
            "statistical_validity": 2.0 if any(t in corpus for t in ("p-value", "confidence interval", "std", "standard deviation", "statistical significance")) else 1.0,
            "reporting_quality": 2.0 if (record.abstract and (record.limitations or "limitation" in corpus)) else 1.0,
        }

        max_possible = 0.0
        total_score = 0.0
        for crit in self.criteria:
            cid = crit["id"]
            w = float(crit.get("weight", 1.0))
            m = float(crit.get("max_score", 2.0))
            raw_val = manual_scores[cid] if (manual_scores and cid in manual_scores) else min(m, auto_signals.get(cid, 1.0))
            clamped = max(0.0, min(m, float(raw_val)))
            scores[cid] = clamped
            max_possible += m * w
            total_score += clamped * w

        pct = round((total_score / max_possible) * 100.0, 1) if max_possible > 0 else 0.0
        rating = "High" if pct >= 75.0 else ("Moderate" if pct >= 50.0 else "Low")
        return QualityAssessment(
            paper_id=record.paper_id,
            citation_key=record.citation_key,
            scores=scores,
            max_possible=round(max_possible, 2),
            total_score=round(total_score, 2),
            percentage=pct,
            rating=rating,
            notes=notes,
        )
