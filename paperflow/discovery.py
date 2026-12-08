"""Intelligent academic paper discovery and open-access full-text retrieval."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .metadata import generate_citation_key, parse_authors_string
from .models import Author, PaperRecord
from .pdf_reader import compute_file_hash
from .pipeline_runner import ResponseCache
from .storage import PrivacyConfig


@dataclass
class AuthorProfile:
    """Rich author profile returned from discovery APIs."""

    name: str
    author_id: str = ""
    affiliations: list[str] = field(default_factory=list)
    paper_count: int = 0
    citation_count: int = 0
    h_index: int = 0


def _default_http_get(url: str, headers: dict[str, str] | None = None, timeout: int = 15) -> bytes:
    req_headers = {"User-Agent": "PaperFlow/0.2.0 (mailto:paperflow@example.org)"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


class DiscoveryClient:
    """Unified search and metadata retrieval across Semantic Scholar, Crossref, OpenAlex, arXiv, and PubMed."""

    def __init__(
        self,
        http_get: Callable[[str], bytes] | None = None,
        cache: ResponseCache | None = None,
        privacy: PrivacyConfig | None = None,
    ) -> None:
        self._http_get = http_get or (lambda u: _default_http_get(u))
        self.cache = cache or ResponseCache()
        self.privacy = privacy or PrivacyConfig()

    def _fetch_bytes(self, provider: str, url: str) -> bytes:
        if not self.privacy.is_provider_allowed(provider):
            raise PermissionError(f"External access to provider '{provider}' is disabled by PrivacyConfig")
        cached = self.cache.get(f"{provider}:{url}")
        if cached is not None:
            return cached.encode("utf-8") if isinstance(cached, str) else bytes(cached)
        raw = self._http_get(url)
        try:
            self.cache.set(f"{provider}:{url}", raw.decode("utf-8"))
        except UnicodeDecodeError:
            pass
        return raw

    def search_semantic_scholar(self, query: str, limit: int = 10) -> list[PaperRecord]:
        fields = "title,abstract,year,venue,authors.name,authors.affiliations,citationCount,influentialCitationCount,externalIds,openAccessPdf,url"
        url = (
            "https://api.semanticscholar.org/graph/v1/paper/search?"
            + urllib.parse.urlencode({"query": query, "limit": limit, "fields": fields})
        )
        data = json.loads(self._fetch_bytes("semantic_scholar", url).decode("utf-8"))
        records: list[PaperRecord] = []
        for item in data.get("data", []):
            ext = item.get("externalIds") or {}
            authors = [Author(full_name=a.get("name", "")) for a in item.get("authors", []) if a.get("name")]
            affs = [
                aff
                for a in item.get("authors", [])
                for aff in (a.get("affiliations") or [])
                if aff
            ]
            oa_pdf = (item.get("openAccessPdf") or {}).get("url", "")
            rec = PaperRecord(
                title=item.get("title") or "",
                authors=authors,
                year=item.get("year"),
                venue=item.get("venue") or "",
                doi=ext.get("DOI") or "",
                arxiv_id=ext.get("ArXiv") or "",
                url=item.get("url") or "",
                abstract=item.get("abstract") or "",
                citation_count=int(item.get("citationCount") or 0),
                influential_citation_count=int(item.get("influentialCitationCount") or 0),
                open_access_url=oa_pdf,
                pdf_url=oa_pdf,
                affiliations=list(dict.fromkeys(affs)),
            )
            rec.citation_key = generate_citation_key(rec)
            records.append(rec)
        return records

    def search_crossref(self, query: str, limit: int = 10) -> list[PaperRecord]:
        url = "https://api.crossref.org/works?" + urllib.parse.urlencode({"query": query, "rows": limit})
        data = json.loads(self._fetch_bytes("crossref", url).decode("utf-8"))
        records: list[PaperRecord] = []
        for item in data.get("message", {}).get("items", []):
            title_list = item.get("title") or []
            title = title_list[0] if title_list else ""
            authors = [
                Author(
                    full_name=f"{a.get('given', '')} {a.get('family', '')}".strip(),
                    first_name=a.get("given", ""),
                    last_name=a.get("family", ""),
                )
                for a in item.get("author", [])
            ]
            issued = item.get("issued", {}).get("date-parts", [[None]])
            year = issued[0][0] if issued and issued[0] else None
            venue_list = item.get("container-title") or []
            links = [lk.get("URL", "") for lk in item.get("link", []) if "pdf" in (lk.get("content-type") or "").lower()]
            rec = PaperRecord(
                title=title,
                authors=authors,
                year=int(year) if year else None,
                venue=venue_list[0] if venue_list else "",
                doi=item.get("DOI") or "",
                url=item.get("URL") or "",
                volume=str(item.get("volume", "")),
                issue=str(item.get("issue", "")),
                pages=str(item.get("page", "")),
                publisher=item.get("publisher") or "",
                abstract=re.sub(r"<[^>]+>", "", item.get("abstract") or "").strip(),
                citation_count=int(item.get("is-referenced-by-count") or 0),
                open_access_url=links[0] if links else "",
                pdf_url=links[0] if links else "",
            )
            rec.citation_key = generate_citation_key(rec)
            records.append(rec)
        return records

    def search_openalex(self, query: str, limit: int = 10) -> list[PaperRecord]:
        url = "https://api.openalex.org/works?" + urllib.parse.urlencode({"search": query, "per-page": limit})
        data = json.loads(self._fetch_bytes("openalex", url).decode("utf-8"))
        records: list[PaperRecord] = []
        for item in data.get("results", []):
            authors: list[Author] = []
            affs: list[str] = []
            for auth in item.get("authorships", []):
                disp = (auth.get("author") or {}).get("display_name", "")
                if disp:
                    authors.append(Author(full_name=disp))
                for inst in auth.get("institutions", []):
                    if inst.get("display_name"):
                        affs.append(inst["display_name"])
            primary_loc = item.get("primary_location") or {}
            source = primary_loc.get("source") or {}
            oa = item.get("open_access") or {}
            pdf_url = primary_loc.get("pdf_url") or oa.get("oa_url") or ""
            abstract = self._reconstruct_openalex_abstract(item.get("abstract_inverted_index") or {})
            rec = PaperRecord(
                title=item.get("title") or "",
                authors=authors,
                year=item.get("publication_year"),
                venue=source.get("display_name") or "",
                doi=item.get("doi") or "",
                url=item.get("id") or "",
                abstract=abstract,
                citation_count=int(item.get("cited_by_count") or 0),
                open_access_url=oa.get("oa_url") or "",
                pdf_url=pdf_url,
                affiliations=list(dict.fromkeys(affs)),
                retraction_status="retracted" if item.get("is_retracted") else "active",
            )
            rec.citation_key = generate_citation_key(rec)
            records.append(rec)
        return records

    @staticmethod
    def _reconstruct_openalex_abstract(inv_idx: dict[str, list[int]]) -> str:
        if not inv_idx:
            return ""
        max_pos = max(pos for positions in inv_idx.values() for pos in positions)
        words = [""] * (max_pos + 1)
        for word, positions in inv_idx.items():
            for pos in positions:
                words[pos] = word
        return " ".join(w for w in words if w).strip()

    def search_arxiv(self, query: str, limit: int = 10) -> list[PaperRecord]:
        url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(
            {"search_query": f"all:{query}", "start": 0, "max_results": limit}
        )
        xml_bytes = self._fetch_bytes("arxiv", url)
        root = ET.fromstring(xml_bytes)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        records: list[PaperRecord] = []
        for entry in root.findall("atom:entry", ns):
            title = re.sub(r"\s+", " ", (entry.findtext("atom:title", "", ns) or "")).strip()
            abstract = re.sub(r"\s+", " ", (entry.findtext("atom:summary", "", ns) or "")).strip()
            published = entry.findtext("atom:published", "", ns) or ""
            year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None
            authors = [
                Author(full_name=a.findtext("atom:name", "", ns).strip())
                for a in entry.findall("atom:author", ns)
                if a.findtext("atom:name", "", ns)
            ]
            entry_id = entry.findtext("atom:id", "", ns) or ""
            arxiv_m = re.search(r"(\d{4}\.\d{4,5}(?:v\d+)?)", entry_id)
            arxiv_id = arxiv_m.group(1) if arxiv_m else ""
            pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf" if arxiv_id else ""
            rec = PaperRecord(
                title=title,
                authors=authors,
                year=year,
                venue="arXiv preprint",
                entry_type="misc",
                arxiv_id=arxiv_id,
                url=entry_id,
                abstract=abstract,
                open_access_url=pdf_url,
                pdf_url=pdf_url,
            )
            rec.citation_key = generate_citation_key(rec)
            records.append(rec)
        return records

    def search_pubmed(self, query: str, limit: int = 10) -> list[PaperRecord]:
        esearch = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + urllib.parse.urlencode(
            {"db": "pubmed", "term": query, "retmax": limit, "retmode": "json"}
        )
        search_data = json.loads(self._fetch_bytes("pubmed", esearch).decode("utf-8"))
        id_list = search_data.get("esearchresult", {}).get("idlist", [])
        if not id_list:
            return []
        esummary = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?" + urllib.parse.urlencode(
            {"db": "pubmed", "id": ",".join(id_list), "retmode": "json"}
        )
        sum_data = json.loads(self._fetch_bytes("pubmed", esummary).decode("utf-8"))
        result_obj = sum_data.get("result", {})
        records: list[PaperRecord] = []
        for pmid in id_list:
            item = result_obj.get(pmid)
            if not isinstance(item, dict):
                continue
            authors = [Author(full_name=a.get("name", "")) for a in item.get("authors", []) if a.get("name")]
            pubdate = item.get("pubdate") or ""
            ym = re.search(r"\d{4}", pubdate)
            year = int(ym.group(0)) if ym else None
            doi = ""
            for aid in item.get("articleids", []):
                if aid.get("idtype") == "doi":
                    doi = aid.get("value", "")
                    break
            rec = PaperRecord(
                title=item.get("title") or "",
                authors=authors,
                year=year,
                venue=item.get("fulljournalname") or item.get("source") or "",
                doi=doi,
                url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                volume=str(item.get("volume", "")),
                issue=str(item.get("issue", "")),
                pages=str(item.get("pages", "")),
            )
            rec.citation_key = generate_citation_key(rec)
            records.append(rec)
        return records

    def search(
        self,
        query: str,
        sources: list[str] | None = None,
        limit_per_source: int = 5,
    ) -> list[PaperRecord]:
        """Search one or more academic APIs and merge results."""
        dispatch = {
            "semantic_scholar": self.search_semantic_scholar,
            "crossref": self.search_crossref,
            "openalex": self.search_openalex,
            "arxiv": self.search_arxiv,
            "pubmed": self.search_pubmed,
        }
        chosen = sources or ["semantic_scholar", "crossref", "openalex", "arxiv"]
        results: list[PaperRecord] = []
        for src in chosen:
            fn = dispatch.get(src.lower())
            if not fn:
                continue
            try:
                results.extend(fn(query, limit_per_source))
            except Exception:
                continue
        return results

    def detect_open_access_pdf(self, record: PaperRecord) -> str:
        """Determine the best available open-access PDF URL for a PaperRecord."""
        if record.pdf_url:
            return record.pdf_url
        if record.open_access_url and record.open_access_url.lower().endswith(".pdf"):
            return record.open_access_url
        if record.arxiv_id:
            clean_id = re.sub(r"v\d+$", "", record.arxiv_id)
            return f"https://arxiv.org/pdf/{clean_id}.pdf"
        if record.doi and self.privacy.is_provider_allowed("openalex"):
            try:
                url = f"https://api.openalex.org/works/https://doi.org/{urllib.parse.quote(record.doi)}"
                data = json.loads(self._fetch_bytes("openalex", url).decode("utf-8"))
                pdf_url = (data.get("primary_location") or {}).get("pdf_url") or (data.get("open_access") or {}).get("oa_url") or ""
                if pdf_url:
                    record.open_access_url = pdf_url
                    record.pdf_url = pdf_url
                    return pdf_url
            except Exception:
                pass
        return record.open_access_url or ""

    def download_full_text_pdf(self, record: PaperRecord, dest_dir: str | Path) -> Path | None:
        """Download an open-access PDF if available and attach source_path + file_hash."""
        if self.privacy.offline_only:
            return None
        pdf_url = self.detect_open_access_pdf(record)
        if not pdf_url:
            return None
        raw = self._http_get(pdf_url)
        if not raw.startswith(b"%PDF"):
            raise ValueError(f"Downloaded content from {pdf_url} is not a valid PDF")
        out_dir = Path(dest_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{record.citation_key or record.paper_id}.pdf"
        dest = out_dir / fname
        dest.write_bytes(raw)
        record.source_path = str(dest.resolve())
        record.file_hash = compute_file_hash(dest)
        return dest
