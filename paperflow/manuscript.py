"""LaTeX/Overleaf integration, manuscript quality analysis, missing-citation recommender, and literature-review draft generator."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
import re
from typing import Any
import zipfile

from .ai_nlp import semantic_tokens
from .citations import to_bibtex
from .consistency import extract_citation_keys_from_manuscript
from .models import PaperRecord, normalize_text
from .plugins import AIModelPlugin, PlagiarismCheckerPlugin

JOURNAL_TEMPLATES: dict[str, dict[str, Any]] = {
    "ieee": {
        "documentclasses": ("IEEEtran",),
        "required_sections": ("abstract", "introduction", "conclusion"),
        "bibliography_styles": ("IEEEtran", "ieeetr"),
    },
    "acm": {
        "documentclasses": ("acmart",),
        "required_sections": ("abstract", "introduction", "conclusion"),
        "bibliography_styles": ("ACM-Reference-Format",),
    },
    "springer": {
        "documentclasses": ("llncs", "svjour3", "sn-jnl"),
        "required_sections": ("abstract", "introduction", "conclusion"),
        "bibliography_styles": ("splncs04", "sn-basic"),
    },
    "elsevier": {
        "documentclasses": ("elsarticle",),
        "required_sections": ("abstract", "introduction", "conclusion"),
        "bibliography_styles": ("elsarticle-num", "elsarticle-harv"),
    },
    "article": {
        "documentclasses": ("article", "revtex4-2"),
        "required_sections": ("abstract", "introduction"),
        "bibliography_styles": ("plain", "abbrv", "apalike", "unsrt"),
    },
}

TERMINOLOGY_GROUPS: tuple[tuple[str, ...], ...] = (
    ("fine-tuning", "finetuning", "fine tuning"),
    ("dataset", "data set"),
    ("zero-shot", "zero shot"),
    ("few-shot", "few shot"),
    ("state-of-the-art", "state of the art"),
    ("real-world", "real world"),
    ("pre-training", "pretraining", "pre training"),
)


def _count_syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    groups = re.findall(r"[aeiouy]{1,2}", w)
    return max(1, len(groups))


def export_overleaf_bundle(
    tex_content: str,
    records: list[PaperRecord],
    output_dir_or_zip: str | Path,
    bib_filename: str = "references.bib",
    as_zip: bool = False,
) -> Path:
    """Export an Overleaf-compatible LaTeX directory or .zip bundle with synchronized references.bib."""
    bib_content = to_bibtex(records)
    synced_tex = sync_latex_bibliography(tex_content, bib_filename=bib_filename)
    out = Path(output_dir_or_zip)
    if as_zip or out.suffix.lower() == ".zip":
        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("main.tex", synced_tex)
            zf.writestr(bib_filename, bib_content)
        return out
    out.mkdir(parents=True, exist_ok=True)
    (out / "main.tex").write_text(synced_tex, encoding="utf-8")
    (out / bib_filename).write_text(bib_content, encoding="utf-8")
    return out


def sync_latex_bibliography(tex_content: str, bib_filename: str = "references.bib") -> str:
    """Ensure \\bibliography{...} / \\addbibresource{...} points to bib_filename."""
    stem = Path(bib_filename).stem
    if re.search(r"\\bibliography\{[^}]*\}", tex_content):
        return re.sub(r"\\bibliography\{[^}]*\}", rf"\\bibliography{{{stem}}}", tex_content)
    if re.search(r"\\addbibresource\{[^}]*\}", tex_content):
        return re.sub(r"\\addbibresource\{[^}]*\}", rf"\\addbibresource{{{bib_filename}}}", tex_content)
    if r"\end{document}" in tex_content:
        return tex_content.replace(r"\end{document}", f"\\bibliography{{{stem}}}\n\\end{{document}}")
    return tex_content + f"\n\\bibliography{{{stem}}}\n"


def insert_citations(tex_or_md: str, insertions: dict[str, list[str]], style: str = "latex") -> str:
    """Automatically insert \\cite{keys} or [@keys] after matching anchor substrings."""
    updated = tex_or_md
    for anchor, keys in insertions.items():
        if not keys or anchor not in updated:
            continue
        cite_str = rf"\cite{{{','.join(keys)}}}" if style == "latex" else "[" + "; ".join(f"@{k}" for k in keys) + "]"
        updated = updated.replace(anchor, f"{anchor} {cite_str}", 1)
    return updated


def validate_latex_template(tex_content: str, template_name: str = "article") -> dict[str, Any]:
    """Validate LaTeX documentclass, required sections, and bibliography style against template rules."""
    spec = JOURNAL_TEMPLATES.get(template_name.lower(), JOURNAL_TEMPLATES["article"])
    issues: list[str] = []

    doc_m = re.search(r"\\documentclass(?:\[[^\]]*\])?\{([^}]+)\}", tex_content)
    doc_cls = doc_m.group(1).strip() if doc_m else ""
    if not doc_cls:
        issues.append("Missing \\documentclass declaration.")
    elif doc_cls not in spec["documentclasses"]:
        issues.append(f"Document class '{doc_cls}' does not match '{template_name}' expected {spec['documentclasses']}.")

    sections = [m.group(1).strip().lower() for m in re.finditer(r"\\section\*?\{([^}]+)\}", tex_content)]
    has_abstract = bool(re.search(r"\\begin\{abstract\}", tex_content, re.I)) or "abstract" in sections
    for req in spec["required_sections"]:
        if req == "abstract":
            if not has_abstract:
                issues.append("Missing abstract section or abstract environment.")
        elif not any(req in s for s in sections):
            issues.append(f"Missing expected section matching '{req}'.")

    bib_style_m = re.search(r"\\bibliographystyle\{([^}]+)\}", tex_content)
    if bib_style_m and bib_style_m.group(1).strip() not in spec["bibliography_styles"]:
        issues.append(
            f"Bibliography style '{bib_style_m.group(1)}' differs from recommended {spec['bibliography_styles']}."
        )

    return {
        "template": template_name,
        "documentclass": doc_cls,
        "sections_found": sections,
        "valid": len(issues) == 0,
        "issues": issues,
    }


def _split_manuscript_sections(text: str) -> dict[str, str]:
    """Split LaTeX or Markdown manuscript into named sections."""
    sections: dict[str, str] = {}
    abs_m = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", text, re.DOTALL | re.I)
    if abs_m:
        sections["Abstract"] = abs_m.group(1).strip()

    pattern = re.compile(r"(?:^|\n)(?:\\section\*?\{([^}]+)\}|#{1,3}\s+(.+))")
    matches = list(pattern.finditer(text))
    if not matches:
        sections.setdefault("Body", text)
        return sections
    for idx, m in enumerate(matches):
        name = (m.group(1) or m.group(2) or "Section").strip()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        sections[name] = text[start:end].strip()
    return sections


def analyze_manuscript_quality(
    text: str,
    records: list[PaperRecord] | None = None,
    keywords: list[str] | None = None,
    plagiarism_plugin: PlagiarismCheckerPlugin | None = None,
) -> dict[str, Any]:
    """Audit abstract completeness, keyword relevance, section balance, citation distribution, recency, terminology, readability, grammar, and plagiarism."""
    sections = _split_manuscript_sections(text)
    abstract_text = sections.get("Abstract", "")
    abstract_words = len(abstract_text.split())
    abstract_complete = 80 <= abstract_words <= 350

    # Keyword relevance
    kws = list(keywords or [])
    kw_m = re.search(r"\\keywords\{([^}]+)\}", text) or re.search(r"^keywords\s*:\s*(.+)$", text, re.I | re.M)
    if kw_m and not kws:
        raw_kw = kw_m.group(1) or ""
        kws = [k.strip() for k in re.split(r"[;,]", raw_kw) if k.strip()]
    body_low = text.lower()
    keyword_coverage = {
        kw: (kw.lower() in body_low) for kw in kws
    }

    # Section balance & citation distribution
    section_word_counts = {sec: len(re.findall(r"\b\w+\b", body)) for sec, body in sections.items()}
    citation_distribution = {sec: len(extract_citation_keys_from_manuscript(body)) for sec, body in sections.items()}

    # Reference recency
    cited_keys = extract_citation_keys_from_manuscript(text)
    recency: dict[str, Any] = {"cited_count": len(set(cited_keys)), "recent_5yr_ratio": 0.0, "median_year": None}
    if records and cited_keys:
        by_key = {r.citation_key: r for r in records if r.citation_key}
        years = sorted(by_key[k].year for k in set(cited_keys) if k in by_key and by_key[k].year)
        if years:
            now_yr = datetime.now().year
            recent = sum(1 for y in years if y >= now_yr - 5)
            recency["recent_5yr_ratio"] = round(recent / len(years), 3)
            recency["median_year"] = years[len(years) // 2]

    # Terminology consistency
    terminology_warnings: list[str] = []
    for variants in TERMINOLOGY_GROUPS:
        used = [v for v in variants if re.search(r"\b" + re.escape(v) + r"\b", body_low)]
        if len(used) > 1:
            terminology_warnings.append(f"Mixed variants used: {used}")

    # Readability (Flesch Reading Ease & Flesch-Kincaid Grade)
    clean_prose = re.sub(r"\\[a-zA-Z]+\*?(?:\{[^}]*\})?", " ", text)
    sentences = [s.strip() for s in re.split(r"[.!?]+", clean_prose) if len(s.strip().split()) >= 3]
    words = re.findall(r"\b[A-Za-z]+\b", clean_prose)
    n_sent = max(1, len(sentences))
    n_words = max(1, len(words))
    n_syl = max(1, sum(_count_syllables(w) for w in words))
    flesch_ease = round(206.835 - 1.015 * (n_words / n_sent) - 84.6 * (n_syl / n_words), 2)
    fk_grade = round(0.39 * (n_words / n_sent) + 11.8 * (n_syl / n_words) - 15.59, 2)

    # Simple grammar & style diagnostics
    repeated_words = re.findall(r"\b([a-zA-Z]+)\s+\1\b", clean_prose, re.IGNORECASE)
    long_sentences = [s[:90] + "..." for s in sentences if len(s.split()) > 40]
    passive_hits = len(re.findall(r"\b(?:is|are|was|were|been|be)\s+\w+ed\b", clean_prose, re.IGNORECASE))

    # Plagiarism / originality check (plugin or local library n-gram overlap)
    if plagiarism_plugin is not None:
        plagiarism = plagiarism_plugin.check_text(clean_prose)
    else:
        plagiarism = _local_ngram_similarity_check(clean_prose, records or [])

    return {
        "word_count": n_words,
        "abstract_word_count": abstract_words,
        "abstract_complete": abstract_complete,
        "keyword_coverage": keyword_coverage,
        "section_word_counts": section_word_counts,
        "citation_distribution": citation_distribution,
        "reference_recency": recency,
        "terminology_warnings": terminology_warnings,
        "readability": {
            "flesch_reading_ease": flesch_ease,
            "flesch_kincaid_grade": fk_grade,
            "avg_sentence_length": round(n_words / n_sent, 2),
        },
        "grammar_diagnostics": {
            "repeated_words": repeated_words,
            "long_sentence_count": len(long_sentences),
            "passive_voice_matches": passive_hits,
        },
        "plagiarism_check": plagiarism,
    }


def _local_ngram_similarity_check(text: str, records: list[PaperRecord], n: int = 5) -> dict[str, Any]:
    """Compare manuscript 5-grams against library abstracts/full text to flag potential verbatim overlap."""
    tokens = normalize_text(text).split()
    if len(tokens) < n or not records:
        return {"engine": "local-ngram", "max_overlap_ratio": 0.0, "flagged_sources": []}
    ms_grams = {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}
    flagged: list[dict[str, Any]] = []
    max_ratio = 0.0
    for rec in records:
        ref_toks = normalize_text(f"{rec.abstract} {rec.full_text[:4000]}").split()
        if len(ref_toks) < n:
            continue
        ref_grams = {tuple(ref_toks[i : i + n]) for i in range(len(ref_toks) - n + 1)}
        overlap = len(ms_grams & ref_grams)
        ratio = round(overlap / max(1, len(ms_grams)), 4)
        max_ratio = max(max_ratio, ratio)
        if ratio >= 0.05:
            flagged.append({"paper_id": rec.paper_id, "citation_key": rec.citation_key, "overlap_ratio": ratio})
    return {"engine": "local-ngram", "max_overlap_ratio": max_ratio, "flagged_sources": flagged}


CLAIM_CUE_RE = re.compile(
    r"\b(studies show|prior work|previous work|researchers have|it is well known|demonstrated that|outperforms?|state-of-the-art|widely used)\b",
    re.IGNORECASE,
)


def recommend_missing_citations(
    manuscript_text: str,
    records: list[PaperRecord],
    top_k: int = 3,
) -> list[dict[str, Any]]:
    """Identify potentially unsupported claims in manuscript_text and recommend matching library citations."""
    recommendations: list[dict[str, Any]] = []
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", manuscript_text) if len(s.strip()) > 20]
    paper_tokens = {
        rec.paper_id: set(semantic_tokens(f"{rec.title} {rec.abstract} {rec.topic} {' '.join(rec.keywords)}"))
        for rec in records
    }

    for sent in sentences:
        has_cite = bool(re.search(r"\\cite[a-zA-Z]*\{|\[[^\]]*@[A-Za-z0-9_:\-]+", sent))
        if has_cite:
            continue
        if not CLAIM_CUE_RE.search(sent):
            continue
        s_toks = set(semantic_tokens(sent))
        if not s_toks:
            continue
        scored: list[tuple[float, PaperRecord]] = []
        for rec in records:
            p_toks = paper_tokens.get(rec.paper_id, set())
            if not p_toks:
                continue
            sim = len(s_toks & p_toks) / len(s_toks | p_toks)
            if sim > 0.0:
                scored.append((round(sim, 4), rec))
        scored.sort(key=lambda x: x[0], reverse=True)
        recommendations.append(
            {
                "unsupported_claim": sent,
                "recommended_citations": [
                    {
                        "citation_key": rec.citation_key,
                        "paper_id": rec.paper_id,
                        "title": rec.title,
                        "score": sc,
                    }
                    for sc, rec in scored[:top_k]
                ],
            }
        )
    return recommendations


def generate_literature_review_draft(
    records: list[PaperRecord],
    group_by: str = "topic",
    citation_style: str = "latex",
    ai_model: AIModelPlugin | None = None,
) -> str:
    """Generate structured literature-review prose paragraphs with source-level traceability."""
    if not records:
        return "No papers available to generate a literature review draft."

    grouped: dict[str, list[PaperRecord]] = {}
    for rec in records:
        if group_by == "year":
            key = str(rec.year) if rec.year else "Undated"
        elif group_by == "methodology":
            key = rec.methodology or "General Approaches"
        else:
            key = rec.topic or (rec.keywords[0] if rec.keywords else "General Literature")
        grouped.setdefault(key, []).append(rec)

    sections: list[str] = ["# Automated Literature Review Draft", ""]
    for theme, papers in sorted(grouped.items()):
        papers_sorted = sorted(papers, key=lambda p: p.year or 0)
        sections.append(f"## {theme}")
        sections.append("")
        if ai_model is not None:
            ctx = "\n".join(
                f"[{p.citation_key}] ({p.year}) {p.title}. Method: {p.methodology}. Findings: {p.key_findings or p.abstract[:200]}. Limitations: {'; '.join(p.limitations)}"
                for p in papers_sorted
            )
            try:
                draft = ai_model.generate(
                    f"Write a concise academic literature review paragraph synthesizing these works on '{theme}', citing every claim with [key].",
                    context=ctx,
                )
                sections.append(draft.strip())
                sections.append("")
                continue
            except Exception:
                pass

        para_sentences: list[str] = []
        for p in papers_sorted:
            cite = rf"\cite{{{p.citation_key}}}" if citation_style == "latex" else f"[@{p.citation_key}]"
            auth = p.first_author_last_name.capitalize()
            yr = f" ({p.year})" if p.year else ""
            method_part = f" employing {p.methodology}" if p.methodology else ""
            ds_part = f" on {', '.join(p.datasets[:3])}" if p.datasets else ""
            finding = p.key_findings or (p.abstract.split(".")[0] if p.abstract else p.title)
            finding = finding.rstrip(".")
            sent = f"{auth}{yr} {cite} investigated {p.title}{method_part}{ds_part}, reporting that {finding}."
            if p.limitations:
                sent += f" However, a noted limitation is that {p.limitations[0].rstrip('.')}."
            para_sentences.append(sent)

        sections.append(" ".join(para_sentences))
        sections.append("")

    return "\n".join(sections)
