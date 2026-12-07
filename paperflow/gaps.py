"""Research gap extraction, tracking, and coverage analysis."""

from __future__ import annotations

import hashlib
import re

from .models import PaperRecord, ResearchGap, normalize_text

GAP_CATEGORY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "dataset",
        re.compile(
            r"\b(dataset|corpus|corpora|benchmark|annotation|labeled data|training data|sample size|data scarcity)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "evaluation",
        re.compile(
            r"\b(evaluat|metric|baseline|ablation|reproducib|human evaluation|benchmarking|fair comparison)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "scalability",
        re.compile(
            r"\b(scalab|computational cost|latency|memory|compute|runtime|inference speed|large-scale|throughput)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "theory",
        re.compile(
            r"\b(theoret|guarantee|convergence|identifiab|generalization bound|interpretabilit|explainabilit)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "domain",
        re.compile(
            r"\b(generaliz|cross-domain|real-world|clinical|multilingual|out-of-distribution|low-resource)\b",
            re.IGNORECASE,
        ),
    ),
]

GAP_SENTENCE_CUES = re.compile(
    r"\b("
    r"future work|remains? (?:an? )?(?:open|unexplored|unsolved|unclear|challenge)|"
    r"underexplored|unexplored|little attention|few studies|scarcity|"
    r"limitation|limited to|does not scale|fail(?:s)? to|struggle(?:s)? with|"
    r"lack of|insufficient|open challenge|open problem|has not been (?:explored|studied|evaluated)|"
    r"not yet|challenging to|cannot handle|requires? further|rely on|relies on"
    r")\b",
    re.IGNORECASE,
)


def classify_gap_category(text: str) -> str:
    """Classify a gap statement into a standard research dimension."""
    for category, pattern in GAP_CATEGORY_PATTERNS:
        if pattern.search(text):
            return category
    return "methodology"


def _make_gap_id(title: str, category: str) -> str:
    seed = f"{category}:{normalize_text(title)}"
    return "gap_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:8]


def extract_gaps_from_papers(records: list[PaperRecord]) -> list[ResearchGap]:
    """Automatically discover candidate research gaps from paper abstracts, full text, and limitations."""
    gaps_by_norm: dict[str, ResearchGap] = {}

    for rec in records:
        candidate_sentences: list[str] = []
        # 1. Explicit limitations already on the record
        candidate_sentences.extend(rec.limitations)

        # 2. Scan abstract and full text
        corpus = "\n".join(p for p in (rec.abstract, rec.full_text) if p)
        if corpus:
            sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", corpus))
            for sent in sentences:
                sent_clean = sent.strip()
                if 20 <= len(sent_clean) <= 350 and GAP_SENTENCE_CUES.search(sent_clean):
                    candidate_sentences.append(sent_clean)

        for sent in candidate_sentences:
            norm = normalize_text(sent)
            if not norm:
                continue
            category = classify_gap_category(sent)
            # Shorten title to first 90 chars cleanly
            title = sent if len(sent) <= 90 else sent[:87].rsplit(" ", 1)[0] + "..."
            existing = gaps_by_norm.get(norm)
            if existing:
                if rec.paper_id not in existing.related_paper_ids:
                    existing.related_paper_ids.append(rec.paper_id)
                ev = f"[{rec.citation_key or rec.paper_id}] {sent}"
                if ev not in existing.evidence:
                    existing.evidence.append(ev)
                if len(existing.related_paper_ids) >= 2:
                    existing.priority = "high"
            else:
                gid = _make_gap_id(title, category)
                gaps_by_norm[norm] = ResearchGap(
                    gap_id=gid,
                    title=title,
                    description=sent,
                    category=category,
                    priority="medium",
                    status="open",
                    related_paper_ids=[rec.paper_id],
                    evidence=[f"[{rec.citation_key or rec.paper_id}] {sent}"],
                )

    return list(gaps_by_norm.values())


def analyze_coverage_gaps(records: list[PaperRecord]) -> dict[str, object]:
    """Analyze topic, year, methodology, and dataset coverage to surface structural gaps."""
    topics: dict[str, int] = {}
    years: dict[int, int] = {}
    datasets: dict[str, int] = {}
    methods: dict[str, int] = {}
    missing_eval_papers: list[str] = []

    for rec in records:
        t = rec.topic or (rec.keywords[0] if rec.keywords else "Uncategorized")
        topics[t] = topics.get(t, 0) + 1
        if rec.year:
            years[rec.year] = years.get(rec.year, 0) + 1
        for ds in rec.datasets:
            datasets[ds] = datasets.get(ds, 0) + 1
        if rec.methodology:
            methods[rec.methodology] = methods.get(rec.methodology, 0) + 1
        if not rec.metrics and not rec.datasets:
            missing_eval_papers.append(rec.citation_key or rec.paper_id)

    underrepresented_topics = [t for t, count in topics.items() if count == 1]
    return {
        "total_papers": len(records),
        "topic_distribution": dict(sorted(topics.items())),
        "year_distribution": dict(sorted(years.items())),
        "dataset_distribution": dict(sorted(datasets.items())),
        "methodology_distribution": dict(sorted(methods.items())),
        "underrepresented_topics": underrepresented_topics,
        "papers_without_eval_metadata": missing_eval_papers,
    }


def upsert_gap(gaps: list[ResearchGap], new_gap: ResearchGap) -> list[ResearchGap]:
    """Insert or update a ResearchGap by gap_id."""
    for idx, existing in enumerate(gaps):
        if existing.gap_id == new_gap.gap_id:
            gaps[idx] = new_gap
            return gaps
    gaps.append(new_gap)
    return gaps


def update_gap_status(gaps: list[ResearchGap], gap_id: str, status: str) -> ResearchGap:
    """Update the status of a tracked gap ('open', 'in_progress', 'addressed')."""
    valid = {"open", "in_progress", "addressed"}
    if status not in valid:
        raise ValueError(f"Invalid gap status '{status}'. Expected one of: {', '.join(sorted(valid))}")
    for gap in gaps:
        if gap.gap_id == gap_id:
            gap.status = status
            return gap
    raise KeyError(f"Research gap not found: {gap_id}")


def format_gaps_report(gaps: list[ResearchGap], coverage: dict[str, object] | None = None) -> str:
    """Format tracked research gaps and coverage summary as Markdown."""
    lines = ["# Research Gaps Tracker", ""]
    open_count = sum(1 for g in gaps if g.status == "open")
    in_prog = sum(1 for g in gaps if g.status == "in_progress")
    addressed = sum(1 for g in gaps if g.status == "addressed")
    lines.extend([
        f"- **Total tracked gaps:** {len(gaps)}",
        f"- **Open:** {open_count} | **In Progress:** {in_prog} | **Addressed:** {addressed}",
        "",
    ])

    if coverage:
        lines.append("## Literature Coverage Summary")
        lines.append("")
        lines.append(f"- **Papers analyzed:** {coverage.get('total_papers', 0)}")
        topics = coverage.get("topic_distribution", {})
        if topics:
            lines.append(f"- **Topics:** {topics}")
        under = coverage.get("underrepresented_topics", [])
        if under:
            lines.append(f"- **Underrepresented topics (single paper):** {', '.join(under)}")
        lines.append("")

    lines.append("## Tracked Gaps")
    lines.append("")
    if not gaps:
        lines.append("No research gaps recorded yet.")
        return "\n".join(lines) + "\n"

    priority_order = {"high": 0, "medium": 1, "low": 2}
    ordered = sorted(gaps, key=lambda g: (priority_order.get(g.priority, 3), g.status))

    lines.append("| ID | Title | Category | Priority | Status | Papers |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for g in ordered:
        papers_str = ", ".join(g.related_paper_ids) if g.related_paper_ids else "-"
        title_esc = g.title.replace("|", "\\|")
        lines.append(f"| `{g.gap_id}` | {title_esc} | {g.category} | {g.priority} | {g.status} | {papers_str} |")

    lines.append("")
    lines.append("## Gap Details")
    lines.append("")
    for g in ordered:
        lines.append(f"### {g.gap_id}: {g.title}")
        lines.append(f"- **Category:** {g.category} | **Priority:** {g.priority} | **Status:** {g.status}")
        if g.description:
            lines.append(f"- **Description:** {g.description}")
        if g.proposed_direction:
            lines.append(f"- **Proposed Direction:** {g.proposed_direction}")
        if g.evidence:
            lines.append("- **Evidence:**")
            for ev in g.evidence:
                lines.append(f"  - {ev}")
        lines.append("")

    return "\n".join(lines)
