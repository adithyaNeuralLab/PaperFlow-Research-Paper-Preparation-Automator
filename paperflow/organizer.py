"""Organize research PDFs into structured directory hierarchies with safe filenames."""

from __future__ import annotations

from pathlib import Path
import re
import shutil
import unicodedata

from .models import OrganizationAction, PaperRecord


def sanitize_filename_component(text: str, max_len: int = 50, default: str = "Unknown") -> str:
    """Convert text into a safe ASCII filesystem component."""
    if not text:
        return default
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9\s\-_]", "", ascii_text)
    cleaned = re.sub(r"[\s\-_]+", "_", cleaned).strip("_")
    if not cleaned:
        return default
    return cleaned[:max_len].rstrip("_") or default


def build_target_filename(record: PaperRecord) -> str:
    """Build a canonical filename like 'Vaswani_2017_Attention_Is_All_You_Need.pdf'."""
    author = sanitize_filename_component(record.first_author_last_name, max_len=24, default="Unknown")
    year = str(record.year) if record.year else "ND"
    stop_words = {"a", "an", "the", "of", "on", "in", "for", "to", "with", "and", "or"}
    words = [w for w in re.split(r"\s+", record.title or "") if w]
    filtered = [w for w in words if w.lower() not in stop_words] or words
    short_title = sanitize_filename_component("_".join(filtered[:6]), max_len=55, default="Untitled")
    return f"{author}_{year}_{short_title}.pdf"


def resolve_relative_folder(record: PaperRecord, strategy: str = "year_topic") -> Path:
    """Determine target subfolder path based on the chosen organization strategy."""
    year_dir = str(record.year) if record.year else "Undated"
    topic_dir = sanitize_filename_component(
        record.topic or (record.keywords[0] if record.keywords else "General"),
        max_len=40,
        default="General",
    )
    author_dir = sanitize_filename_component(record.first_author_last_name, max_len=30, default="Unknown")
    venue_dir = sanitize_filename_component(record.venue or "Unpublished", max_len=40, default="Unpublished")

    strategies = {
        "year": Path(year_dir),
        "topic": Path(topic_dir),
        "author": Path(author_dir),
        "venue": Path(venue_dir),
        "year_topic": Path(year_dir) / topic_dir,
        "topic_year": Path(topic_dir) / year_dir,
        "flat": Path("."),
    }
    if strategy not in strategies:
        raise ValueError(
            f"Unknown organization strategy '{strategy}'. Expected one of: {', '.join(sorted(strategies))}"
        )
    return strategies[strategy]


def _resolve_collision(candidate: Path, reserved_paths: set[Path]) -> Path:
    """Ensure target path does not collide with existing files or planned targets."""
    if not candidate.exists() and candidate not in reserved_paths:
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    parent = candidate.parent
    counter = 2
    while True:
        alt = parent / f"{stem}_{counter}{suffix}"
        if not alt.exists() and alt not in reserved_paths:
            return alt
        counter += 1


def organize_papers(
    records: list[PaperRecord],
    output_dir: str | Path,
    strategy: str = "year_topic",
    mode: str = "copy",
    dry_run: bool = False,
    skip_duplicates_by_hash: bool = True,
) -> list[OrganizationAction]:
    """Organize PDF files for the given PaperRecords into output_dir.

    Args:
        records: List of PaperRecord objects (must have valid source_path to be organized).
        output_dir: Destination root directory.
        strategy: One of 'year', 'topic', 'author', 'venue', 'year_topic', 'topic_year', 'flat'.
        mode: 'copy' or 'move'.
        dry_run: If True, compute actions without touching the filesystem.
        skip_duplicates_by_hash: Skip files whose SHA-256 hash was already placed.

    Returns:
        List of OrganizationAction objects describing planned or completed steps.
    """
    if mode not in ("copy", "move"):
        raise ValueError("mode must be 'copy' or 'move'")

    root = Path(output_dir).resolve()
    actions: list[OrganizationAction] = []
    seen_hashes: set[str] = set()
    reserved: set[Path] = set()

    for rec in records:
        if not rec.source_path:
            actions.append(
                OrganizationAction(
                    paper_id=rec.paper_id,
                    source_path="",
                    target_path="",
                    mode=mode,
                    status="skipped",
                    reason="No source_path associated with record",
                )
            )
            continue

        src = Path(rec.source_path)
        if not src.exists():
            actions.append(
                OrganizationAction(
                    paper_id=rec.paper_id,
                    source_path=str(src),
                    target_path="",
                    mode=mode,
                    status="error",
                    reason="Source PDF file does not exist",
                )
            )
            continue

        if skip_duplicates_by_hash and rec.file_hash:
            if rec.file_hash in seen_hashes:
                actions.append(
                    OrganizationAction(
                        paper_id=rec.paper_id,
                        source_path=str(src),
                        target_path="",
                        mode=mode,
                        status="skipped",
                        reason=f"Duplicate file hash {rec.file_hash[:10]}",
                    )
                )
                continue
            seen_hashes.add(rec.file_hash)

        rel_folder = resolve_relative_folder(rec, strategy=strategy)
        filename = build_target_filename(rec)
        raw_target = (root / rel_folder / filename).resolve()
        target = _resolve_collision(raw_target, reserved)
        reserved.add(target)

        if dry_run:
            actions.append(
                OrganizationAction(
                    paper_id=rec.paper_id,
                    source_path=str(src),
                    target_path=str(target),
                    mode=mode,
                    status="planned",
                    reason="dry_run",
                )
            )
            continue

        target.parent.mkdir(parents=True, exist_ok=True)
        if src.resolve() == target:
            rec.organized_path = str(target)
            actions.append(
                OrganizationAction(
                    paper_id=rec.paper_id,
                    source_path=str(src),
                    target_path=str(target),
                    mode=mode,
                    status="skipped",
                    reason="Source and target paths are identical",
                )
            )
            continue

        if mode == "copy":
            shutil.copy2(src, target)
        else:
            shutil.move(str(src), str(target))
            rec.source_path = str(target)

        rec.organized_path = str(target)
        actions.append(
            OrganizationAction(
                paper_id=rec.paper_id,
                source_path=str(src),
                target_path=str(target),
                mode=mode,
                status="completed",
            )
        )

    return actions
