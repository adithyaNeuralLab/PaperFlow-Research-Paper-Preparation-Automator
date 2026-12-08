"""AI-powered PDF summarization, semantic similarity detection, and library RAG Q&A."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
import re
from typing import Any

from .models import PaperRecord, normalize_text
from .plugins import AIModelPlugin
from .review_table import DATASET_PATTERN, METHOD_HINTS, METRIC_PATTERN

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "he",
    "in", "is", "it", "its", "of", "on", "or", "that", "the", "this", "to", "was",
    "we", "were", "will", "with", "our", "their", "these", "those", "which", "can",
    "using", "used", "based", "into", "over", "between", "such", "also", "more",
}

# Concept clusters enabling semantic similarity even when terminology differs
CONCEPT_SYNONYMS: dict[str, tuple[str, ...]] = {
    "concept_attention": ("transformer", "self-attention", "attention", "sequence transduction", "multi-head"),
    "concept_llm": ("large language model", "llm", "foundation model", "generative pretrained", "gpt", "instruction tuning"),
    "concept_rag": ("retrieval-augmented", "rag", "dense retrieval", "knowledge-intensive", "open-domain qa"),
    "concept_efficiency": ("sparse", "pruning", "quantization", "distillation", "low-rank", "lora", "parameter-efficient", "lightweight"),
    "concept_generalization": ("out-of-distribution", "ood", "domain adaptation", "domain generalization", "cross-domain", "transfer learning"),
    "concept_vision": ("image classification", "object detection", "segmentation", "visual representation", "convolutional", "vit"),
    "concept_graph": ("graph neural network", "gnn", "message passing", "node classification", "knowledge graph"),
    "concept_rl": ("reinforcement learning", "policy gradient", "reward model", "rlhf", "markov decision"),
    "concept_uncertainty": ("bayesian", "calibration", "uncertainty estimation", "conformal prediction", "confidence"),
    "concept_medical": ("clinical", "biomedical", "healthcare", "electronic health", "ehr", "radiology", "diagnosis"),
}


def _stem_token(tok: str) -> str:
    for suffix in ("izations", "ization", "ational", "iveness", "ements", "ments", "ities", "ingly", "edly", "ing", "ied", "ies", "ion", "ity", "ment", "ness", "able", "ible", "ally", "ed", "es", "ly", "s"):
        if len(tok) > len(suffix) + 3 and tok.endswith(suffix):
            return tok[: -len(suffix)]
    return tok


def semantic_tokens(text: str) -> list[str]:
    """Tokenize, remove stopwords, stem, and inject canonical concept tags."""
    norm = normalize_text(text)
    raw_tokens = [t for t in norm.split() if len(t) > 2 and t not in STOPWORDS]
    tokens = [_stem_token(t) for t in raw_tokens]
    low = (text or "").lower()
    for concept_id, phrases in CONCEPT_SYNONYMS.items():
        if any(ph in low for ph in phrases):
            tokens.append(concept_id)
            tokens.append(concept_id)  # Boost shared conceptual signal
    return tokens


def _tfidf_vectors(docs: list[list[str]]) -> list[dict[str, float]]:
    n_docs = len(docs)
    df: dict[str, int] = {}
    for doc in docs:
        for tok in set(doc):
            df[tok] = df.get(tok, 0) + 1
    vectors: list[dict[str, float]] = []
    for doc in docs:
        tf: dict[str, int] = {}
        for tok in doc:
            tf[tok] = tf.get(tok, 0) + 1
        vec: dict[str, float] = {}
        total = max(1, len(doc))
        for tok, cnt in tf.items():
            idf = math.log((1 + n_docs) / (1 + df[tok])) + 1.0
            vec[tok] = (cnt / total) * idf
        vectors.append(vec)
    return vectors


def _cosine_sim(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    dot = sum(val * b.get(k, 0.0) for k, val in a.items())
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def semantic_similarity(rec_a: PaperRecord, rec_b: PaperRecord) -> float:
    """Compute semantic similarity [0.0, 1.0] between two papers across terminology variants."""
    text_a = " ".join([rec_a.title, rec_a.abstract, rec_a.topic, " ".join(rec_a.keywords), rec_a.methodology, rec_a.full_text[:2000]])
    text_b = " ".join([rec_b.title, rec_b.abstract, rec_b.topic, " ".join(rec_b.keywords), rec_b.methodology, rec_b.full_text[:2000]])
    toks_a = semantic_tokens(text_a)
    toks_b = semantic_tokens(text_b)
    if not toks_a or not toks_b:
        return 0.0
    vecs = _tfidf_vectors([toks_a, toks_b])
    cos = _cosine_sim(vecs[0], vecs[1])

    concepts_a = {t for t in toks_a if t.startswith("concept_")}
    concepts_b = {t for t in toks_b if t.startswith("concept_")}
    concept_bonus = 0.0
    if concepts_a and concepts_b:
        concept_bonus = 0.25 * (len(concepts_a & concepts_b) / len(concepts_a | concepts_b))
    return round(min(1.0, cos + concept_bonus), 4)


def find_semantically_similar(
    target: PaperRecord,
    library: list[PaperRecord],
    top_k: int = 5,
    min_score: float = 0.15,
) -> list[dict[str, Any]]:
    """Find conceptually related papers in a library ranked by semantic similarity."""
    scored: list[dict[str, Any]] = []
    docs = [semantic_tokens(" ".join([target.title, target.abstract, target.topic, " ".join(target.keywords), target.full_text[:2000]]))]
    candidates = [p for p in library if p.paper_id != target.paper_id]
    if not candidates:
        return []
    for p in candidates:
        docs.append(semantic_tokens(" ".join([p.title, p.abstract, p.topic, " ".join(p.keywords), p.full_text[:2000]])))

    vecs = _tfidf_vectors(docs)
    t_vec = vecs[0]
    t_concepts = {t for t in docs[0] if t.startswith("concept_")}
    for idx, cand in enumerate(candidates):
        cos = _cosine_sim(t_vec, vecs[idx + 1])
        c_concepts = {t for t in docs[idx + 1] if t.startswith("concept_")}
        shared_concepts = sorted(c.replace("concept_", "") for c in (t_concepts & c_concepts))
        bonus = 0.2 * (len(t_concepts & c_concepts) / len(t_concepts | c_concepts)) if (t_concepts and c_concepts) else 0.0
        score = round(min(1.0, cos + bonus), 4)
        if score >= min_score:
            scored.append(
                {
                    "paper_id": cand.paper_id,
                    "citation_key": cand.citation_key,
                    "title": cand.title,
                    "score": score,
                    "shared_concepts": shared_concepts,
                }
            )
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:top_k]


@dataclass
class PaperSummary:
    """Structured multi-aspect summary of a research paper."""

    paper_id: str
    citation_key: str
    objectives: str = ""
    problem_statement: str = ""
    proposed_methodology: str = ""
    datasets: list[str] = field(default_factory=list)
    experimental_setup: str = ""
    results: str = ""
    limitations: str = ""
    future_scope: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _first_matching_sentence(sentences: list[str], pattern: re.Pattern[str], fallback: str = "") -> str:
    for s in sentences:
        if pattern.search(s):
            return s.strip()[:320]
    return fallback


def summarize_paper(
    record: PaperRecord,
    ai_model: AIModelPlugin | None = None,
) -> PaperSummary:
    """Generate a structured research summary using an AIModelPlugin or pure-Python NLP fallback."""
    corpus = "\n".join(p for p in (record.abstract, record.full_text) if p)
    if ai_model is not None:
        prompt = (
            "Return JSON with keys: objectives, problem_statement, proposed_methodology, "
            "datasets (list), experimental_setup, results, limitations, future_scope."
        )
        try:
            raw = ai_model.generate(prompt, context=corpus[:8000])
            import json
            parsed = json.loads(raw)
            summary = PaperSummary(
                paper_id=record.paper_id,
                citation_key=record.citation_key,
                objectives=str(parsed.get("objectives", "")),
                problem_statement=str(parsed.get("problem_statement", "")),
                proposed_methodology=str(parsed.get("proposed_methodology", "")),
                datasets=list(parsed.get("datasets", [])),
                experimental_setup=str(parsed.get("experimental_setup", "")),
                results=str(parsed.get("results", "")),
                limitations=str(parsed.get("limitations", "")),
                future_scope=str(parsed.get("future_scope", "")),
            )
            record.summary = summary.to_dict()
            return summary
        except Exception:
            pass

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", corpus)) if len(s.strip()) > 15]
    objectives = _first_matching_sentence(
        sentences,
        re.compile(r"\b(we aim|our goal|objective|we investigate|we study|we address|this paper focuses)\b", re.I),
        sentences[0] if sentences else record.title,
    )
    problem_statement = _first_matching_sentence(
        sentences,
        re.compile(r"\b(problem|challenge|bottleneck|however|existing methods|traditional|struggle|suffer)\b", re.I),
    )
    proposed_methodology = _first_matching_sentence(
        sentences,
        re.compile(r"\b(we propose|we introduce|we present|our approach|our method|architecture|framework|algorithm)\b", re.I),
        record.methodology,
    )
    datasets = list(dict.fromkeys(record.datasets or DATASET_PATTERN.findall(corpus)))[:8]
    if not record.methodology:
        found = [m for m in METHOD_HINTS if re.search(r"\b" + re.escape(m) + r"\b", corpus, re.I)]
        if found and not proposed_methodology:
            proposed_methodology = ", ".join(found[:4])
    metrics = list(dict.fromkeys(record.metrics or METRIC_PATTERN.findall(corpus)))[:6]
    experimental_setup = _first_matching_sentence(
        sentences,
        re.compile(r"\b(experiment|evaluated on|benchmark|hyperparameter|epoch|learning rate|batch size|baseline|ablation)\b", re.I),
        f"Datasets: {', '.join(datasets)}; Metrics: {', '.join(metrics)}".strip("; ") if (datasets or metrics) else "",
    )
    results = _first_matching_sentence(
        sentences,
        re.compile(
            r"\b(outperform(?:s|ed|ing)?|achiev(?:e|es|ed|ing)|demonstrat(?:e|es|ed|ing)|show(?:s|ed|n)? that|"
            r"improv(?:e|es|ed|ing)|gain(?:s|ed)?|accuracy|BLEU|ROUGE|F1|perplexity|score|SOTA)\b|%",
            re.I,
        ),
        record.key_findings,
    )
    limitations = _first_matching_sentence(
        sentences,
        re.compile(r"\b(limitation|limited to|drawback|costly|does not scale|lack of|assumption|fail)\b", re.I),
        "; ".join(record.limitations),
    )
    future_scope = _first_matching_sentence(
        sentences,
        re.compile(r"\b(future work|future direction|in the future|we plan to|promising avenue|remains unexplored|open question)\b", re.I),
    )

    summary = PaperSummary(
        paper_id=record.paper_id,
        citation_key=record.citation_key,
        objectives=objectives,
        problem_statement=problem_statement,
        proposed_methodology=proposed_methodology,
        datasets=datasets,
        experimental_setup=experimental_setup,
        results=results,
        limitations=limitations,
        future_scope=future_scope,
    )
    record.summary = summary.to_dict()
    return summary


@dataclass
class RAGChunk:
    """A searchable text chunk belonging to a library paper."""

    paper_id: str
    citation_key: str
    title: str
    chunk_index: int
    text: str
    tokens: list[str] = field(default_factory=list)


@dataclass
class RAGAnswer:
    """Grounded answer produced by PaperRAGIndex with supporting passages."""

    question: str
    answer: str
    sources: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PaperRAGIndex:
    """Semantic + BM25 Retrieval-Augmented Generation Q&A across a paper library."""

    def __init__(self, chunk_size_words: int = 90, overlap_words: int = 20) -> None:
        self.chunk_size_words = chunk_size_words
        self.overlap_words = overlap_words
        self.chunks: list[RAGChunk] = []
        self._vectors: list[dict[str, float]] = []

    def index_papers(self, records: list[PaperRecord]) -> int:
        """Chunk and index all papers in the library."""
        self.chunks = []
        for rec in records:
            text = "\n".join(p for p in (rec.title, rec.abstract, rec.full_text) if p).strip()
            if not text:
                continue
            words = text.split()
            step = max(10, self.chunk_size_words - self.overlap_words)
            idx = 0
            c_idx = 0
            while idx < len(words):
                segment = " ".join(words[idx : idx + self.chunk_size_words])
                self.chunks.append(
                    RAGChunk(
                        paper_id=rec.paper_id,
                        citation_key=rec.citation_key or rec.paper_id,
                        title=rec.title,
                        chunk_index=c_idx,
                        text=segment,
                        tokens=semantic_tokens(segment),
                    )
                )
                c_idx += 1
                if idx + self.chunk_size_words >= len(words):
                    break
                idx += step
        self._vectors = _tfidf_vectors([c.tokens for c in self.chunks]) if self.chunks else []
        return len(self.chunks)

    def retrieve(self, query: str, top_k: int = 5) -> list[tuple[RAGChunk, float]]:
        """Retrieve top-k relevant passages using hybrid TF-IDF + concept + BM25-like term scoring."""
        if not self.chunks:
            return []
        q_tokens = semantic_tokens(query)
        if not q_tokens:
            return []
        q_set = set(q_tokens)
        q_vec = _tfidf_vectors([q_tokens])[0]
        scored: list[tuple[RAGChunk, float]] = []
        for idx, chunk in enumerate(self.chunks):
            cos = _cosine_sim(q_vec, self._vectors[idx])
            overlap = len(q_set & set(chunk.tokens)) / max(1, len(q_set))
            score = round(0.65 * cos + 0.35 * overlap, 4)
            if score > 0.0:
                scored.append((chunk, score))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]

    def ask(
        self,
        question: str,
        top_k: int = 4,
        ai_model: AIModelPlugin | None = None,
    ) -> RAGAnswer:
        """Answer a research question across the indexed PDF library with grounded citations."""
        hits = self.retrieve(question, top_k=top_k)
        if not hits:
            return RAGAnswer(
                question=question,
                answer="No relevant passages were found in the indexed library.",
                sources=[],
            )

        sources = [
            {
                "paper_id": chunk.paper_id,
                "citation_key": chunk.citation_key,
                "title": chunk.title,
                "chunk_index": chunk.chunk_index,
                "score": score,
                "excerpt": chunk.text[:300],
            }
            for chunk, score in hits
        ]

        if ai_model is not None:
            ctx = "\n\n".join(f"[{s['citation_key']}] {s['excerpt']}" for s in sources)
            try:
                generated = ai_model.generate(
                    f"Answer the question concisely using only the provided context and cite keys like [key]: {question}",
                    context=ctx,
                )
                return RAGAnswer(question=question, answer=generated, sources=sources)
            except Exception:
                pass

        # Extractive RAG synthesis: select best-matching sentences from retrieved chunks
        q_terms = set(semantic_tokens(question))
        best_sentences: list[tuple[float, str, str]] = []
        for chunk, chunk_score in hits:
            for sent in re.split(r"(?<=[.!?])\s+", chunk.text):
                s_clean = sent.strip()
                if len(s_clean) < 15:
                    continue
                s_toks = set(semantic_tokens(s_clean))
                s_overlap = len(q_terms & s_toks) / max(1, len(q_terms))
                rank = chunk_score + s_overlap
                best_sentences.append((rank, chunk.citation_key, s_clean))
        best_sentences.sort(key=lambda x: x[0], reverse=True)

        seen_sents: set[str] = set()
        answer_parts: list[str] = []
        for _, ckey, sent in best_sentences:
            if sent not in seen_sents:
                seen_sents.add(sent)
                answer_parts.append(f"{sent} [{ckey}]")
            if len(answer_parts) >= 3:
                break

        answer = " ".join(answer_parts) if answer_parts else f"Relevant context found in [{sources[0]['citation_key']}]: {sources[0]['excerpt']}"
        return RAGAnswer(question=question, answer=answer, sources=sources)
