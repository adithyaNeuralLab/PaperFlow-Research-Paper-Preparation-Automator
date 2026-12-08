"""Batch processing, parallel PDF extraction, caching, incremental indexing, recovery, logging, and profiling."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
import hashlib
import json
import logging
import time
from typing import Any, Callable, Iterator

from .metadata import extract_metadata
from .models import PaperRecord


def get_logger(name: str = "paperflow", structured: bool = False, level: int = logging.INFO) -> logging.Logger:
    """Create or retrieve a configured PaperFlow logger (plain or JSON structured)."""
    logger = logging.getLogger(name)
    logger.setLevel(level)
    if not logger.handlers:
        handler = logging.StreamHandler()
        if structured:
            formatter = logging.Formatter(
                '{"time":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","msg":"%(message)s"}'
            )
        else:
            formatter = logging.Formatter("[%(levelname)s] %(name)s: %(message)s")
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    return logger


@dataclass
class Profiler:
    """Lightweight stage profiler tracking elapsed milliseconds and item throughput."""

    timings_ms: dict[str, float] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)

    @contextmanager
    def track(self, stage: str, item_count: int = 0) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            elapsed = (time.perf_counter() - start) * 1000.0
            self.timings_ms[stage] = round(self.timings_ms.get(stage, 0.0) + elapsed, 3)
            if item_count:
                self.counts[stage] = self.counts.get(stage, 0) + item_count

    def summary(self) -> dict[str, Any]:
        return {
            "timings_ms": dict(self.timings_ms),
            "counts": dict(self.counts),
            "total_ms": round(sum(self.timings_ms.values()), 3),
        }


class ResponseCache:
    """Simple JSON disk + in-memory cache with TTL for API responses and extractions."""

    def __init__(self, cache_dir: str | Path | None = None, ttl_seconds: int = 86400) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.ttl_seconds = ttl_seconds
        self._mem: dict[str, tuple[float, Any]] = {}

    @staticmethod
    def _key_hash(key: str) -> str:
        return hashlib.sha256(key.encode("utf-8")).hexdigest()

    def get(self, key: str) -> Any | None:
        now = time.time()
        if key in self._mem:
            ts, val = self._mem[key]
            if now - ts <= self.ttl_seconds:
                return val
            del self._mem[key]
        if self.cache_dir:
            fp = self.cache_dir / f"{self._key_hash(key)}.json"
            if fp.exists():
                try:
                    obj = json.loads(fp.read_text(encoding="utf-8"))
                    if now - float(obj.get("ts", 0)) <= self.ttl_seconds:
                        self._mem[key] = (float(obj["ts"]), obj["value"])
                        return obj["value"]
                    fp.unlink(missing_ok=True)
                except Exception:
                    pass
        return None

    def set(self, key: str, value: Any) -> None:
        ts = time.time()
        self._mem[key] = (ts, value)
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            fp = self.cache_dir / f"{self._key_hash(key)}.json"
            fp.write_text(json.dumps({"ts": ts, "value": value}, ensure_ascii=False), encoding="utf-8")


class IncrementalIndex:
    """Tracks file mtimes and sizes so unchanged PDFs are skipped on re-ingestion."""

    def __init__(self, index_file: str | Path = ".paperflow_index.json") -> None:
        self.index_file = Path(index_file)
        self.entries: dict[str, dict[str, Any]] = {}
        if self.index_file.exists():
            self.load()

    def load(self) -> None:
        self.entries = json.loads(self.index_file.read_text(encoding="utf-8"))

    def save(self) -> None:
        self.index_file.parent.mkdir(parents=True, exist_ok=True)
        self.index_file.write_text(json.dumps(self.entries, indent=2), encoding="utf-8")

    def needs_processing(self, path: Path) -> bool:
        key = str(path.resolve())
        stat = path.stat()
        rec = self.entries.get(key)
        if not rec:
            return True
        return rec.get("mtime_ns") != stat.st_mtime_ns or rec.get("size") != stat.st_size

    def mark_processed(self, path: Path, paper_id: str) -> None:
        stat = path.stat()
        self.entries[str(path.resolve())] = {
            "mtime_ns": stat.st_mtime_ns,
            "size": stat.st_size,
            "paper_id": paper_id,
        }


class CheckpointManager:
    """Persists completed pipeline stages and processed items for crash recovery."""

    def __init__(self, checkpoint_file: str | Path = ".paperflow_checkpoint.json") -> None:
        self.checkpoint_file = Path(checkpoint_file)
        self.state: dict[str, Any] = {"completed_stages": [], "processed_files": []}
        if self.checkpoint_file.exists():
            self.state = json.loads(self.checkpoint_file.read_text(encoding="utf-8"))

    def is_stage_done(self, stage: str) -> bool:
        return stage in self.state.get("completed_stages", [])

    def mark_stage_done(self, stage: str) -> None:
        if stage not in self.state["completed_stages"]:
            self.state["completed_stages"].append(stage)
        self._save()

    def is_file_done(self, path: str | Path) -> bool:
        return str(Path(path).resolve()) in self.state.get("processed_files", [])

    def mark_file_done(self, path: str | Path) -> None:
        key = str(Path(path).resolve())
        if key not in self.state["processed_files"]:
            self.state["processed_files"].append(key)
        self._save()

    def clear(self) -> None:
        self.state = {"completed_stages": [], "processed_files": []}
        self.checkpoint_file.unlink(missing_ok=True)

    def _save(self) -> None:
        self.checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
        self.checkpoint_file.write_text(json.dumps(self.state, indent=2), encoding="utf-8")


def batch_extract_pdfs(
    pdf_paths: list[Path],
    topic: str = "",
    max_workers: int = 4,
    incremental_index: IncrementalIndex | None = None,
    checkpoint: CheckpointManager | None = None,
    extractor: Callable[[Path, str], PaperRecord] | None = None,
) -> tuple[list[PaperRecord], list[dict[str, str]]]:
    """Extract metadata from many PDFs in parallel with incremental indexing and checkpoint recovery."""
    fn = extractor or (lambda p, t: extract_metadata(p, topic=t))
    pending: list[Path] = []
    for p in pdf_paths:
        if incremental_index and not incremental_index.needs_processing(p):
            continue
        if checkpoint and checkpoint.is_file_done(p):
            continue
        pending.append(p)

    records: list[PaperRecord] = []
    errors: list[dict[str, str]] = []
    if not pending:
        return records, errors

    workers = max(1, min(max_workers, len(pending)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_map = {pool.submit(fn, p, topic): p for p in pending}
        for fut in as_completed(future_map):
            path = future_map[fut]
            try:
                rec = fut.result()
                records.append(rec)
                if incremental_index:
                    incremental_index.mark_processed(path, rec.paper_id)
                if checkpoint:
                    checkpoint.mark_file_done(path)
            except Exception as exc:
                errors.append({"path": str(path), "error": str(exc)})

    if incremental_index:
        incremental_index.save()
    return records, errors
