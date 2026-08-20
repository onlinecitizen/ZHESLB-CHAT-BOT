#!/usr/bin/env python3
"""
ZAN AI — ZHELBU Student Assistant
Run: python3 app.py  (then open http://localhost:8000)

Zero-dependency web server: uses only the Python standard library for HTTP,
so there is nothing to `pip install` just to click around the demo.
Real OCR (pytesseract + Pillow [+ pdf2image for PDFs]) is optional — the
app runs and the chat/dashboard flow works without it, it will just flag
every document for manual review until the OCR libraries + Tesseract
binary are installed (see README.md).
"""
from __future__ import annotations

import json
import logging
import mimetypes
import socketserver
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from backend import database as db
from backend import api
from backend.multipart import parse_multipart

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("zanai.server")

ROOT = Path(__file__).resolve().parent
FRONTEND_DIR = ROOT / "frontend"
HOST = "0.0.0.0"
PORT = 8000


class Handler(BaseHTTPRequestHandler):
    server_version = "ZANAI/1.0"

    def log_message(self, fmt, *args):  # quieter default logging
        logger.info("%s - %s", self.address_string(), fmt % args)

    # ---------------------------------------------------------- helpers

    def _send_json(self, status: int, payload: dict):
        body = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, status: int = 200):
        if not path.exists() or not path.is_file():
            self._send_json(404, {"error": "not found"})
            return
        ctype, _ = mimetypes.guess_type(str(path))
        data = path.read_bytes()
        self.send_response(status)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(length) if length else b""

    def _read_json(self) -> dict:
        raw = self._read_body()
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    # ------------------------------------------------------------ verbs

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        try:
            if path == "/api/session":
                session_id = qs.get("session_id", [None])[0]
                status, payload = api.get_or_create_session(session_id)
                self._send_json(status, payload)
                return
            if path == "/api/history":
                session_id = qs.get("session_id", [None])[0]
                if not session_id:
                    self._send_json(400, {"error": "session_id required"})
                    return
                status, payload = api.get_history(session_id)
                self._send_json(status, payload)
                return
            if path == "/api/health":
                self._send_json(200, {"status": "ok"})
                return
        except Exception:
            logger.exception("Error handling GET %s", path)
            self._send_json(500, {"error": "internal error"})
            return

        # Static frontend
        self._serve_static(path)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/message":
                body = self._read_json()
                status, payload = api.post_message(body)
                self._send_json(status, payload)
                return
            if path == "/api/upload":
                content_type = self.headers.get("Content-Type", "")
                raw = self._read_body()
                form = parse_multipart(raw, content_type)
                status, payload = api.post_upload(form)
                self._send_json(status, payload)
                return
        except Exception:
            logger.exception("Error handling POST %s", path)
            self._send_json(500, {"error": "internal error"})
            return

        self._send_json(404, {"error": "not found"})

    # ------------------------------------------------------------ static

    def _serve_static(self, path: str):
        if path == "/" or path == "":
            path = "/index.html"
        safe_path = path.lstrip("/")
        target = (FRONTEND_DIR / safe_path).resolve()
        if FRONTEND_DIR not in target.parents and target != FRONTEND_DIR:
            self._send_json(403, {"error": "forbidden"})
            return
        self._send_file(target)


class ThreadingHTTPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    db.init_db()
    with ThreadingHTTPServer((HOST, PORT), Handler) as httpd:
        logger.info("ZAN AI running → http://localhost:%d", PORT)
        logger.info("Database: %s", db.DB_PATH)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            logger.info("Shutting down.")


if __name__ == "__main__":
    main()
