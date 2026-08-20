"""
Database layer for ZAN AI — ZHELBU Student Assistant.

Uses SQLite (stdlib `sqlite3`) so the MVP runs with zero setup.
Schema mirrors the plan in ZAN_AI_Implementation_Plan.md:
  Applicant, Document, ApplicationSession

To move to PostgreSQL for real production scale later, keep this module's
function signatures the same and swap the implementation for SQLAlchemy +
psycopg2 — the rest of the app (conversation.py, api.py) only calls these
functions and never touches SQL directly.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "zanai.db"
UPLOADS_DIR = Path(__file__).resolve().parent.parent / "data" / "uploads"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS applicants (
    id TEXT PRIMARY KEY,
    name TEXT,
    nida TEXT,
    index_no TEXT,
    program TEXT,
    contact TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    applicant_id TEXT NOT NULL,
    doc_type TEXT,
    status TEXT NOT NULL DEFAULT 'PENDING',
    file_ref TEXT,
    validation_notes TEXT,
    uploaded_at TEXT NOT NULL,
    FOREIGN KEY (applicant_id) REFERENCES applicants(id)
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    applicant_id TEXT NOT NULL,
    lang TEXT NOT NULL DEFAULT 'en',
    current_step TEXT NOT NULL DEFAULT 'LANG_SELECT',
    state_data TEXT NOT NULL DEFAULT '{}',
    completion_pct INTEGER NOT NULL DEFAULT 0,
    personal_status TEXT NOT NULL DEFAULT 'PENDING',
    certificate_status TEXT NOT NULL DEFAULT 'PENDING',
    last_active_at TEXT NOT NULL,
    FOREIGN KEY (applicant_id) REFERENCES applicants(id)
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    sender TEXT NOT NULL,
    text TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'text',
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);
"""


def get_conn() -> sqlite3.Connection:
    if not hasattr(_local, "conn"):
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        _local.conn = conn
    return _local.conn


_init_lock = threading.Lock()
_initialized = False


def init_db():
    global _initialized
    with _init_lock:
        if _initialized:
            return
        conn = get_conn()
        conn.executescript(SCHEMA)
        conn.commit()
        _initialized = True


def now() -> str:
    return datetime.utcnow().isoformat()


def new_id() -> str:
    return uuid.uuid4().hex


@contextmanager
def tx():
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


# ---------------------------------------------------------------- Applicant

def create_applicant() -> str:
    aid = new_id()
    with tx() as conn:
        conn.execute(
            "INSERT INTO applicants (id, created_at) VALUES (?, ?)",
            (aid, now()),
        )
    return aid


def update_applicant(applicant_id: str, **fields):
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    vals = list(fields.values()) + [applicant_id]
    with tx() as conn:
        conn.execute(f"UPDATE applicants SET {cols} WHERE id = ?", vals)


def get_applicant(applicant_id: str) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    row = conn.execute("SELECT * FROM applicants WHERE id = ?", (applicant_id,)).fetchone()
    return dict(row) if row else None


# ------------------------------------------------------------------ Session

def create_session(applicant_id: str) -> str:
    sid = new_id()
    with tx() as conn:
        conn.execute(
            "INSERT INTO sessions (id, applicant_id, last_active_at) VALUES (?, ?, ?)",
            (sid, applicant_id, now()),
        )
    return sid


def get_session(session_id: str) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["state_data"] = json.loads(d.get("state_data") or "{}")
    return d


def update_session(session_id: str, **fields):
    if "state_data" in fields and isinstance(fields["state_data"], dict):
        fields["state_data"] = json.dumps(fields["state_data"])
    fields["last_active_at"] = now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    vals = list(fields.values()) + [session_id]
    with tx() as conn:
        conn.execute(f"UPDATE sessions SET {cols} WHERE id = ?", vals)


# ----------------------------------------------------------------- Document

def create_document(applicant_id: str, doc_type: Optional[str], status: str,
                     file_ref: Optional[str], validation_notes: Optional[str]) -> str:
    did = new_id()
    with tx() as conn:
        conn.execute(
            """INSERT INTO documents
               (id, applicant_id, doc_type, status, file_ref, validation_notes, uploaded_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (did, applicant_id, doc_type, status, file_ref, validation_notes, now()),
        )
    return did


def latest_document_for(applicant_id: str) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM documents WHERE applicant_id = ? ORDER BY uploaded_at DESC LIMIT 1",
        (applicant_id,),
    ).fetchone()
    return dict(row) if row else None


def documents_for(applicant_id: str) -> List[Dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM documents WHERE applicant_id = ? ORDER BY uploaded_at ASC",
        (applicant_id,),
    ).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------ Message

def add_message(session_id: str, sender: str, text: str, kind: str = "text") -> str:
    mid = new_id()
    with tx() as conn:
        conn.execute(
            "INSERT INTO messages (id, session_id, sender, text, kind, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (mid, session_id, sender, text, kind, now()),
        )
    return mid


def messages_for(session_id: str) -> List[Dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM messages WHERE session_id = ? ORDER BY created_at ASC",
        (session_id,),
    ).fetchall()
    return [dict(r) for r in rows]
