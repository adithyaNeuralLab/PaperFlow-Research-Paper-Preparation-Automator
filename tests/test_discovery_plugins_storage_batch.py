"""Tests for academic discovery, plugin architecture, encrypted storage, backups, workspaces, and batching."""

from pathlib import Path
import json
import tempfile
import unittest

from paperflow.discovery import DiscoveryClient
from paperflow.library import PaperLibrary
from paperflow.models import Author, PaperRecord
from paperflow.pipeline_runner import (
    CheckpointManager,
    IncrementalIndex,
    Profiler,
    ResponseCache,
    batch_extract_pdfs,
)
from paperflow.plugins import PluginRegistry
from paperflow.storage import BackupManager, EncryptedProjectStore, PrivacyConfig, WorkspaceManager
from tests.helpers import create_synthetic_pdf


class TestDiscoveryPluginsStorageBatch(unittest.TestCase):
    def test_discovery_apis_and_open_access_download(self) -> None:
        s2_payload = {
            "data": [
                {
                    "title": "Semantic Paper One",
                    "abstract": "Abstract for paper one.",
                    "year": 2024,
                    "venue": "ICLR",
                    "authors": [{"name": "Alice Doe", "affiliations": ["MIT"]}],
                    "citationCount": 42,
                    "influentialCitationCount": 7,
                    "externalIds": {"DOI": "10.1000/s2.1", "ArXiv": "2401.00001"},
                    "openAccessPdf": {"url": "https://example.org/p1.pdf"},
                    "url": "https://semanticscholar.org/p1",
                }
            ]
        }
        cr_payload = {
            "message": {
                "items": [
                    {
                        "title": ["Crossref Paper Two"],
                        "author": [{"given": "Bob", "family": "Smith"}],
                        "issued": {"date-parts": [[2023]]},
                        "container-title": ["Nature"],
                        "DOI": "10.1000/cr.2",
                        "is-referenced-by-count": 15,
                    }
                ]
            }
        }
        oa_payload = {
            "results": [
                {
                    "title": "OpenAlex Paper Three",
                    "publication_year": 2022,
                    "doi": "https://doi.org/10.1000/oa.3",
                    "cited_by_count": 30,
                    "is_retracted": False,
                    "primary_location": {"source": {"display_name": "NeurIPS"}, "pdf_url": "https://example.org/oa3.pdf"},
                    "open_access": {"oa_url": "https://example.org/oa3.pdf"},
                    "authorships": [{"author": {"display_name": "Carol Lee"}, "institutions": [{"display_name": "Stanford"}]}],
                    "abstract_inverted_index": {"Sparse": [0], "models": [1], "scale": [2]},
                }
            ]
        }
        arxiv_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <id>http://arxiv.org/abs/2402.12345v1</id>
            <published>2024-02-10T00:00:00Z</published>
            <title>ArXiv Paper Four</title>
            <summary>Summary of arxiv paper four.</summary>
            <author><name>Dan Kim</name></author>
          </entry>
        </feed>"""
        pm_search = {"esearchresult": {"idlist": ["123456"]}}
        pm_sum = {
            "result": {
                "123456": {
                    "title": "PubMed Paper Five",
                    "pubdate": "2021 May",
                    "fulljournalname": "Lancet Digital Health",
                    "authors": [{"name": "Eva Chen"}],
                    "articleids": [{"idtype": "doi", "value": "10.1000/pm.5"}],
                }
            }
        }

        with tempfile.TemporaryDirectory() as tmp:
            sample_pdf = create_synthetic_pdf(Path(tmp) / "sample.pdf", ["PDF Content"])
            pdf_bytes = sample_pdf.read_bytes()

            def fake_http(url: str) -> bytes:
                if "semanticscholar.org" in url:
                    return json.dumps(s2_payload).encode("utf-8")
                if "crossref.org" in url:
                    return json.dumps(cr_payload).encode("utf-8")
                if "openalex.org" in url:
                    return json.dumps(oa_payload).encode("utf-8")
                if "arxiv.org/api" in url:
                    return arxiv_xml
                if "esearch.fcgi" in url:
                    return json.dumps(pm_search).encode("utf-8")
                if "esummary.fcgi" in url:
                    return json.dumps(pm_sum).encode("utf-8")
                if url.endswith(".pdf"):
                    return pdf_bytes
                raise ValueError(f"Unexpected URL: {url}")

            client = DiscoveryClient(http_get=fake_http, cache=ResponseCache(Path(tmp) / "cache"))
            found = client.search(
                "transformers",
                sources=["semantic_scholar", "crossref", "openalex", "arxiv", "pubmed"],
                limit_per_source=1,
            )
            self.assertEqual(len(found), 5)
            self.assertEqual(found[0].affiliations, ["MIT"])
            self.assertEqual(found[2].abstract, "Sparse models scale")
            self.assertEqual(found[3].arxiv_id, "2402.12345v1")
            self.assertEqual(found[4].doi, "10.1000/pm.5")

            downloaded = client.download_full_text_pdf(found[0], Path(tmp) / "downloads")
            self.assertIsNotNone(downloaded)
            self.assertTrue(downloaded.exists())
            self.assertTrue(found[0].file_hash)

            # Privacy offline check
            client.privacy.offline_only = True
            with self.assertRaises(PermissionError):
                client.search_crossref("test")

    def test_plugins_encrypted_storage_backups_and_workspaces(self) -> None:
        reg = PluginRegistry()
        reg.register("citation_formatter", "custom_tag", lambda r: f"[{r.citation_key}] {r.title}")
        self.assertIn("custom_tag", reg.list_plugins("citation_formatter")["citation_formatter"])
        fmt = reg.get("citation_formatter", "custom_tag")
        self.assertEqual(fmt(PaperRecord(citation_key="k1", title="T1")), "[k1] T1")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            enc_file = tmp_path / "secret.pflow.enc"
            lib = PaperLibrary(enc_file, passphrase="strong-passphrase-123")
            lib.add_paper(PaperRecord(title="Encrypted Paper", authors=[Author("Alice")], year=2025))
            lib.save()
            self.assertNotIn("Encrypted Paper", enc_file.read_text(encoding="utf-8"))

            reloaded = PaperLibrary(enc_file, passphrase="strong-passphrase-123")
            self.assertEqual(len(reloaded.papers), 1)
            self.assertEqual(reloaded.papers[0].title, "Encrypted Paper")

            with self.assertRaises(ValueError):
                EncryptedProjectStore.load_encrypted(enc_file, "wrong-passphrase")

            bm = BackupManager(tmp_path / "backups")
            b1 = bm.create_backup(enc_file)
            self.assertTrue(b1.exists())

            wm = WorkspaceManager(tmp_path / "ws.json")
            wm.register_workspace("study_a", enc_file)
            self.assertEqual(wm.switch_workspace("study_a"), enc_file.resolve())

            plain_proj = tmp_path / "plain.json"
            PaperLibrary(plain_proj).save()
            bundle = wm.export_bundle(plain_proj, tmp_path / "bundle.json", privacy=PrivacyConfig(redact_local_paths_on_export=True))
            self.assertTrue(bundle.exists())

    def test_parallel_batch_incremental_and_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pdfs = [
                create_synthetic_pdf(tmp_path / f"p{i}.pdf", [f"Title {i}", "Alice Smith", "2024"], title=f"Paper {i}")
                for i in range(4)
            ]
            idx = IncrementalIndex(tmp_path / "idx.json")
            ckpt = CheckpointManager(tmp_path / "ckpt.json")
            prof = Profiler()
            with prof.track("batch", item_count=len(pdfs)):
                recs, errs = batch_extract_pdfs(pdfs, max_workers=2, incremental_index=idx, checkpoint=ckpt)
            self.assertEqual(len(recs), 4)
            self.assertEqual(len(errs), 0)
            self.assertGreater(prof.summary()["total_ms"], 0)

            # Second run should skip unchanged files via incremental index
            recs2, _ = batch_extract_pdfs(pdfs, max_workers=2, incremental_index=idx)
            self.assertEqual(len(recs2), 0)


if __name__ == "__main__":
    unittest.main()
