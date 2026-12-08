"""Interactive HTML reports, personalized dashboard data, citation graphs, and gap heatmaps."""

from __future__ import annotations

from pathlib import Path
import html
import json
import math
from typing import Any

from .analytics import CitationGraph, compute_research_analytics
from .annotations import ResearchProjectTracker
from .gap_recommender import build_coverage_matrix, recommend_research_gaps
from .models import PaperRecord, ResearchGap
from .review_table import build_review_rows, render_review_table_html


def compute_dashboard_summary(
    records: list[PaperRecord],
    gaps: list[ResearchGap] | None = None,
    tracker: ResearchProjectTracker | None = None,
) -> dict[str, Any]:
    """Assemble personalized research dashboard metrics across trends, reading, citations, gaps, and review completion."""
    gaps_list = gaps or []
    analytics = compute_research_analytics(records)
    proj_tracker = tracker or ResearchProjectTracker()
    reading = proj_tracker.reading_summary(records)
    graph = CitationGraph.from_papers(records)
    total_cites = sum(r.citation_count for r in records)
    reviewed_count = sum(1 for r in records if r.methodology and (r.key_findings or r.abstract))
    gap_open = sum(1 for g in gaps_list if g.status == "open")
    gap_addressed = sum(1 for g in gaps_list if g.status == "addressed")

    return {
        "total_papers": len(records),
        "total_external_citations": total_cites,
        "internal_citation_edges": len(graph.edges),
        "publication_trends": analytics["publication_trends"],
        "reading_progress": reading,
        "gaps_summary": {
            "total": len(gaps_list),
            "open": gap_open,
            "in_progress": sum(1 for g in gaps_list if g.status == "in_progress"),
            "addressed": gap_addressed,
        },
        "literature_review_completion_pct": round((reviewed_count / len(records)) * 100.0, 1) if records else 0.0,
        "top_authors": analytics["top_authors"][:5],
        "top_venues": analytics["top_venues"][:5],
        "influential_papers": graph.influential_papers(top_k=5),
    }


def _svg_bar_chart(title: str, data: dict[str, int], color: str = "#2563eb") -> str:
    if not data:
        return f"<p><em>No data available for {html.escape(title)}.</em></p>"
    items = list(data.items())
    w = max(360, len(items) * 64 + 60)
    h = 210
    max_v = max(data.values()) or 1
    bars = [f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" style="max-width:100%">']
    for idx, (lbl, val) in enumerate(items):
        bh = int((val / max_v) * 120)
        x = 40 + idx * 60
        y = 155 - bh
        bars.append(f'<rect x="{x}" y="{y}" width="36" height="{bh}" rx="4" fill="{color}"/>')
        bars.append(f'<text x="{x + 18}" y="{y - 6}" text-anchor="middle" font-size="11" fill="#0f172a">{val}</text>')
        short_lbl = html.escape(str(lbl)[:10])
        bars.append(f'<text x="{x + 18}" y="175" text-anchor="middle" font-size="11" fill="#475569">{short_lbl}</text>')
    bars.append("</svg>")
    return "\n".join(bars)


def _svg_citation_network(graph: CitationGraph) -> str:
    nodes = list(graph.nodes.values())
    if not nodes:
        return "<p><em>No papers to visualize in citation graph.</em></p>"
    w, h = 640, 320
    cx, cy, r = w / 2, h / 2, min(w, h) * 0.35
    coords: dict[str, tuple[float, float]] = {}
    for idx, node in enumerate(nodes):
        angle = (2 * math.pi * idx) / max(1, len(nodes))
        coords[node["paper_id"]] = (cx + r * math.cos(angle), cy + r * math.sin(angle))

    parts = [f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" style="max-width:100%;border:1px solid #e2e8f0;border-radius:8px;background:#f8fafc">']
    for src, dst in graph.edges:
        if src in coords and dst in coords:
            x1, y1 = coords[src]
            x2, y2 = coords[dst]
            parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#94a3b8" stroke-width="1.8"/>')
    for node in nodes:
        x, y = coords[node["paper_id"]]
        lbl = html.escape(node.get("citation_key") or node["paper_id"])
        title = html.escape(node.get("title") or "")
        parts.append(f'<g><title>{title}</title><circle cx="{x:.1f}" cy="{y:.1f}" r="18" fill="#0ea5e9" stroke="#0369a1" stroke-width="2"/>')
        parts.append(f'<text x="{x:.1f}" y="{y + 30:.1f}" text-anchor="middle" font-size="11" fill="#0f172a">{lbl}</text></g>')
    parts.append("</svg>")
    return "\n".join(parts)


def _html_gap_heatmap(records: list[PaperRecord]) -> str:
    cov = build_coverage_matrix(records)
    methods = cov["methods"]
    datasets = cov["datasets"]
    matrix = cov["matrix"]
    if not methods or not datasets:
        return "<p><em>Insufficient methodology/dataset metadata for gap heatmap.</em></p>"

    rows_html = ["<table class='heatmap'><thead><tr><th>Methodology \\ Dataset</th>"]
    for ds in datasets:
        rows_html.append(f"<th>{html.escape(ds)}</th>")
    rows_html.append("</tr></thead><tbody>")
    for m in methods:
        rows_html.append(f"<tr><th>{html.escape(m)}</th>")
        for ds in datasets:
            cnt = matrix.get(m, {}).get(ds, 0)
            bg = "#fee2e2" if cnt == 0 else ("#bae6fd" if cnt == 1 else "#38bdf8")
            rows_html.append(f"<td style='background:{bg};text-align:center'>{cnt}</td>")
        rows_html.append("</tr>")
    rows_html.append("</tbody></table>")
    return "\n".join(rows_html)


def render_interactive_html_report(
    records: list[PaperRecord],
    gaps: list[ResearchGap] | None = None,
    tracker: ResearchProjectTracker | None = None,
    title: str = "PaperFlow Interactive Research Report",
) -> str:
    """Generate a self-contained interactive HTML report with charts, citation graph, heatmap, and review table."""
    gaps_list = gaps or []
    dash = compute_dashboard_summary(records, gaps=gaps_list, tracker=tracker)
    graph = CitationGraph.from_papers(records)
    recs = recommend_research_gaps(records, max_recommendations=8)

    year_chart = _svg_bar_chart(
        "Publication Trends",
        {str(k): v for k, v in dash["publication_trends"].items()},
        color="#2563eb",
    )
    method_counts: dict[str, int] = {}
    for r in records:
        m = r.methodology.split(",")[0].strip() if r.methodology else "Unspecified"
        method_counts[m] = method_counts.get(m, 0) + 1
    method_chart = _svg_bar_chart("Methodology Comparison", method_counts, color="#10b981")

    review_rows = build_review_rows(records)
    review_table_html = render_review_table_html(review_rows)

    rec_items = "".join(
        f"<li><strong>{html.escape(r.title)}</strong> (novelty {r.novelty_score}): {html.escape(r.rationale)}</li>"
        for r in recs
    ) or "<li>No cross-paper gaps inferred yet.</li>"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{html.escape(title)}</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 0; background: #f8fafc; color: #0f172a; }}
    header {{ background: #0f172a; color: #fff; padding: 20px 32px; }}
    main {{ max-width: 1200px; margin: 24px auto; padding: 0 20px; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; margin-bottom: 24px; }}
    .card {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 16px; box-shadow: 0 1px 2px rgba(0,0,0,.04); }}
    .kpi {{ font-size: 28px; font-weight: 700; color: #1d4ed8; }}
    section {{ background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 20px; margin-bottom: 24px; overflow-x: auto; }}
    table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
    th, td {{ border: 1px solid #e2e8f0; padding: 8px 10px; text-align: left; }}
    th {{ background: #f1f5f9; }}
    input[type=search] {{ padding: 8px 12px; width: 320px; max-width: 100%; border: 1px solid #cbd5e1; border-radius: 6px; margin-bottom: 12px; }}
  </style>
</head>
<body>
  <header>
    <h1>{html.escape(title)}</h1>
    <p>Generated by PaperFlow Research Paper Preparation Automator</p>
  </header>
  <main>
    <div class="grid">
      <div class="card"><div>Total Papers</div><div class="kpi">{dash['total_papers']}</div></div>
      <div class="card"><div>External Citations</div><div class="kpi">{dash['total_external_citations']}</div></div>
      <div class="card"><div>Reading Completion</div><div class="kpi">{dash['reading_progress']['completion_pct']}%</div></div>
      <div class="card"><div>Review Coverage</div><div class="kpi">{dash['literature_review_completion_pct']}%</div></div>
      <div class="card"><div>Tracked Gaps</div><div class="kpi">{dash['gaps_summary']['total']}</div></div>
    </div>

    <section>
      <h2>Publication Trends &amp; Methodology Comparison</h2>
      <div style="display:flex;flex-wrap:wrap;gap:24px;">
        <div><h3>Publications by Year</h3>{year_chart}</div>
        <div><h3>Methodology Distribution</h3>{method_chart}</div>
      </div>
    </section>

    <section>
      <h2>Interactive Citation Network</h2>
      {_svg_citation_network(graph)}
    </section>

    <section>
      <h2>Research-Gap Heatmap (Methodology &times; Dataset)</h2>
      {_html_gap_heatmap(records)}
      <h3>Recommended Unexplored Combinations</h3>
      <ul>{rec_items}</ul>
    </section>

    <section>
      <h2>Literature Review Synthesis Table</h2>
      <input type="search" id="reviewFilter" placeholder="Filter papers by title, author, dataset..." oninput="filterTable()" />
      <div id="reviewTableContainer">{review_table_html}</div>
    </section>
  </main>
  <script>
    const DASHBOARD_DATA = {json.dumps(dash)};
    function filterTable() {{
      const q = document.getElementById('reviewFilter').value.toLowerCase();
      const rows = document.querySelectorAll('#reviewTableContainer tbody tr');
      rows.forEach(tr => {{
        tr.style.display = tr.textContent.toLowerCase().includes(q) ? '' : 'none';
      }});
    }}
  </script>
</body>
</html>
"""


def export_interactive_report(
    records: list[PaperRecord],
    output_path: str | Path,
    gaps: list[ResearchGap] | None = None,
    tracker: ResearchProjectTracker | None = None,
    title: str = "PaperFlow Interactive Research Report",
) -> Path:
    """Write the interactive HTML report to output_path."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        render_interactive_html_report(records, gaps=gaps, tracker=tracker, title=title),
        encoding="utf-8",
    )
    return out
