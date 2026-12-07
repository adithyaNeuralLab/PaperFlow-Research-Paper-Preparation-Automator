"""Structured literature-review synthesis table builder and exporters."""

from __future__ import annotations

from pathlib import Path
import csv
import html
import io
import json
import re

from .gaps import GAP_SENTENCE_CUES
from .models import PaperRecord, ReviewRow

METHOD_HINTS = (
    "transformer",
    "self-attention",
    "diffusion",
    "reinforcement learning",
    "contrastive learning",
    "graph neural network",
    "convolutional",
    "bayesian",
    "retrieval-augmented",
    "fine-tuning",
    "zero-shot",
    "few-shot",
    "meta-analysis",
    "randomized controlled trial",
    "survey",
    "ablation",
)

METRIC_PATTERN = re.compile(
    r"\b(accuracy|F1(?:-score)?|BLEU|ROUGE(?:-[L12])?|AUC|ROC-AUC|RMSE|MAE|MSE|perplexity|mAP|IoU|precision|recall|pass@k)\b",
    re.IGNORECASE,
)

DATASET_PATTERN = re.compile(
    r"\b(ImageNet|CIFAR-(?:10|100)|MNIST|GLUE|SuperGLUE|SQuAD|MMLU|GSM8K|HumanEval|WMT\d*|COCO|WikiText|CommonCrawl|MIMIC-III|PubMed)\b"
)


def enrich_review_fields(record: PaperRecord) -> PaperRecord:
    """Heuristically populate methodology, datasets, metrics, key_findings, and limitations if empty."""
    corpus = "\n".join(p for p in (record.abstract, record.full_text) if p)
    if not corpus:
        return record

    if not record.methodology:
        found_methods = [m for m in METHOD_HINTS if re.search(r"\b" + re.escape(m) + r"\b", corpus, re.IGNORECASE)]
        if found_methods:
            record.methodology = ", ".join(dict.fromkeys(found_methods[:4]))

    if not record.datasets:
        ds_matches = DATASET_PATTERN.findall(corpus)
        if ds_matches:
            record.datasets = list(dict.fromkeys(ds_matches))[:6]

    if not record.metrics:
        met_matches = METRIC_PATTERN.findall(corpus)
        if met_matches:
            record.metrics = list(dict.fromkeys(met_matches))[:6]

    sentences = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", corpus))
    if not record.key_findings:
        for sent in sentences:
            if re.search(r"\b(outperform|achieve|demonstrate|show that|improve|state-of-the-art|SOTA|results indicate)\b", sent, re.IGNORECASE):
                record.key_findings = sent.strip()[:220]
                break

    if not record.limitations:
        lims: list[str] = []
        for sent in sentences:
            s = sent.strip()
            if 20 <= len(s) <= 250 and GAP_SENTENCE_CUES.search(s):
                lims.append(s)
                if len(lims) >= 3:
                    break
        if lims:
            record.limitations = lims

    return record


def build_review_rows(
    records: list[PaperRecord],
    sort_by: str = "year",
    descending: bool = True,
    auto_enrich: bool = True,
) -> list[ReviewRow]:
    """Convert PaperRecords into structured ReviewRow entries."""
    rows: list[ReviewRow] = []
    for rec in records:
        if auto_enrich:
            enrich_review_fields(rec)

        if len(rec.authors) == 0:
            auth_disp = "Unknown"
        elif len(rec.authors) == 1:
            auth_disp = rec.authors[0].last_name or rec.authors[0].full_name
        elif len(rec.authors) == 2:
            auth_disp = f"{rec.authors[0].last_name or rec.authors[0].full_name} & {rec.authors[1].last_name or rec.authors[1].full_name}"
        else:
            auth_disp = f"{rec.authors[0].last_name or rec.authors[0].full_name} et al."

        rows.append(
            ReviewRow(
                paper_id=rec.paper_id,
                citation_key=rec.citation_key or rec.paper_id,
                authors=auth_disp,
                year=str(rec.year) if rec.year else "n.d.",
                venue=rec.venue or "-",
                title=rec.title or "Untitled",
                topic=rec.topic or (rec.keywords[0] if rec.keywords else "-"),
                methodology=rec.methodology or "-",
                datasets=", ".join(rec.datasets) if rec.datasets else "-",
                metrics=", ".join(rec.metrics) if rec.metrics else "-",
                key_findings=rec.key_findings or "-",
                limitations="; ".join(rec.limitations) if rec.limitations else "-",
                notes=rec.notes or "",
            )
        )

    sort_key_map = {
        "year": lambda r: (0 if r.year.isdigit() else 1, int(r.year) if r.year.isdigit() else 0, r.authors.lower()),
        "authors": lambda r: (r.authors.lower(), r.year),
        "title": lambda r: r.title.lower(),
        "venue": lambda r: r.venue.lower(),
        "topic": lambda r: (r.topic.lower(), r.year),
        "citation_key": lambda r: r.citation_key.lower(),
    }
    key_fn = sort_key_map.get(sort_by, sort_key_map["year"])
    return sorted(rows, key=key_fn, reverse=descending)


DEFAULT_COLUMNS = [
    ("citation_key", "Key"),
    ("authors", "Authors"),
    ("year", "Year"),
    ("venue", "Venue"),
    ("title", "Title"),
    ("methodology", "Methodology"),
    ("datasets", "Datasets"),
    ("metrics", "Metrics"),
    ("key_findings", "Key Findings"),
    ("limitations", "Limitations / Gaps"),
]


def render_review_table_markdown(
    rows: list[ReviewRow],
    columns: list[tuple[str, str]] | None = None,
) -> str:
    """Render literature-review rows as a GitHub-flavored Markdown table."""
    cols = columns or DEFAULT_COLUMNS
    header = "| " + " | ".join(label for _, label in cols) + " |"
    sep = "| " + " | ".join("---" for _ in cols) + " |"
    lines = [header, sep]
    for row in rows:
        data = row.to_dict()
        cells = [str(data.get(field, "")).replace("|", "\\|").replace("\n", " ") for field, _ in cols]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def render_review_table_csv(
    rows: list[ReviewRow],
    columns: list[tuple[str, str]] | None = None,
) -> str:
    """Render literature-review rows as CSV."""
    cols = columns or DEFAULT_COLUMNS
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([label for _, label in cols])
    for row in rows:
        data = row.to_dict()
        writer.writerow([str(data.get(field, "")) for field, _ in cols])
    return buf.getvalue()


def _escape_latex(text: str) -> str:
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
    }
    out = text
    for k, v in replacements.items():
        out = out.replace(k, v)
    return out


def render_review_table_latex(
    rows: list[ReviewRow],
    columns: list[tuple[str, str]] | None = None,
    caption: str = "Structured Literature Review Summary",
    label: str = "tab:literature_review",
) -> str:
    """Render literature-review rows as a LaTeX table environment."""
    cols = columns or DEFAULT_COLUMNS
    col_spec = " ".join(["l"] * len(cols))
    lines = [
        r"\begin{table*}[htbp]",
        r"\centering",
        f"\\caption{{{_escape_latex(caption)}}}",
        f"\\label{{{label}}}",
        f"\\begin{{tabular}}{{{col_spec}}}",
        r"\hline",
        " & ".join(f"\\textbf{{{_escape_latex(lbl)}}}" for _, lbl in cols) + r" \\",
        r"\hline",
    ]
    for row in rows:
        data = row.to_dict()
        cells = [_escape_latex(str(data.get(field, ""))) for field, _ in cols]
        lines.append(" & ".join(cells) + r" \\")
    lines.extend([
        r"\hline",
        r"\end{tabular}",
        r"\end{table*}",
    ])
    return "\n".join(lines) + "\n"


def render_review_table_html(
    rows: list[ReviewRow],
    columns: list[tuple[str, str]] | None = None,
) -> str:
    """Render literature-review rows as a clean HTML table."""
    cols = columns or DEFAULT_COLUMNS
    parts = ["<table>", "  <thead>", "    <tr>"]
    for _, label in cols:
        parts.append(f"      <th>{html.escape(label)}</th>")
    parts.extend(["    </tr>", "  </thead>", "  <tbody>"])
    for row in rows:
        data = row.to_dict()
        parts.append("    <tr>")
        for field, _ in cols:
            parts.append(f"      <td>{html.escape(str(data.get(field, '')))}</td>")
        parts.append("    </tr>")
    parts.extend(["  </tbody>", "</table>"])
    return "\n".join(parts) + "\n"


def export_review_table(
    records: list[PaperRecord],
    output_path: str | Path,
    fmt: str = "markdown",
    sort_by: str = "year",
    descending: bool = True,
) -> Path:
    """Generate and write a structured literature-review table in the specified format."""
    rows = build_review_rows(records, sort_by=sort_by, descending=descending)
    fmt_low = fmt.lower()
    if fmt_low in ("md", "markdown"):
        content = render_review_table_markdown(rows)
    elif fmt_low == "csv":
        content = render_review_table_csv(rows)
    elif fmt_low in ("tex", "latex"):
        content = render_review_table_latex(rows)
    elif fmt_low == "html":
        content = render_review_table_html(rows)
    elif fmt_low == "json":
        content = json.dumps([r.to_dict() for r in rows], indent=2, ensure_ascii=False) + "\n"
    else:
        raise ValueError(f"Unsupported review table format: {fmt}")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")
    return out
