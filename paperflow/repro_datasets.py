"""Reproducibility metadata tracking and dataset/benchmark analytics."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
from typing import Any

from .models import PaperRecord

GIT_URL_RE = re.compile(r"https?://(?:github\.com|gitlab\.com|bitbucket\.org)/[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+", re.I)
HF_URL_RE = re.compile(r"https?://huggingface\.co/(?:datasets/)?[A-Za-z0-9_.\-/]+", re.I)


@dataclass
class ReproducibilityProfile:
    """Tracks code, data, environment, hyperparameters, and metrics for a paper."""

    paper_id: str
    citation_key: str
    git_repos: list[str] = field(default_factory=list)
    dataset_urls: list[str] = field(default_factory=list)
    code_available: bool = False
    model_config: str = ""
    hyperparameters: list[str] = field(default_factory=list)
    environment: str = ""
    reported_metrics: list[str] = field(default_factory=list)
    reproducibility_score: float = 0.0  # 0..1

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_reproducibility_profile(record: PaperRecord) -> ReproducibilityProfile:
    """Extract and compute reproducibility metadata from a PaperRecord."""
    corpus = "\n".join(p for p in (record.abstract, record.full_text, record.url, record.notes) if p)
    existing = record.reproducibility or {}

    git_repos = list(dict.fromkeys(list(existing.get("git_repos", [])) + GIT_URL_RE.findall(corpus)))
    dataset_urls = list(dict.fromkeys(list(existing.get("dataset_urls", [])) + HF_URL_RE.findall(corpus)))
    code_available = bool(existing.get("code_available") or git_repos or re.search(r"\b(code is available|open-source|github\.com)\b", corpus, re.I))

    hparams = list(existing.get("hyperparameters", []))
    for m in re.finditer(r"\b(learning rate\s*(?:=|of)?\s*[\deE.\-]+|batch size\s*(?:=|of)?\s*\d+|epochs?\s*(?:=|of)?\s*\d+)\b", corpus, re.I):
        if m.group(1) not in hparams:
            hparams.append(m.group(1))

    env = str(existing.get("environment", ""))
    if not env:
        env_m = re.search(r"\b((?:\d+\s*x\s*)?(?:A100|H100|V100|RTX\s*\d+|TPU\s*v\d+|PyTorch\s*[\d.]+|TensorFlow\s*[\d.]+))\b", corpus, re.I)
        if env_m:
            env = env_m.group(1)

    model_cfg = str(existing.get("model_config", record.methodology or ""))
    metrics = list(dict.fromkeys(list(existing.get("reported_metrics", [])) + list(record.metrics)))

    score_parts = [
        0.30 if code_available else 0.0,
        0.20 if (dataset_urls or record.datasets) else 0.0,
        0.20 if hparams else 0.0,
        0.15 if env else 0.0,
        0.15 if metrics else 0.0,
    ]
    score = round(sum(score_parts), 2)

    prof = ReproducibilityProfile(
        paper_id=record.paper_id,
        citation_key=record.citation_key,
        git_repos=git_repos,
        dataset_urls=dataset_urls,
        code_available=code_available,
        model_config=model_cfg,
        hyperparameters=hparams,
        environment=env,
        reported_metrics=metrics,
        reproducibility_score=score,
    )
    record.reproducibility = prof.to_dict()
    return prof


def analyze_datasets_and_benchmarks(records: list[PaperRecord]) -> dict[str, Any]:
    """Identify popular datasets, emerging benchmarks, evaluation metrics, and comparative opportunities."""
    dataset_counts: dict[str, int] = {}
    dataset_years: dict[str, list[int]] = {}
    metric_counts: dict[str, int] = {}
    dataset_methods: dict[str, set[str]] = {}
    all_methods: set[str] = set()

    for rec in records:
        if rec.methodology:
            all_methods.add(rec.methodology)
        for ds in rec.datasets:
            dataset_counts[ds] = dataset_counts.get(ds, 0) + 1
            if rec.year:
                dataset_years.setdefault(ds, []).append(rec.year)
            if rec.methodology:
                dataset_methods.setdefault(ds, set()).add(rec.methodology)
        for met in rec.metrics:
            metric_counts[met] = metric_counts.get(met, 0) + 1

    popular_datasets = sorted(dataset_counts.items(), key=lambda kv: kv[1], reverse=True)
    emerging_benchmarks = [
        ds for ds, yrs in dataset_years.items()
        if yrs and min(yrs) >= max(yrs) - 1 and dataset_counts.get(ds, 0) <= 2
    ]

    comparative_opportunities: list[dict[str, Any]] = []
    for ds, methods in dataset_methods.items():
        missing = sorted(all_methods - methods)
        if missing:
            comparative_opportunities.append(
                {
                    "dataset": ds,
                    "evaluated_methods": sorted(methods),
                    "untested_methods": missing,
                }
            )

    return {
        "popular_datasets": [{"dataset": d, "papers": c} for d, c in popular_datasets],
        "emerging_benchmarks": sorted(emerging_benchmarks),
        "evaluation_metrics": [{"metric": m, "papers": c} for m, c in sorted(metric_counts.items(), key=lambda kv: kv[1], reverse=True)],
        "comparative_opportunities": comparative_opportunities,
    }
