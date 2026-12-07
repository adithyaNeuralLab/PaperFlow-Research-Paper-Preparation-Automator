"""Test helpers for generating valid synthetic PDFs in pure Python."""

from __future__ import annotations

from pathlib import Path
import zlib


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def create_synthetic_pdf(
    path: Path,
    lines: list[str],
    title: str = "",
    author: str = "",
    subject: str = "",
    keywords: str = "",
    creation_date: str = "",
    compress: bool = True,
    xmp_doi: str = "",
) -> Path:
    """Create a valid minimal PDF file with Info dict, optional XMP, and text stream."""
    path.parent.mkdir(parents=True, exist_ok=True)

    stream_cmds = ["BT", "/F1 12 Tf", "72 720 Td", "14 TL"]
    for idx, line in enumerate(lines):
        escaped = _pdf_escape(line)
        if idx == 0:
            stream_cmds.append(f"({escaped}) Tj")
        else:
            stream_cmds.append(f"T* ({escaped}) Tj")
    stream_cmds.append("ET")
    stream_raw = "\n".join(stream_cmds).encode("latin-1", errors="replace")

    if compress:
        stream_body = zlib.compress(stream_raw)
        stream_dict = f"<< /Length {len(stream_body)} /Filter /FlateDecode >>"
    else:
        stream_body = stream_raw
        stream_dict = f"<< /Length {len(stream_body)} >>"

    info_parts = []
    if title:
        info_parts.append(f"/Title ({_pdf_escape(title)})")
    if author:
        info_parts.append(f"/Author ({_pdf_escape(author)})")
    if subject:
        info_parts.append(f"/Subject ({_pdf_escape(subject)})")
    if keywords:
        info_parts.append(f"/Keywords ({_pdf_escape(keywords)})")
    if creation_date:
        info_parts.append(f"/CreationDate ({_pdf_escape(creation_date)})")
    info_dict = "<< " + " ".join(info_parts) + " >>" if info_parts else "<< >>"

    objects: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>\nendobj\n",
        (
            f"4 0 obj\n{stream_dict}\nstream\n".encode("ascii")
            + stream_body
            + b"\nendstream\nendobj\n"
        ),
        f"5 0 obj\n{info_dict}\nendobj\n".encode("latin-1", errors="replace"),
    ]

    if xmp_doi:
        xmp_xml = (
            '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"'
            ' xmlns:prism="http://prismstandard.org/namespaces/basic/2.0/">'
            f"<rdf:Description><prism:doi>{xmp_doi}</prism:doi></rdf:Description>"
            "</rdf:RDF></x:xmpmeta>"
        ).encode("utf-8")
        objects.append(
            f"6 0 obj\n<< /Type /Metadata /Subtype /XML /Length {len(xmp_xml)} >>\nstream\n".encode("ascii")
            + xmp_xml
            + b"\nendstream\nendobj\n"
        )

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    buf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R /Info 5 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    path.write_bytes(bytes(buf))
    return path
