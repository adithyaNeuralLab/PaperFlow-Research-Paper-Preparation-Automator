"""Lightweight zero-dependency web dashboard for PaperFlow."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import base64
import json
import tempfile
from typing import TYPE_CHECKING, Any
import urllib.parse

from .citations import format_citation, to_bibtex
from .metadata import extract_metadata
from .reports import compute_dashboard_summary, render_interactive_html_report

if TYPE_CHECKING:
    from .library import PaperLibrary


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>PaperFlow Web Dashboard</title>
  <style>
    body { font-family: system-ui, sans-serif; margin: 0; background: #f8fafc; color: #0f172a; }
    header { background: #1e293b; color: #fff; padding: 14px 24px; display: flex; justify-content: space-between; align-items: center; }
    main { max-width: 1180px; margin: 20px auto; padding: 0 18px; }
    .tabs { display: flex; gap: 10px; margin-bottom: 16px; }
    .tab-btn { padding: 8px 14px; border: 1px solid #cbd5e1; border-radius: 6px; background: #fff; cursor: pointer; }
    .panel { background: #fff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 18px; margin-bottom: 18px; }
    .dropzone { border: 2px dashed #60a5fa; border-radius: 8px; padding: 20px; text-align: center; background: #eff6ff; cursor: pointer; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 10px; }
    th, td { border: 1px solid #e2e8f0; padding: 8px; text-align: left; }
    th { background: #f1f5f9; }
    button.primary { background: #2563eb; color: #fff; border: none; border-radius: 6px; padding: 8px 14px; cursor: pointer; }
    input, select, textarea { padding: 6px 8px; border: 1px solid #cbd5e1; border-radius: 4px; }
  </style>
</head>
<body>
  <header>
    <div><strong>PaperFlow</strong> — Research Paper Preparation Dashboard</div>
    <div>
      <button class="primary" onclick="downloadReport()">One-Click HTML Report</button>
      <button class="primary" onclick="downloadBib()">Export BibTeX</button>
    </div>
  </header>
  <main>
    <div class="panel">
      <div class="dropzone" id="dropzone">
        Drag &amp; drop a PDF here or <input type="file" id="pdfInput" accept=".pdf" />
      </div>
      <div id="uploadStatus" style="margin-top:8px;font-size:13px;"></div>
    </div>

    <div class="panel">
      <h3>Library Search &amp; Metadata</h3>
      <input type="search" id="searchBox" placeholder="Search title, author, topic, or citation key..." oninput="loadPapers()" style="width:360px" />
      <table>
        <thead><tr><th>Key</th><th>Title</th><th>Year</th><th>Venue</th><th>Status</th><th>Citation</th><th>Actions</th></tr></thead>
        <tbody id="papersBody"></tbody>
      </table>
    </div>

    <div class="panel">
      <h3>Edit Selected Paper Metadata</h3>
      <div id="editForm" style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
        <input type="hidden" id="editId" />
        <input type="text" id="editTitle" placeholder="Title" style="width:260px" />
        <input type="text" id="editTopic" placeholder="Topic" />
        <input type="text" id="editVenue" placeholder="Venue" />
        <select id="editStatus">
          <option value="unread">unread</option>
          <option value="skimming">skimming</option>
          <option value="reading">reading</option>
          <option value="annotated">annotated</option>
          <option value="synthesized">synthesized</option>
        </select>
        <button class="primary" onclick="savePaper()">Save Metadata</button>
      </div>
    </div>
  </main>
  <script>
    async function loadPapers() {
      const q = document.getElementById('searchBox').value;
      const resp = await fetch('/api/papers?q=' + encodeURIComponent(q));
      const data = await resp.json();
      const body = document.getElementById('papersBody');
      body.innerHTML = data.papers.map(p => `
        <tr>
          <td><code>${p.citation_key}</code></td>
          <td>${p.title}</td>
          <td>${p.year || '-'}</td>
          <td>${p.venue || '-'}</td>
          <td>${p.reading_status}</td>
          <td style="font-size:12px;">${p.apa || ''}</td>
          <td><button onclick='selectEdit(${JSON.stringify(p)})'>Edit</button></td>
        </tr>`).join('');
    }
    function selectEdit(p) {
      document.getElementById('editId').value = p.paper_id;
      document.getElementById('editTitle').value = p.title || '';
      document.getElementById('editTopic').value = p.topic || '';
      document.getElementById('editVenue').value = p.venue || '';
      document.getElementById('editStatus').value = p.reading_status || 'unread';
    }
    async function savePaper() {
      const id = document.getElementById('editId').value;
      if (!id) return;
      await fetch('/api/papers/' + encodeURIComponent(id), {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          title: document.getElementById('editTitle').value,
          topic: document.getElementById('editTopic').value,
          venue: document.getElementById('editVenue').value,
          reading_status: document.getElementById('editStatus').value
        })
      });
      loadPapers();
    }
    async function uploadFile(file) {
      const buf = await file.arrayBuffer();
      const b64 = btoa(String.fromCharCode(...new Uint8Array(buf)));
      const resp = await fetch('/api/upload', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({filename: file.name, content_b64: b64})
      });
      const res = await resp.json();
      document.getElementById('uploadStatus').textContent = 'Uploaded: ' + (res.title || res.error);
      loadPapers();
    }
    document.getElementById('pdfInput').addEventListener('change', e => {
      if (e.target.files[0]) uploadFile(e.target.files[0]);
    });
    const dz = document.getElementById('dropzone');
    dz.addEventListener('dragover', e => { e.preventDefault(); });
    dz.addEventListener('drop', e => { e.preventDefault(); if (e.dataTransfer.files[0]) uploadFile(e.dataTransfer.files[0]); });
    function downloadReport() { window.open('/api/report/html', '_blank'); }
    function downloadBib() { window.open('/api/citations/bibtex', '_blank'); }
    loadPapers();
  </script>
</body>
</html>
"""


def create_web_handler(library: PaperLibrary) -> type[BaseHTTPRequestHandler]:
    """Create a request handler bound to a PaperLibrary instance."""

    class PaperFlowHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_text(self, status: int, content: str, content_type: str = "text/html; charset=utf-8") -> None:
            body = content.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/":
                self._send_text(200, DASHBOARD_HTML)
                return
            if parsed.path == "/api/dashboard":
                self._send_json(200, compute_dashboard_summary(library.papers, gaps=library.gaps, tracker=library.project_tracker))
                return
            if parsed.path == "/api/papers":
                qs = urllib.parse.parse_qs(parsed.query)
                q = (qs.get("q") or [""])[0].lower().strip()
                style = (qs.get("style") or ["apa"])[0]
                matched = []
                for p in library.papers:
                    hay = f"{p.citation_key} {p.title} {p.topic} {p.venue} {' '.join(a.full_name for a in p.authors)}".lower()
                    if not q or q in hay:
                        d = p.to_dict(include_full_text=False)
                        d["apa"] = format_citation(p, style=style)
                        matched.append(d)
                self._send_json(200, {"papers": matched, "count": len(matched)})
                return
            if parsed.path == "/api/gaps":
                self._send_json(200, {"gaps": [g.to_dict() for g in library.gaps]})
                return
            if parsed.path == "/api/citations/bibtex":
                self._send_text(200, to_bibtex(library.papers), content_type="text/plain; charset=utf-8")
                return
            if parsed.path == "/api/report/html":
                html_doc = render_interactive_html_report(library.papers, gaps=library.gaps, tracker=library.project_tracker)
                self._send_text(200, html_doc, content_type="text/html; charset=utf-8")
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw_body.decode("utf-8"))
            except Exception:
                self._send_json(400, {"error": "Invalid JSON"})
                return

            if parsed.path == "/api/upload":
                filename = Path(data.get("filename", "upload.pdf")).name
                b64 = data.get("content_b64", "")
                if not b64:
                    self._send_json(400, {"error": "Missing content_b64"})
                    return
                with tempfile.TemporaryDirectory() as tmp:
                    tmp_pdf = Path(tmp) / filename
                    tmp_pdf.write_bytes(base64.b64decode(b64))
                    rec = extract_metadata(tmp_pdf)
                    library.add_paper(rec)
                    library.save()
                self._send_json(201, rec.to_dict(include_full_text=False))
                return

            if parsed.path.startswith("/api/papers/"):
                pid = urllib.parse.unquote(parsed.path[len("/api/papers/") :])
                rec = library.get_paper(pid)
                if not rec:
                    self._send_json(404, {"error": f"Paper '{pid}' not found"})
                    return
                for field_name in ("title", "topic", "venue", "reading_status", "notes", "methodology"):
                    if field_name in data:
                        setattr(rec, field_name, data[field_name])
                if "year" in data and data["year"] is not None:
                    rec.year = int(data["year"])
                library.save()
                self._send_json(200, rec.to_dict(include_full_text=False))
                return

            self._send_json(404, {"error": "Not found"})

    return PaperFlowHandler


class PaperFlowWebServer:
    """Manage a lightweight background or blocking PaperFlow web dashboard server."""

    def __init__(self, library: PaperLibrary, host: str = "127.0.0.1", port: int = 8765) -> None:
        self.library = library
        self.host = host
        self.port = port
        handler_cls = create_web_handler(library)
        self.httpd = ThreadingHTTPServer((host, port), handler_cls)
        self.actual_port = self.httpd.server_address[1]

    def serve_forever(self) -> None:
        self.httpd.serve_forever()

    def shutdown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
