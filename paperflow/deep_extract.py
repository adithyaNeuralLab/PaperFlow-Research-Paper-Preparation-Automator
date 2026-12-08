"""Deep extraction of academic elements (objectives, equations, algorithms, tables, figures) and OCR support."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any

from .metadata import _extract_references
from .models import PaperRecord
from .pdf_reader import read_pdf
from .plugins import OCRPlugin


@dataclass
class DeepExtractionResult:
    """Structured academic and visual elements extracted from a research paper."""

    problem_statements: list[str] = field(default_factory=list)
    objectives: list[str] = field(default_factory=list)
    contributions: list[str] = field(default_factory=list)
    hypotheses: list[str] = field(default_factory=list)
    algorithms: list[str] = field(default_factory=list)
    equations: list[str] = field(default_factory=list)
    experimental_results: list[str] = field(default_factory=list)
    future_work: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    figures: list[str] = field(default_factory=list)
    captions: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_deep_elements(text_or_record: str | PaperRecord) -> DeepExtractionResult:
    """Extract academic components, equations, algorithms, tables, figures, captions, and references."""
    if isinstance(text_or_record, PaperRecord):
        corpus = "\n".join(p for p in (text_or_record.abstract, text_or_record.full_text) if p)
        record = text_or_record
    else:
        corpus = text_or_record
        record = None

    if not corpus:
        return DeepExtractionResult()

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", corpus)) if len(s.strip()) > 12]

    problem_statements = [
        s for s in sentences
        if re.search(r"\b(problem statement|core challenge|bottleneck|address the problem|existing approaches fail|limitation)\b", s, re.I)
    ][:6]

    objectives = [
        s for s in sentences
        if re.search(r"\b(objective|we aim to|our goal is|this work investigates|we seek to)\b", s, re.I)
    ][:6]

    contributions = [
        s for s in sentences
        if re.search(r"\b(our contributions?|we contribute|main contributions?|key novelty|first to)\b", s, re.I)
    ][:6]

    hypotheses = [
        s for s in sentences
        if re.search(r"\b(we hypothesize|hypothesis|H\d+\s*:|conjecture that)\b", s, re.I)
    ][:6]

    experimental_results = [
        s for s in sentences
        if re.search(r"\b(\d+(?:\.\d+)?%|\bF1\b|\bBLEU\b|\bROUGE\b|\baccuracy\b|outperforms?|achieves?)\b", s, re.I)
    ][:8]

    future_work = [
        s for s in sentences
        if re.search(r"\b(future work|future direction|in future|we plan to|next step|remains unexplored)\b", s, re.I)
    ][:6]

    # Line-based structural extractions
    lines = [ln.strip() for ln in corpus.splitlines() if ln.strip()]
    tables = [ln for ln in lines if re.match(r"^Table\s+\d+[:.\-]", ln, re.I)]
    figures = [ln for ln in lines if re.match(r"^(?:Figure|Fig\.?)\s+\d+[:.\-]", ln, re.I)]
    captions = list(dict.fromkeys(tables + figures))
    algorithms = [
        ln for ln in lines
        if re.match(r"^(?:Algorithm\s+\d+[:.\-]|\\begin\{algorithm\})", ln, re.I)
    ]

    # Mathematical equations: LaTeX blocks, numbered equations, or symbolic expressions
    equations: list[str] = []
    for m in re.finditer(r"\$\$(.+?)\$\$|\\begin\{equation\*?\}(.+?)\\end\{equation\*?\}", corpus, re.DOTALL):
        eq = (m.group(1) or m.group(2) or "").strip()
        if eq:
            equations.append(eq)
    for ln in lines:
        if ln.startswith("$$") and ln.endswith("$$"):
            continue
        if re.search(r"[=≈≤≥∑∏∫].*\(\d+(?:\.\d+)?\)\s*$", ln) or (
            "=" in ln and any(sym in ln for sym in ("∑", "∏", "θ", "λ", "α", "β", "\\sum", "\\frac", "\\arg"))
        ):
            if ln not in equations:
                equations.append(ln)

    references = _extract_references(corpus)

    result = DeepExtractionResult(
        problem_statements=problem_statements,
        objectives=objectives,
        contributions=contributions,
        hypotheses=hypotheses,
        algorithms=algorithms,
        equations=equations[:20],
        experimental_results=experimental_results,
        future_work=future_work,
        tables=tables,
        figures=figures,
        captions=captions,
        references=references,
    )
    if record is not None:
        record.extracted_elements = result.to_dict()
        if references and not record.references:
            record.references = references
    return result


def is_scanned_pdf(pdf_path: str | Path, min_chars_per_page: int = 30) -> bool:
    """Heuristic check determining whether a PDF appears image-based / scanned."""
    raw = read_pdf(pdf_path)
    pages = max(1, raw.page_count)
    return len(raw.text.strip()) < pages * min_chars_per_page


def run_ocr_on_pdf(
    pdf_path: str | Path,
    ocr_plugin: OCRPlugin | None = None,
) -> dict[str, Any]:
    """Run OCR on a scanned PDF using a registered OCRPlugin or system tesseract+pdftoppm.

    Returns a structured status dict {'ok': bool, 'engine': str, 'text': str, 'message': str}.
    """
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF file not found: {path}")

    if ocr_plugin is not None:
        text = ocr_plugin.extract_text(path)
        return {"ok": True, "engine": getattr(ocr_plugin, "name", "custom"), "text": text, "message": "OCR succeeded via plugin"}

    # Try pytesseract + pdf2image or pdftoppm + tesseract
    pdftoppm = shutil.which("pdftoppm")
    tesseract = shutil.which("tesseract")
    if pdftoppm and tesseract:
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "page"
            subprocess.run([pdftoppm, "-png", str(path), str(prefix)], check=True, capture_output=True)
            images = sorted(Path(tmp).glob("page*.png"))
            texts: list[str] = []
            for img in images:
                proc = subprocess.run([tesseract, str(img), "stdout"], check=True, capture_output=True, text=True)
                if proc.stdout.strip():
                    texts.append(proc.stdout.strip())
            return {
                "ok": True,
                "engine": "pdftoppm+tesseract",
                "text": "\n\n".join(texts),
                "message": f"OCR processed {len(images)} page(s)",
            }

    return {
        "ok": False,
        "engine": "none",
        "text": "",
        "message": "No OCR engine available (install pdftoppm + tesseract or register an OCRPlugin).",
    }
