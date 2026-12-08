"""Citation network analysis and author, institution, journal, and conference analytics."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

from .models import PaperRecord, normalize_text


@dataclass
class CitationGraph:
    """Directed citation graph supporting forward/backward tracking, co-citation, bibliographic coupling, and PageRank."""

    nodes: dict[str, dict[str, Any]] = field(default_factory=dict)
    edges: list[tuple[str, str]] = field(default_factory=list)  # (citing_id, cited_id)

    @classmethod
    def from_papers(cls, records: list[PaperRecord]) -> CitationGraph:
        graph = cls()
        doi_map: dict[str, str] = {}
        key_map: dict[str, str] = {}
        title_map: dict[str, str] = {}

        for rec in records:
            graph.nodes[rec.paper_id] = {
                "paper_id": rec.paper_id,
                "citation_key": rec.citation_key,
                "title": rec.title,
                "year": rec.year,
                "venue": rec.venue,
                "citation_count": rec.citation_count,
            }
            if rec.doi:
                doi_map[rec.doi.lower()] = rec.paper_id
            if rec.citation_key:
                key_map[rec.citation_key.lower()] = rec.paper_id
            if rec.title:
                title_map[normalize_text(rec.title)] = rec.paper_id

        edge_set: set[tuple[str, str]] = set()
        for rec in records:
            # Explicit citations_out IDs/DOIs/keys
            for target in rec.citations_out:
                t_low = target.lower().strip()
                resolved = (
                    target if target in graph.nodes
                    else doi_map.get(t_low) or key_map.get(t_low) or title_map.get(normalize_text(target))
                )
                if resolved and resolved != rec.paper_id:
                    edge_set.add((rec.paper_id, resolved))

            # Explicit citations_in IDs/DOIs/keys
            for src in rec.citations_in:
                s_low = src.lower().strip()
                resolved = (
                    src if src in graph.nodes
                    else doi_map.get(s_low) or key_map.get(s_low) or title_map.get(normalize_text(src))
                )
                if resolved and resolved != rec.paper_id:
                    edge_set.add((resolved, rec.paper_id))

            # Infer edges from extracted references text
            for ref_str in rec.references:
                norm_ref = normalize_text(ref_str)
                for other_norm_title, other_id in title_map.items():
                    if other_id != rec.paper_id and len(other_norm_title) > 15 and other_norm_title in norm_ref:
                        edge_set.add((rec.paper_id, other_id))
                for doi_val, other_id in doi_map.items():
                    if other_id != rec.paper_id and doi_val in ref_str.lower():
                        edge_set.add((rec.paper_id, other_id))

        graph.edges = sorted(edge_set)
        return graph

    def forward_citations(self, paper_id: str) -> list[str]:
        """Papers that cite paper_id."""
        return [src for src, dst in self.edges if dst == paper_id]

    def backward_citations(self, paper_id: str) -> list[str]:
        """Papers cited by paper_id."""
        return [dst for src, dst in self.edges if src == paper_id]

    def co_citation_matrix(self) -> dict[tuple[str, str], int]:
        """Count how many citing papers jointly cite each pair (A, B)."""
        by_citing: dict[str, list[str]] = {}
        for src, dst in self.edges:
            by_citing.setdefault(src, []).append(dst)
        counts: dict[tuple[str, str], int] = {}
        for cited_list in by_citing.values():
            uniq = sorted(set(cited_list))
            for i in range(len(uniq)):
                for j in range(i + 1, len(uniq)):
                    pair = (uniq[i], uniq[j])
                    counts[pair] = counts.get(pair, 0) + 1
        return counts

    def bibliographic_coupling(self) -> dict[tuple[str, str], int]:
        """Count how many references each pair of citing papers (A, B) shares."""
        by_cited: dict[str, list[str]] = {}
        for src, dst in self.edges:
            by_cited.setdefault(dst, []).append(src)
        counts: dict[tuple[str, str], int] = {}
        for citing_list in by_cited.values():
            uniq = sorted(set(citing_list))
            for i in range(len(uniq)):
                for j in range(i + 1, len(uniq)):
                    pair = (uniq[i], uniq[j])
                    counts[pair] = counts.get(pair, 0) + 1
        return counts

    def pagerank(self, damping: float = 0.85, iterations: int = 30) -> dict[str, float]:
        """Compute PageRank centrality to identify influential papers in the citation graph."""
        n = len(self.nodes)
        if n == 0:
            return {}
        ranks = {nid: 1.0 / n for nid in self.nodes}
        out_links: dict[str, list[str]] = {nid: [] for nid in self.nodes}
        in_links: dict[str, list[str]] = {nid: [] for nid in self.nodes}
        for src, dst in self.edges:
            out_links[src].append(dst)
            in_links[dst].append(src)

        for _ in range(iterations):
            dangling_sum = sum(ranks[nid] for nid, outs in out_links.items() if not outs)
            next_ranks: dict[str, float] = {}
            for nid in self.nodes:
                inbound = sum(ranks[src] / len(out_links[src]) for src in in_links[nid])
                next_ranks[nid] = (1.0 - damping) / n + damping * (inbound + dangling_sum / n)
            ranks = next_ranks
        return {k: round(v, 6) for k, v in ranks.items()}

    def influential_papers(self, top_k: int = 10) -> list[dict[str, Any]]:
        """Rank papers combining internal PageRank, internal in-degree, and external citation count."""
        pr = self.pagerank()
        ranked: list[dict[str, Any]] = []
        for nid, meta in self.nodes.items():
            in_deg = len(self.forward_citations(nid))
            ext_cites = int(meta.get("citation_count", 0))
            influence_score = round(pr.get(nid, 0.0) * 100.0 + in_deg * 2.0 + ext_cites * 0.05, 3)
            ranked.append(
                {
                    "paper_id": nid,
                    "citation_key": meta.get("citation_key", ""),
                    "title": meta.get("title", ""),
                    "in_degree": in_deg,
                    "external_citations": ext_cites,
                    "pagerank": pr.get(nid, 0.0),
                    "influence_score": influence_score,
                }
            )
        ranked.sort(key=lambda r: r["influence_score"], reverse=True)
        return ranked[:top_k]

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": list(self.nodes.values()),
            "edges": [{"source": s, "target": t} for s, t in self.edges],
            "influential_papers": self.influential_papers(),
        }


def compute_research_analytics(records: list[PaperRecord]) -> dict[str, Any]:
    """Compute author, institution, journal/conference, publication trend, and collaboration analytics."""
    author_stats: dict[str, dict[str, Any]] = {}
    institution_counts: dict[str, int] = {}
    venue_stats: dict[str, dict[str, Any]] = {}
    year_counts: dict[int, int] = {}
    collab_edges: dict[tuple[str, str], int] = {}

    for rec in records:
        if rec.year:
            year_counts[rec.year] = year_counts.get(rec.year, 0) + 1

        if rec.venue:
            v = venue_stats.setdefault(rec.venue, {"venue": rec.venue, "papers": 0, "citations": 0})
            v["papers"] += 1
            v["citations"] += rec.citation_count

        for aff in rec.affiliations:
            if aff:
                institution_counts[aff] = institution_counts.get(aff, 0) + 1

        names = [a.full_name for a in rec.authors if a.full_name]
        for a in rec.authors:
            if not a.full_name:
                continue
            entry = author_stats.setdefault(
                a.full_name,
                {"author": a.full_name, "papers": 0, "citations": 0, "paper_citations": []},
            )
            entry["papers"] += 1
            entry["citations"] += rec.citation_count
            entry["paper_citations"].append(rec.citation_count)
            if a.affiliation:
                institution_counts[a.affiliation] = institution_counts.get(a.affiliation, 0) + 1

        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                pair = tuple(sorted((names[i], names[j])))
                collab_edges[pair] = collab_edges.get(pair, 0) + 1  # type: ignore[index]

    # Compute h-index per author from their papers in the collection
    top_authors: list[dict[str, Any]] = []
    for st in author_stats.values():
        cites_sorted = sorted(st["paper_citations"], reverse=True)
        h_idx = sum(1 for idx, c in enumerate(cites_sorted, start=1) if c >= idx)
        top_authors.append(
            {
                "author": st["author"],
                "papers": st["papers"],
                "citations": st["citations"],
                "h_index_local": h_idx,
            }
        )
    top_authors.sort(key=lambda x: (x["papers"], x["citations"]), reverse=True)

    top_venues = sorted(venue_stats.values(), key=lambda x: (x["papers"], x["citations"]), reverse=True)
    top_institutions = [
        {"institution": k, "papers": v}
        for k, v in sorted(institution_counts.items(), key=lambda kv: kv[1], reverse=True)
    ]
    collaborations = [
        {"author_a": a, "author_b": b, "joint_papers": cnt}
        for (a, b), cnt in sorted(collab_edges.items(), key=lambda kv: kv[1], reverse=True)
    ]

    return {
        "total_papers": len(records),
        "publication_trends": dict(sorted(year_counts.items())),
        "top_authors": top_authors,
        "top_institutions": top_institutions,
        "top_venues": top_venues,
        "collaboration_network": collaborations,
    }
