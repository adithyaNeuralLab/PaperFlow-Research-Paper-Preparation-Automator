"""Pure-Python PDF reader with optional pypdf/PyMuPDF acceleration."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import hashlib
import re
import xml.etree.ElementTree as ET
import zlib


@dataclass
class RawPDFContent:
    """Raw extracted info dictionary, XMP fields, text, and hash from a PDF."""

    path: str
    file_hash: str
    info: dict[str, str] = field(default_factory=dict)
    xmp: dict[str, str] = field(default_factory=dict)
    text: str = ""
    page_count: int = 0


def compute_file_hash(path: Path) -> str:
    """Compute SHA-256 hex digest for a file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _decode_pdf_bytes(raw: bytes) -> str:
    """Decode PDF string bytes (UTF-16BE/LE BOM or Latin-1/PDFDocEncoding)."""
    if not raw:
        return ""
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace").strip("\x00")
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le", errors="replace").strip("\x00")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def _parse_pdf_literal(data: bytes, start: int) -> tuple[str, int]:
    """Parse a PDF literal string starting at '(' and return (text, next_index)."""
    if start >= len(data) or data[start : start + 1] != b"(":
        return "", start
    depth = 1
    i = start + 1
    out = bytearray()
    n = len(data)
    while i < n and depth > 0:
        ch = data[i]
        if ch == ord("\\"):
            i += 1
            if i >= n:
                break
            esc = data[i]
            if esc == ord("n"):
                out.append(ord("\n"))
            elif esc == ord("r"):
                out.append(ord("\r"))
            elif esc == ord("t"):
                out.append(ord("\t"))
            elif esc == ord("b"):
                out.append(ord("\b"))
            elif esc == ord("f"):
                out.append(ord("\f"))
            elif esc in (ord("("), ord(")"), ord("\\")):
                out.append(esc)
            elif esc in (ord("\r"), ord("\n")):
                if esc == ord("\r") and i + 1 < n and data[i + 1] == ord("\n"):
                    i += 1
            elif ord("0") <= esc <= ord("7"):
                oct_digits = bytes([esc])
                for _ in range(2):
                    if i + 1 < n and ord("0") <= data[i + 1] <= ord("7"):
                        i += 1
                        oct_digits += bytes([data[i]])
                    else:
                        break
                out.append(int(oct_digits, 8) & 0xFF)
            else:
                out.append(esc)
        elif ch == ord("("):
            depth += 1
            out.append(ch)
        elif ch == ord(")"):
            depth -= 1
            if depth > 0:
                out.append(ch)
        else:
            out.append(ch)
        i += 1
    return _decode_pdf_bytes(bytes(out)), i


def _parse_pdf_hex(data: bytes, start: int) -> tuple[str, int]:
    """Parse a PDF hex string '<...>' and return (text, next_index)."""
    end = data.find(b">", start + 1)
    if end == -1:
        return "", len(data)
    hex_body = re.sub(rb"\s+", b"", data[start + 1 : end])
    if len(hex_body) % 2 == 1:
        hex_body += b"0"
    try:
        raw = bytes.fromhex(hex_body.decode("ascii"))
    except ValueError:
        return "", end + 1
    return _decode_pdf_bytes(raw), end + 1


def _extract_info_dict(raw_bytes: bytes) -> dict[str, str]:
    """Extract PDF Info dictionary entries from raw PDF bytes."""
    info: dict[str, str] = {}
    # Find referenced /Info obj_num gen_num R if present
    target_region = raw_bytes
    info_ref = re.search(rb"/Info\s+(\d+)\s+(\d+)\s+R", raw_bytes)
    if info_ref:
        obj_num, gen_num = info_ref.group(1), info_ref.group(2)
        obj_match = re.search(
            rb"(?m)\b" + obj_num + rb"\s+" + gen_num + rb"\s+obj\b(.*?)endobj",
            raw_bytes,
            re.DOTALL,
        )
        if obj_match:
            target_region = obj_match.group(1)

    keys = (b"Title", b"Author", b"Subject", b"Keywords", b"Creator", b"Producer", b"CreationDate", b"ModDate")
    for key in keys:
        pattern = rb"/" + key + rb"\s*([(<])"
        m = re.search(pattern, target_region)
        if not m:
            continue
        delim_idx = m.start(1)
        if target_region[delim_idx : delim_idx + 1] == b"(":
            val, _ = _parse_pdf_literal(target_region, delim_idx)
        else:
            if target_region[delim_idx : delim_idx + 2] == b"<<":
                continue
            val, _ = _parse_pdf_hex(target_region, delim_idx)
        val = val.strip()
        if val:
            info[key.decode("ascii")] = val
    return info


def _extract_xmp(raw_bytes: bytes) -> dict[str, str]:
    """Extract common Dublin Core / XMP / PRISM fields from embedded XMP packet."""
    m = re.search(rb"<x:xmpmeta\b.*?</x:xmpmeta>|<rdf:RDF\b.*?</rdf:RDF>", raw_bytes, re.DOTALL)
    if not m:
        return {}
    xml_text = m.group(0).decode("utf-8", errors="replace")
    xmp: dict[str, str] = {}
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return xmp

    def local_name(tag: str) -> str:
        return tag.split("}", 1)[-1] if "}" in tag else tag

    for elem in root.iter():
        lname = local_name(elem.tag)
        if lname == "title":
            texts = [t.strip() for t in elem.itertext() if t.strip()]
            if texts:
                xmp["title"] = " ".join(texts)
        elif lname == "creator":
            items = [
                "".join(li.itertext()).strip()
                for li in elem.iter()
                if local_name(li.tag) == "li" and "".join(li.itertext()).strip()
            ]
            if items:
                xmp["author"] = "; ".join(items)
        elif lname == "description":
            texts = [t.strip() for t in elem.itertext() if t.strip()]
            if texts:
                xmp["description"] = " ".join(texts)
        elif lname == "doi":
            if elem.text and elem.text.strip():
                xmp["doi"] = elem.text.strip()
        elif lname in ("Keywords", "keywords"):
            if elem.text and elem.text.strip():
                xmp["keywords"] = elem.text.strip()
        elif lname in ("CreateDate", "Date"):
            if elem.text and elem.text.strip():
                xmp["date"] = elem.text.strip()
    return xmp


def _extract_text_from_content_stream(stream_bytes: bytes) -> str:
    """Parse PDF content stream text operators (Tj, TJ, ', \") inside BT..ET blocks."""
    try:
        text_data = stream_bytes.decode("latin-1")
    except Exception:
        return ""

    # Quick heuristic: only parse streams that look like PDF text streams
    if "BT" not in text_data and "Tj" not in text_data and "TJ" not in text_data:
        return ""

    chunks: list[str] = []
    raw_b = stream_bytes
    # Scan for BT ... ET blocks, or scan full stream if BT/ET omitted in fragment
    bt_blocks = re.findall(rb"BT\b(.*?)\bET", raw_b, re.DOTALL)
    if not bt_blocks:
        bt_blocks = [raw_b]

    for block in bt_blocks:
        i = 0
        n = len(block)
        line_buf: list[str] = []
        while i < n:
            ch = block[i : i + 1]
            if ch == b"(":
                lit, next_i = _parse_pdf_literal(block, i)
                # Look ahead for Tj, ', or "
                tail = block[next_i : next_i + 12].lstrip()
                if tail.startswith((b"Tj", b"'", b'"')):
                    line_buf.append(lit)
                    if tail.startswith((b"'", b'"')):
                        line_buf.append("\n")
                else:
                    line_buf.append(lit)
                i = next_i
            elif ch == b"<" and block[i : i + 2] != b"<<":
                hx, next_i = _parse_pdf_hex(block, i)
                line_buf.append(hx)
                i = next_i
            elif ch == b"[":
                # Array for TJ operator
                j = i + 1
                arr_parts: list[str] = []
                while j < n and block[j : j + 1] != b"]":
                    if block[j : j + 1] == b"(":
                        lit, j = _parse_pdf_literal(block, j)
                        arr_parts.append(lit)
                    elif block[j : j + 1] == b"<" and block[j : j + 2] != b"<<":
                        hx, j = _parse_pdf_hex(block, j)
                        arr_parts.append(hx)
                    elif block[j : j + 1] in b"-0123456789":
                        num_m = re.match(rb"-?\d+(?:\.\d+)?", block[j:])
                        if num_m:
                            val = float(num_m.group(0))
                            if val < -180:
                                arr_parts.append(" ")
                            j += len(num_m.group(0))
                        else:
                            j += 1
                    else:
                        j += 1
                tail = block[j + 1 : j + 12].lstrip()
                if tail.startswith(b"TJ"):
                    line_buf.append("".join(arr_parts))
                i = j + 1
            elif block[i : i + 2] in (b"T*", b"Td", b"TD", b"Tm"):
                # Line positioning operator: insert newline if preceded by whitespace/delimiter
                prev = block[i - 1 : i] if i > 0 else b" "
                nxt = block[i + 2 : i + 3]
                if prev in b" \r\n\t0123456789" and nxt in b" \r\n\t":
                    if line_buf and not line_buf[-1].endswith("\n"):
                        line_buf.append("\n")
                i += 2
            else:
                i += 1
        joined = "".join(line_buf).strip()
        if joined:
            chunks.append(joined)
    return "\n".join(chunks)


def _builtin_extract(path: Path) -> RawPDFContent:
    """Extract PDF metadata and text using pure Python."""
    raw_bytes = path.read_bytes()
    file_hash = hashlib.sha256(raw_bytes).hexdigest()
    info = _extract_info_dict(raw_bytes)
    xmp = _extract_xmp(raw_bytes)

    page_matches = re.findall(rb"/Type\s*/Page\b(?!s)", raw_bytes)
    page_count = len(page_matches)

    text_segments: list[str] = []
    # Find object dictionaries + streams
    stream_pattern = re.compile(rb"(<<.*?>>)?\s*stream\r?\n(.*?)\r?\nendstream", re.DOTALL)
    for m in stream_pattern.finditer(raw_bytes):
        dict_bytes = m.group(1) or b""
        stream_data = m.group(2)
        if b"/Subtype /Image" in dict_bytes or b"/Subtype/Image" in dict_bytes:
            continue
        if b"/FlateDecode" in dict_bytes:
            try:
                stream_data = zlib.decompress(stream_data)
            except zlib.error:
                continue
        extracted = _extract_text_from_content_stream(stream_data)
        if extracted:
            text_segments.append(extracted)

    full_text = "\n".join(text_segments)
    full_text = re.sub(r"[ \t]+\n", "\n", full_text)
    full_text = re.sub(r"\n{3,}", "\n\n", full_text).strip()

    return RawPDFContent(
        path=str(path),
        file_hash=file_hash,
        info=info,
        xmp=xmp,
        text=full_text,
        page_count=page_count,
    )


def read_pdf(path: str | Path) -> RawPDFContent:
    """Read a PDF file and return its raw metadata, text, page count, and SHA-256 hash.

    Uses pypdf if installed for enhanced font-encoding decoding, while enriching with
    our built-in XMP/Info extractor and falling back seamlessly to pure Python.
    """
    pdf_path = Path(path)
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF file not found: {pdf_path}")

    builtin = _builtin_extract(pdf_path)

    # Optional pypdf enhancement when available
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(pdf_path))
        if reader.metadata:
            for key in ("title", "author", "subject", "creator", "producer"):
                val = getattr(reader.metadata, key, None)
                if val and key.capitalize() not in builtin.info:
                    builtin.info[key.capitalize()] = str(val).strip()
        pages_text = []
        for page in reader.pages:
            txt = page.extract_text() or ""
            if txt.strip():
                pages_text.append(txt.strip())
        if pages_text:
            builtin.text = "\n\n".join(pages_text)
        builtin.page_count = len(reader.pages)
    except Exception:
        pass

    return builtin
