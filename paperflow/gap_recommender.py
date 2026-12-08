"""Intelligent research gap recommendation engine via cross-paper dimensional analysis."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
from typing import Any

from .models import PaperRecord, ResearchGap


@dataclass
class GapRecommendation:
    """Evidence-backed unexplored research combination recommended by cross-paper comparison."""

    recommendation_id: str
    title: str
    rationale: str
    methodology: str
    dataset: str
    domain: str
    evaluation_metric: str
    novelty_score: float
    supporting_paper_ids: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)

    def to_research_gap(self) -> ResearchGap:
        return ResearchGap(
            gap_id=self.recommendation_id,
            title=self.title,
            description=self.rationale,
            category="methodology" if self.methodology else "dataset",
            priority="high" if self.novelty_score >= 0.75 else "medium",
            status="open",
            related_paper_ids=list(self.supporting_paper_ids),
            evidence=list(self.evidence),
            proposed_direction=f"Evaluate {self.methodology} on {self.dataset} ({self.domain}) using {self.evaluation_metric}.",
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def build_coverage_matrix(records: list[PaperRecord]) -> dict[str, Any]:
    """Build a methodology x dataset coverage count matrix across the paper library."""
    methods: set[str] = set()
    datasets: set[str] = set()
    domains: set[str] = set()
    metrics: set[str] = set()
    cell_papers: dict[tuple[str, str], list[str]] = {}

    for rec in records:
        m = rec.methodology.split(",")[0].strip() if rec.methodology else "Unspecified"
        d = rec.topic or (rec.keywords[0] if rec.keywords else "General")
        methods.add(m)
        domains.add(d)
        ds_list = rec.datasets or ["Unspecified"]
        for ds in ds_list:
            datasets.add(ds)
            cell_papers.setdefault((m, ds), []).append(rec.citation_key or rec.paper_id)
        for met in rec.metrics:
            metrics.add(met)

    sorted_methods = sorted(methods)
    sorted_datasets = sorted(datasets)
    matrix = {
        m: {ds: len(cell_papers.get((m, ds), [])) for ds in sorted_datasets}
        for m in sorted_methods
    }
    return {
        "methods": sorted_methods,
        "datasets": sorted_datasets,
        "domains": sorted(domains),
        "metrics": sorted(metrics),
        "matrix": matrix,
        "cell_papers": {f"{m}::{ds}": pids for (m, ds), pids in cell_papers.items()},
    }


def recommend_research_gaps(
    records: list[PaperRecord],
    max_recommendations: int = 10,
) -> list[GapRecommendation]:
    """Identify unexplored combinations of methodologies, datasets, domains, and evaluation techniques."""
    if len(records) < 2:
        return []

    cov = build_coverage_matrix(records)
    methods = [m for m in cov["methods"] if m != "Unspecified"]
    datasets = [d for d in cov["datasets"] if d != "Unspecified"]
    metrics = cov["metrics"] or ["Standard benchmark metric"]
    matrix = cov["matrix"]

    # Map supporting evidence per method and per dataset
    method_papers: dict[str, list[PaperRecord]] = {}
    dataset_papers: dict[str, list[PaperRecord]] = {}
    domain_by_dataset: dict[str, str] = {}
    for rec in records:
        m = rec.methodology.split(",")[0].strip() if rec.methodology else ""
        if m:
            method_papers.setdefault(m, []).append(rec)
        dom = rec.topic or (rec.keywords[0] if rec.keywords else "General")
        for ds in rec.datasets:
            dataset_papers.setdefault(ds, []).append(rec)
            domain_by_dataset.setdefault(ds, dom)

    recommendations: list[GapRecommendation] = []
    for m in methods:
        for ds in datasets:
            if matrix.get(m, {}).get(ds, 0) > 0:
                continue
            m_recs = method_papers.get(m, [])
            d_recs = dataset_papers.get(ds, [])
            if not m_recs or not d_recs:
                continue

            # Identify metrics used elsewhere on ds or with m
            m_metrics = {met for r in m_recs for met in r.metrics}
            d_metrics = {met for r in d_recs for met in r.metrics}
            missing_metrics = sorted(d_metrics - m_metrics)
            target_metric = missing_metrics[0] if missing_metrics else (sorted(d_metrics)[0] if d_metrics else metrics[0])
            dom = domain_by_dataset.get(ds, "General")

            support_ids = list(dict.fromkeys([r.paper_id for r in m_recs[:2]] + [r.paper_id for r in d_recs[:2]]))
            evidence = [
                f"Method '{m}' studied in [{r.citation_key or r.paper_id}] without '{ds}' evaluation."
                for r in m_recs[:2]
            ] + [
                f"Dataset '{ds}' ({dom}) benchmarked in [{r.citation_key or r.paper_id}] without '{m}'."
                for r in d_recs[:2]
            ]

            novelty = round(min(1.0, 0.55 + 0.1 * len(m_recs) + 0.1 * len(d_recs) + (0.1 if missing_metrics else 0.0)), 3)
            rid = "rec_" + hashlib.sha1(f"{m}|{ds}|{dom}".encode("utf-8")).hexdigest()[:8]
            recommendations.append(
                GapRecommendation(
                    recommendation_id=rid,
                    title=f"Unexplored combination: {m} on {ds} ({dom})",
                    rationale=(
                        f"Cross-paper analysis shows '{m}' has been applied in {len(m_recs)} paper(s) "
                        f"and '{ds}' in {len(d_recs)} paper(s), yet no study in the library evaluates "
                        f"'{m}' on '{ds}' using '{target_metric}'."
                    ),
                    methodology=m,
                    dataset=ds,
                    domain=dom,
                    evaluation_metric=target_metric,
                    novelty_score=novelty,
                    supporting_paper_ids=support_ids,
                    evidence=evidence,
                )
            )

    recommendations.sort(key=lambda r: r.novelty_score, reverse=True)
    return recommendations[:max_recommendations]
