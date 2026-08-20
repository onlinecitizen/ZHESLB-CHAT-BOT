"""
Minimal multipart/form-data parser.
Written from scratch (no dependency on the deprecated stdlib `cgi` module,
and no third-party packages) so the whole app runs with zero `pip install`.
"""
from __future__ import annotations
from typing import Dict, List, Optional, Tuple


class UploadedFile:
    def __init__(self, field_name: str, filename: str, content_type: str, data: bytes):
        self.field_name = field_name
        self.filename = filename
        self.content_type = content_type
        self.data = data

    @property
    def size(self) -> int:
        return len(self.data)


class MultipartForm:
    def __init__(self):
        self.fields: Dict[str, str] = {}
        self.files: Dict[str, UploadedFile] = {}

    def get(self, key: str, default=None):
        return self.fields.get(key, default)


def _get_boundary(content_type: str) -> Optional[bytes]:
    parts = content_type.split(";")
    for p in parts:
        p = p.strip()
        if p.startswith("boundary="):
            b = p[len("boundary="):].strip()
            if b.startswith('"') and b.endswith('"'):
                b = b[1:-1]
            return b.encode("utf-8")
    return None


def _parse_content_disposition(header_value: str) -> Dict[str, str]:
    # header_value looks like: form-data; name="field"; filename="x.jpg"
    out = {}
    parts = header_value.split(";")
    for part in parts[1:]:
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            v = v.strip()
            if v.startswith('"') and v.endswith('"'):
                v = v[1:-1]
            out[k.strip()] = v
    return out


def parse_multipart(body: bytes, content_type: str) -> MultipartForm:
    form = MultipartForm()
    boundary = _get_boundary(content_type)
    if not boundary:
        return form

    delimiter = b"--" + boundary
    # Split the body on the delimiter; drop preamble/epilogue empties
    raw_parts = body.split(delimiter)
    for raw in raw_parts:
        if raw in (b"", b"--", b"--\r\n") or raw.startswith(b"--"):
            continue
        # Each part starts with \r\n then headers, blank line, then content, then \r\n
        chunk = raw
        if chunk.startswith(b"\r\n"):
            chunk = chunk[2:]
        if chunk.endswith(b"\r\n"):
            chunk = chunk[:-2]

        header_blob, _, content = chunk.partition(b"\r\n\r\n")
        if not _:
            continue
        headers_text = header_blob.decode("utf-8", errors="replace")
        headers: Dict[str, str] = {}
        for line in headers_text.split("\r\n"):
            if ":" in line:
                hk, hv = line.split(":", 1)
                headers[hk.strip().lower()] = hv.strip()

        disposition = headers.get("content-disposition", "")
        if "form-data" not in disposition:
            continue
        disp_params = _parse_content_disposition(disposition)
        name = disp_params.get("name")
        if not name:
            continue

        if "filename" in disp_params:
            filename = disp_params["filename"]
            ctype = headers.get("content-type", "application/octet-stream")
            if filename:
                form.files[name] = UploadedFile(name, filename, ctype, content)
        else:
            form.fields[name] = content.decode("utf-8", errors="replace")

    return form
