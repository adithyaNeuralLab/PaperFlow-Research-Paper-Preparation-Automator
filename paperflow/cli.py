"""Command-line interface for PaperFlow."""

from __future__ import annotations

from pathlib import Path
import argparse
import hashlib
import json
import sys

from .consistency import format_consistency_report
from .library import PaperLibrary
from .models import ResearchGap


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="paperflow",
        description="PaperFlow: Research Paper Preparation Automator",
    )
    parser.add_argument(
        "--project",
        default="paperflow.json",
        help="Path to the PaperFlow project JSON file (default: paperflow.json)",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    # init
    sub.add_parser("init", help="Initialize a new PaperFlow project file")

    # ingest
    p_ingest = sub.add_parser("ingest", help="Ingest PDFs or bibliography files (.bib, .ris, .json)")
    p_ingest.add_argument("source", help="Path to PDF file/directory or bibliography file")
    p_ingest.add_argument("--no-recursive", action="store_true", help="Do not recurse into subdirectories")
    p_ingest.add_argument("--topic", default="", help="Default topic label for ingested PDFs")

    # organize
    p_org = sub.add_parser("organize", help="Organize ingested PDFs into structured folders")
    p_org.add_argument("output_dir", help="Destination directory for organized PDFs")
    p_org.add_argument(
        "--strategy",
        default="year_topic",
        choices=["year", "topic", "author", "venue", "year_topic", "topic_year", "flat"],
        help="Folder organization strategy (default: year_topic)",
    )
    p_org.add_argument("--mode", default="copy", choices=["copy", "move"], help="Copy or move PDFs")
    p_org.add_argument("--dry-run", action="store_true", help="Preview actions without moving/copying files")

    # dedup
    p_dedup = sub.add_parser("dedup", help="Detect (and optionally merge) duplicate references")
    p_dedup.add_argument("--threshold", type=float, default=0.86, help="Fuzzy title similarity threshold")
    p_dedup.add_argument("--merge", action="store_true", help="Remove duplicate entries and merge metadata")
    p_dedup.add_argument("--json", action="store_true", help="Print output as JSON")

    # cite
    p_cite = sub.add_parser("cite", help="Generate citation files")
    p_cite.add_argument("output", help="Output file path")
    p_cite.add_argument(
        "--format",
        default="bibtex",
        choices=["bibtex", "bib", "ris", "csl", "csl-json", "json", "apa", "ieee", "mla", "chicago"],
        help="Citation output format",
    )

    # check
    p_check = sub.add_parser("check", help="Check bibliography consistency")
    p_check.add_argument("--manuscript", action="append", default=[], help="LaTeX/Markdown file to cross-check citations")
    p_check.add_argument("--output", default="", help="Optional path to write report")
    p_check.add_argument("--json", action="store_true", help="Output report as JSON")

    # gaps
    p_gaps = sub.add_parser("gaps", help="Extract, add, update, or export research gaps")
    gaps_sub = p_gaps.add_subparsers(dest="gaps_action", required=True)

    gaps_sub.add_parser("discover", help="Auto-discover research gaps from ingested papers")

    p_gadd = gaps_sub.add_parser("add", help="Manually add a research gap")
    p_gadd.add_argument("--title", required=True, help="Short gap title")
    p_gadd.add_argument("--description", default="", help="Detailed gap description")
    p_gadd.add_argument(
        "--category",
        default="methodology",
        choices=["methodology", "dataset", "evaluation", "scalability", "theory", "domain"],
    )
    p_gadd.add_argument("--priority", default="medium", choices=["high", "medium", "low"])
    p_gadd.add_argument("--papers", nargs="*", default=[], help="Related paper IDs or citation keys")
    p_gadd.add_argument("--direction", default="", help="Proposed research direction")

    p_gstatus = gaps_sub.add_parser("status", help="Update a gap status")
    p_gstatus.add_argument("gap_id", help="Gap ID")
    p_gstatus.add_argument("new_status", choices=["open", "in_progress", "addressed"])

    p_gexport = gaps_sub.add_parser("export", help="Export research gaps report")
    p_gexport.add_argument("output", help="Output path")
    p_gexport.add_argument("--format", default="markdown", choices=["markdown", "json"])

    # review-table
    p_rev = sub.add_parser("review-table", help="Generate a structured literature-review table")
    p_rev.add_argument("output", help="Output path")
    p_rev.add_argument(
        "--format",
        default="markdown",
        choices=["markdown", "md", "csv", "latex", "tex", "html", "json"],
    )
    p_rev.add_argument(
        "--sort-by",
        default="year",
        choices=["year", "authors", "title", "venue", "topic", "citation_key"],
    )
    p_rev.add_argument("--asc", action="store_true", help="Sort ascending instead of descending")

    # pipeline
    p_pipe = sub.add_parser("pipeline", help="Run full end-to-end PaperFlow automation pipeline")
    p_pipe.add_argument("pdf_dir", help="Input directory containing research PDFs")
    p_pipe.add_argument("output_dir", help="Output directory for organized PDFs and generated artifacts")
    p_pipe.add_argument("--strategy", default="year_topic", help="PDF organization strategy")
    p_pipe.add_argument("--mode", default="copy", choices=["copy", "move"])
    p_pipe.add_argument("--deduplicate", action="store_true", help="Merge detected duplicates")
    p_pipe.add_argument("--manuscript", action="append", default=[], help="Manuscript file(s) to cross-check")

    # status
    sub.add_parser("status", help="Show summary of the PaperFlow project")

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for PaperFlow."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    lib = PaperLibrary(args.project)

    if args.command == "init":
        lib.save()
        print(f"Initialized PaperFlow project at {lib.project_file}")
        return 0

    if args.command == "ingest":
        src = Path(args.source)
        if src.is_file() and src.suffix.lower() in (".bib", ".ris", ".json"):
            added = lib.ingest_bibliography(src)
        else:
            added = lib.ingest_pdfs(src, recursive=not args.no_recursive, topic=args.topic)
        lib.save()
        print(f"Ingested {len(added)} record(s). Total in library: {len(lib.papers)}")
        return 0

    if args.command == "organize":
        actions = lib.organize(
            output_dir=args.output_dir,
            strategy=args.strategy,
            mode=args.mode,
            dry_run=args.dry_run,
        )
        if not args.dry_run:
            lib.save()
        for act in actions:
            print(f"[{act.status}] {act.source_path} -> {act.target_path or act.reason}")
        return 0

    if args.command == "dedup":
        groups = lib.deduplicate(args.threshold) if args.merge else lib.find_duplicates(args.threshold)
        if args.merge:
            lib.save()
        if args.json:
            print(json.dumps([g.to_dict() for g in groups], indent=2))
        elif not groups:
            print("No duplicate references detected.")
        else:
            for g in groups:
                print(f"Group {g.group_id} ({g.match_reason}, conf={g.confidence}): canonical={g.canonical_id}, members={g.member_ids}")
        return 0

    if args.command == "cite":
        out = lib.export_citations(args.output, fmt=args.format)
        lib.save()
        print(f"Wrote citations ({args.format}) to {out}")
        return 0

    if args.command == "check":
        report = lib.check_consistency(manuscript_paths=args.manuscript or None)
        content = json.dumps(report.to_dict(), indent=2) if args.json else format_consistency_report(report)
        if args.output:
            Path(args.output).write_text(content, encoding="utf-8")
            print(f"Wrote consistency report to {args.output}")
        else:
            print(content)
        return 1 if report.error_count > 0 else 0

    if args.command == "gaps":
        if args.gaps_action == "discover":
            found = lib.discover_gaps(merge=True)
            lib.save()
            print(f"Discovered {len(found)} candidate gap(s). Total tracked: {len(lib.gaps)}")
        elif args.gaps_action == "add":
            gid = "gap_" + hashlib.sha1(args.title.encode("utf-8")).hexdigest()[:8]
            gap = ResearchGap(
                gap_id=gid,
                title=args.title,
                description=args.description or args.title,
                category=args.category,
                priority=args.priority,
                related_paper_ids=args.papers,
                proposed_direction=args.direction,
            )
            lib.add_gap(gap)
            lib.save()
            print(f"Added gap {gid}: {gap.title}")
        elif args.gaps_action == "status":
            updated = lib.set_gap_status(args.gap_id, args.new_status)
            lib.save()
            print(f"Updated {updated.gap_id} -> {updated.status}")
        elif args.gaps_action == "export":
            out = lib.export_gaps_report(args.output, fmt=args.format)
            print(f"Exported research gaps report to {out}")
        return 0

    if args.command == "review-table":
        out = lib.export_review_table(
            args.output,
            fmt=args.format,
            sort_by=args.sort_by,
            descending=not args.asc,
        )
        lib.save()
        print(f"Exported literature review table ({args.format}) to {out}")
        return 0

    if args.command == "pipeline":
        summary = lib.run_pipeline(
            pdf_dir=args.pdf_dir,
            output_dir=args.output_dir,
            strategy=args.strategy,
            organize_mode=args.mode,
            deduplicate_library=args.deduplicate,
            manuscript_paths=args.manuscript or None,
        )
        print(json.dumps(summary, indent=2))
        return 0

    if args.command == "status":
        coverage = lib.analyze_coverage()
        summary = {
            "project_file": str(lib.project_file),
            "papers": len(lib.papers),
            "gaps": len(lib.gaps),
            "coverage": coverage,
        }
        print(json.dumps(summary, indent=2))
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
