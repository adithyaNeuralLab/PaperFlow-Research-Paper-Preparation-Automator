"""Duplicate detection across PDFs, PaperRecords, and extracted reference strings."""

from __future__ import annotations

from difflib import SequenceMatcher
import hashlib
import re

from .models import DuplicateGroup, PaperRecord, normalize_text


def _token_jaccard(a: str, b: str) -> float:
    ta = set(a.split())
    tb = set(b.split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def title_similarity(title_a: str, title_b: str) -> float:
    """Compute blended sequence + token Jaccard similarity between two titles."""
    na = normalize_text(title_a)
    nb = normalize_text(title_b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    seq = SequenceMatcher(None, na, nb).ratio()
    jac = _token_jaccard(na, nb)
    return 0.6 * seq + 0.4 * jac


def _author_overlap(rec_a: PaperRecord, rec_b: PaperRecord) -> bool:
    """Return True if at least one author last name overlaps (or one record lacks authors)."""
    if not rec_a.authors or not rec_b.authors:
        return True
    last_a = {normalize_text(a.last_name or a.full_name.split()[-1]) for a in rec_a.authors if a.full_name}
    last_b = {normalize_text(b.last_name or b.full_name.split()[-1]) for b in rec_b.authors if b.full_name}
    return bool(last_a & last_b)


def _years_compatible(rec_a: PaperRecord, rec_b: PaperRecord) -> bool:
    """Allow up to 1 year difference (e.g., preprint vs published proceedings)."""
    if rec_a.year is None or rec_b.year is None:
        return True
    return abs(rec_a.year - rec_b.year) <= 1


class _UnionFind:
    def __init__(self, items: list[str]) -> None:
        self.parent = {x: x for x in items}

    def find(self, x: str) -> str:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def detect_duplicate_papers(
    records: list[PaperRecord],
    title_threshold: float = 0.86,
) -> list[DuplicateGroup]:
    """Detect exact and near-duplicate PaperRecords in a collection.

    Checks in order of certainty:
    1. Identical SHA-256 file hash
    2. Identical normalized DOI
    3. Identical normalized arXiv ID
    4. Fuzzy title similarity >= title_threshold with compatible year and author overlap
    """
    if len(records) < 2:
        return []

    ids = [r.paper_id for r in records]
    by_id = {r.paper_id: r for r in records}
    uf = _UnionFind(ids)
    pair_reasons: dict[tuple[str, str], tuple[str, float, str]] = {}

    def record_match(id_a: str, id_b: str, reason: str, confidence: float, detail: str) -> None:
        uf.union(id_a, id_b)
        key = (min(id_a, id_b), max(id_a, id_b))
        existing = pair_reasons.get(key)
        if not existing or confidence > existing[1]:
            pair_reasons[key] = (reason, confidence, detail)

    # Index exact keys
    hash_map: dict[str, list[str]] = {}
    doi_map: dict[str, list[str]] = {}
    arxiv_map: dict[str, list[str]] = {}

    for rec in records:
        if rec.file_hash:
            hash_map.setdefault(rec.file_hash, []).append(rec.paper_id)
        if rec.doi:
            doi_map.setdefault(rec.doi.lower(), []).append(rec.paper_id)
        if rec.arxiv_id:
            base_arxiv = re.sub(r"v\d+$", "", rec.arxiv_id.lower())
            arxiv_map.setdefault(base_arxiv, []).append(rec.paper_id)

    for h, group in hash_map.items():
        for idx in range(1, len(group)):
            record_match(group[0], group[idx], "file_hash", 1.0, f"Identical SHA-256 ({h[:10]})")

    for doi, group in doi_map.items():
        for idx in range(1, len(group)):
            record_match(group[0], group[idx], "doi", 1.0, f"Identical DOI ({doi})")

    for ax, group in arxiv_map.items():
        for idx in range(1, len(group)):
            record_match(group[0], group[idx], "arxiv_id", 0.98, f"Identical arXiv ID ({ax})")

    # Pairwise fuzzy check
    n = len(records)
    for i in range(n):
        for j in range(i + 1, n):
            ra, rb = records[i], records[j]
            if uf.find(ra.paper_id) == uf.find(rb.paper_id):
                continue
            if not ra.title or not rb.title:
                continue
            sim = title_similarity(ra.title, rb.title)
            if sim >= title_threshold and _years_compatible(ra, rb) and _author_overlap(ra, rb):
                record_match(
                    ra.paper_id,
                    rb.paper_id,
                    "fuzzy_title_author",
                    round(sim, 3),
                    f"Title similarity {sim:.2f}",
                )

    # Collect connected components with >1 member
    components: dict[str, list[str]] = {}
    for pid in ids:
        root = uf.find(pid)
        components.setdefault(root, []).append(pid)

    groups: list[DuplicateGroup] = []
    for members in components.values():
        if len(members) < 2:
            continue
        # Choose canonical record with highest richness score (tie-break by order)
        canonical = max(members, key=lambda pid: by_id[pid].metadata_richness_score())

        best_reason = "fuzzy_title_author"
        best_conf = 0.0
        details: list[str] = []
        for idx_a in range(len(members)):
            for idx_b in range(idx_a + 1, len(members)):
                key = (min(members[idx_a], members[idx_b]), max(members[idx_a], members[idx_b]))
                if key in pair_reasons:
                    r, c, d = pair_reasons[key]
                    if c >= best_conf:
                        best_conf = c
                        best_reason = r
                    details.append(d)

        gid = hashlib.sha1("|".join(sorted(members)).encode("utf-8")).hexdigest()[:10]
        groups.append(
            DuplicateGroup(
                group_id=gid,
                canonical_id=canonical,
                member_ids=members,
                match_reason=best_reason,
                confidence=round(best_conf, 3),
                details="; ".join(sorted(set(details))),
            )
        )

    return groups


def detect_duplicate_reference_strings(
    references: list[str],
    threshold: float = 0.85,
) -> list[dict[str, object]]:
    """Detect duplicate entries within a list of raw reference strings."""
    if len(references) < 2:
        return []
    duplicates: list[dict[str, object]] = []
    normed = [normalize_text(r) for r in references]
    seen_groups: list[list[int]] = []
    assigned: set[int] = set()

    for i in range(len(references)):
        if i in assigned or not normed[i]:
            continue
        group = [i]
        for j in range(i + 1, len(references)):
            if j in assigned or not normed[j]:
                continue
            sim = SequenceMatcher(None, normed[i], normed[j]).ratio()
            if sim >= threshold:
                group.append(j)
                assigned.add(j)
        if len(group) > 1:
            assigned.add(i)
            seen_groups.append(group)

    for grp in seen_groups:
        duplicates.append(
            {
                "indices": grp,
                "canonical": references[grp[0]],
                "duplicates": [references[idx] for idx in grp[1:]],
            }
        )
    return duplicates
