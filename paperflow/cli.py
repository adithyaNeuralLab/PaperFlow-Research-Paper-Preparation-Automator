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
from .slr import SLRCriteria
from .storage import BackupManager, WorkspaceManager
from .web_ui import PaperFlowWebServer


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
    parser.add_argument(
        "--passphrase",
        default=None,
        help="Optional passphrase for encrypted local project storage",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    # init
    sub.add_parser("init", help="Initialize a new PaperFlow project file")

    # ingest
    p_ingest = sub.add_parser("ingest", help="Ingest PDFs or bibliography files (.bib, .ris, .json)")
    p_ingest.add_argument("source", help="Path to PDF file/directory or bibliography file")
    p_ingest.add_argument("--no-recursive", action="store_true", help="Do not recurse into subdirectories")
    p_ingest.add_argument("--topic", default="", help="Default topic label for ingested PDFs")
    p_ingest.add_argument("--parallel", action="store_true", help="Use parallel batch extraction with incremental index")
    p_ingest.add_argument("--workers", type=int, default=4, help="Worker count for --parallel")

    # discover
    p_disc = sub.add_parser("discover", help="Search academic APIs (Semantic Scholar, Crossref, OpenAlex, arXiv, PubMed)")
    p_disc.add_argument("query", help="Search query")
    p_disc.add_argument("--sources", nargs="*", default=None, help="APIs to query")
    p_disc.add_argument("--limit", type=int, default=5, help="Max results per source")
    p_disc.add_argument("--no-import", action="store_true", help="Print results without importing")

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
        choices=[
            "bibtex", "bib", "ris", "csl", "csl-json", "json",
            "apa", "ieee", "mla", "chicago", "vancouver", "harvard",
            "acm", "nature", "springer", "elsevier",
        ],
        help="Citation output format",
    )

    # check
    p_check = sub.add_parser("check", help="Check bibliography consistency")
    p_check.add_argument("--manuscript", action="append", default=[], help="LaTeX/Markdown file to cross-check citations")
    p_check.add_argument("--output", default="", help="Optional path to write report")
    p_check.add_argument("--json", action="store_true", help="Output report as JSON")

    # summarize & ask & similar
    sub.add_parser("summarize", help="Generate structured multi-aspect summaries for all papers")

    p_ask = sub.add_parser("ask", help="Ask a research question across your PDF library using RAG")
    p_ask.add_argument("question", help="Question to ask")
    p_ask.add_argument("--top-k", type=int, default=4)

    p_sim = sub.add_parser("similar", help="Find semantically similar papers in the library")
    p_sim.add_argument("paper_id", help="Paper ID or citation key")
    p_sim.add_argument("--top-k", type=int, default=5)

    # network & analytics
    sub.add_parser("network", help="Analyze internal citation network and influential papers")
    sub.add_parser("analytics", help="Compute author, institution, venue, and trend analytics")
    sub.add_parser("benchmarks", help="Analyze datasets, benchmarks, metrics, and comparative opportunities")
    sub.add_parser("repro", help="Track reproducibility scores and code/dataset availability")
    sub.add_parser("versions", help="Group paper versions and flag retractions/corrections")

    # gaps
    p_gaps = sub.add_parser("gaps", help="Extract, recommend, add, update, or export research gaps")
    gaps_sub = p_gaps.add_subparsers(dest="gaps_action", required=True)
    gaps_sub.add_parser("discover", help="Auto-discover research gaps from ingested papers")
    p_grec = gaps_sub.add_parser("recommend", help="Recommend unexplored methodology/dataset/domain gaps")
    p_grec.add_argument("--merge", action="store_true", help="Add recommendations to tracked gaps")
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

    # slr & quality
    p_slr = sub.add_parser("slr", help="Run PRISMA systematic literature review screening")
    p_slr.add_argument("--min-year", type=int, default=None)
    p_slr.add_argument("--require-keyword", action="append", default=[])
    p_slr.add_argument("--exclude-keyword", action="append", default=[])
    p_slr.add_argument("--mermaid-out", default="", help="Optional path for Mermaid PRISMA diagram")

    sub.add_parser("quality", help="Run configurable quality assessment checklist on papers")

    # manuscript & draft-review & validate
    p_ms = sub.add_parser("manuscript", help="Analyze manuscript quality, readability, and missing citations")
    p_ms.add_argument("path", help="Path to LaTeX (.tex) or Markdown (.md) manuscript")
    p_ms.add_argument("--overleaf-zip", default="", help="Optional output path for Overleaf-compatible .zip")

    p_draft = sub.add_parser("draft-review", help="Generate structured literature-review prose draft")
    p_draft.add_argument("output", help="Output Markdown path")
    p_draft.add_argument("--group-by", default="topic", choices=["topic", "year", "methodology"])

    p_val = sub.add_parser("validate", help="Validate DOIs and normalize authors/venues (with Crossref enrichment)")
    p_val.add_argument("--offline", action="store_true", help="Normalize locally without Crossref API requests")

    # annotate
    p_ann = sub.add_parser("annotate", help="Add or search PDF annotations")
    ann_sub = p_ann.add_subparsers(dest="ann_action", required=True)
    p_aadd = ann_sub.add_parser("add", help="Add annotation")
    p_aadd.add_argument("paper_id", help="Paper ID or citation key")
    p_aadd.add_argument("--kind", default="sticky_note", choices=["highlight", "bookmark", "comment", "sticky_note"])
    p_aadd.add_argument("--page", type=int, default=1)
    p_aadd.add_argument("--quote", default="")
    p_aadd.add_argument("--note", default="")
    p_asearch = ann_sub.add_parser("search", help="Search annotations")
    p_asearch.add_argument("query", help="Search text")

    # review-table & html-report & dashboard & serve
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

    p_html = sub.add_parser("html-report", help="Generate interactive HTML report with charts & citation graph")
    p_html.add_argument("output", help="Output HTML path")

    sub.add_parser("dashboard", help="Print personalized research dashboard JSON summary")

    p_serve = sub.add_parser("serve", help="Start lightweight local web dashboard")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)

    # backup & workspace
    sub.add_parser("backup", help="Create a timestamped backup of the project file")

    p_ws = sub.add_parser("workspace", help="Manage multi-project workspaces")
    ws_sub = p_ws.add_subparsers(dest="ws_action", required=True)
    ws_sub.add_parser("list", help="List registered workspaces")
    p_wsadd = ws_sub.add_parser("register", help="Register current project as a named workspace")
    p_wsadd.add_argument("name")

    # pipeline & status
    p_pipe = sub.add_parser("pipeline", help="Run full end-to-end PaperFlow automation pipeline")
    p_pipe.add_argument("pdf_dir", help="Input directory containing research PDFs")
    p_pipe.add_argument("output_dir", help="Output directory for organized PDFs and generated artifacts")
    p_pipe.add_argument("--strategy", default="year_topic", help="PDF organization strategy")
    p_pipe.add_argument("--mode", default="copy", choices=["copy", "move"])
    p_pipe.add_argument("--deduplicate", action="store_true", help="Merge detected duplicates")
    p_pipe.add_argument("--manuscript", action="append", default=[], help="Manuscript file(s) to cross-check")

    sub.add_parser("status", help="Show summary of the PaperFlow project")
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for PaperFlow."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    lib = PaperLibrary(args.project, passphrase=args.passphrase)

    if args.command == "init":
        lib.save()
        print(f"Initialized PaperFlow project at {lib.project_file}")
        return 0

    if args.command == "ingest":
        src = Path(args.source)
        if src.is_file() and src.suffix.lower() in (".bib", ".ris", ".json"):
            added = lib.ingest_bibliography(src)
            lib.save()
            print(f"Ingested {len(added)} record(s). Total in library: {len(lib.papers)}")
        elif args.parallel:
            res = lib.batch_ingest_pdfs(src, recursive=not args.no_recursive, topic=args.topic, max_workers=args.workers)
            lib.save()
            print(json.dumps(res, indent=2))
        else:
            added = lib.ingest_pdfs(src, recursive=not args.no_recursive, topic=args.topic)
            lib.save()
            print(f"Ingested {len(added)} record(s). Total in library: {len(lib.papers)}")
        return 0

    if args.command == "discover":
        found = lib.discover_papers(
            args.query,
            sources=args.sources,
            limit_per_source=args.limit,
            auto_import=not args.no_import,
        )
        if not args.no_import:
            lib.save()
        print(json.dumps([p.to_dict(include_full_text=False) for p in found], indent=2))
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

    if args.command == "summarize":
        summaries = lib.summarize_all()
        lib.save()
        print(json.dumps([s.to_dict() for s in summaries], indent=2))
        return 0

    if args.command == "ask":
        ans = lib.ask(args.question, top_k=args.top_k)
        print(json.dumps(ans.to_dict(), indent=2))
        return 0

    if args.command == "similar":
        sims = lib.find_similar(args.paper_id, top_k=args.top_k)
        print(json.dumps(sims, indent=2))
        return 0

    if args.command == "network":
        print(json.dumps(lib.citation_graph().to_dict(), indent=2))
        return 0

    if args.command == "analytics":
        print(json.dumps(lib.research_analytics(), indent=2))
        return 0

    if args.command == "benchmarks":
        print(json.dumps(lib.benchmark_analytics(), indent=2))
        return 0

    if args.command == "repro":
        profiles = lib.track_reproducibility()
        lib.save()
        print(json.dumps([p.to_dict() for p in profiles], indent=2))
        return 0

    if args.command == "versions":
        grouped = lib.track_versions()
        lib.save()
        print(json.dumps({k: [v.to_dict() for v in vs] for k, vs in grouped.items()}, indent=2))
        return 0

    if args.command == "gaps":
        if args.gaps_action == "discover":
            found = lib.discover_gaps(merge=True)
            lib.save()
            print(f"Discovered {len(found)} candidate gap(s). Total tracked: {len(lib.gaps)}")
        elif args.gaps_action == "recommend":
            recs = lib.recommend_gaps(merge_to_tracker=args.merge)
            if args.merge:
                lib.save()
            print(json.dumps([r.to_dict() for r in recs], indent=2))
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

    if args.command == "slr":
        crit = SLRCriteria(
            min_year=args.min_year,
            required_keywords=args.require_keyword,
            excluded_keywords=args.exclude_keyword,
        )
        wf = lib.run_slr_prisma(crit)
        if args.mermaid_out:
            Path(args.mermaid_out).write_text(wf.render_mermaid_diagram(), encoding="utf-8")
        print(json.dumps(wf.summary(), indent=2))
        return 0

    if args.command == "quality":
        print(json.dumps([q.to_dict() for q in lib.assess_quality()], indent=2))
        return 0

    if args.command == "manuscript":
        res = lib.analyze_manuscript(args.path)
        if args.overleaf_zip:
            lib.export_overleaf(args.path, args.overleaf_zip, as_zip=True)
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "draft-review":
        draft = lib.generate_review_draft(group_by=args.group_by)
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(draft, encoding="utf-8")
        print(f"Wrote literature review draft to {out}")
        return 0

    if args.command == "validate":
        if args.offline:
            lib.privacy.offline_only = True
        results = lib.validate_bibliography()
        lib.save()
        print(json.dumps([r.to_dict() for r in results], indent=2))
        return 0

    if args.command == "annotate":
        if args.ann_action == "add":
            rec = lib.get_paper(args.paper_id)
            pid = rec.paper_id if rec else args.paper_id
            ann = lib.annotations.add(pid, args.kind, page=args.page, quote=args.quote, note=args.note)
            lib.save()
            print(json.dumps(ann.to_dict(), indent=2))
        elif args.ann_action == "search":
            hits = lib.annotations.search(args.query)
            print(json.dumps([h.to_dict() for h in hits], indent=2))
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

    if args.command == "html-report":
        out = lib.export_html_report(args.output)
        print(f"Exported interactive HTML report to {out}")
        return 0

    if args.command == "dashboard":
        print(json.dumps(lib.dashboard_summary(), indent=2))
        return 0

    if args.command == "serve":
        srv = PaperFlowWebServer(lib, host=args.host, port=args.port)
        print(f"Serving PaperFlow dashboard at http://{args.host}:{srv.actual_port}/")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            srv.shutdown()
        return 0

    if args.command == "backup":
        lib.save()
        bp = BackupManager(lib.project_file.parent / ".paperflow_backups").create_backup(lib.project_file)
        print(f"Created backup at {bp}")
        return 0

    if args.command == "workspace":
        wm = WorkspaceManager()
        if args.ws_action == "list":
            print(json.dumps({"active": wm.active_workspace, "workspaces": wm.workspaces}, indent=2))
        elif args.ws_action == "register":
            wm.register_workspace(args.name, lib.project_file)
            print(f"Registered workspace '{args.name}' -> {lib.project_file}")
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
            "annotations": len(lib.annotations.annotations),
            "milestones": len(lib.project_tracker.milestones),
            "alerts": len(lib.alert_manager.subscriptions),
            "coverage": coverage,
        }
        print(json.dumps(summary, indent=2))
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
