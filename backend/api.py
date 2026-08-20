"""
HTTP-transport-agnostic API handlers. app.py wires these to raw sockets;
keeping them separate means the server framework underneath (stdlib http.server
today) can be swapped for FastAPI later without rewriting business logic.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Dict, Tuple

from . import conversation as conv
from . import database as db
from . import ocr_service
from .multipart import MultipartForm

ApiResponse = Tuple[int, Dict[str, Any]]

MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf", ".webp"}


def _session_payload(session: Dict[str, Any], applicant: Dict[str, Any], replies=None) -> Dict[str, Any]:
    payload = {
        "session_id": session["id"],
        "dashboard": conv.dashboard_state(session, applicant),
    }
    if replies is not None:
        payload["replies"] = replies
    return payload


def get_or_create_session(session_id: str | None) -> ApiResponse:
    session, applicant, greeting = conv.start_or_resume_session(session_id)
    history_before = db.messages_for(session["id"])

    if not history_before:
        # Genuinely brand-new session: persist the welcome prompt so it's
        # part of the transcript on future loads, and hand it back as
        # "replies" so the frontend can play it with a typing effect.
        for g in greeting:
            db.add_message(session["id"], "bot", g)
        replies = greeting
    elif session["current_step"] != "LANG_SELECT":
        # Returning mid-flow: show a transient "welcome back" banner without
        # re-persisting it (the real transcript already has everything).
        replies = greeting
    else:
        # Reloaded before ever picking a language — the welcome prompt is
        # already the last line of history_before; don't repeat it.
        replies = []

    payload = _session_payload(session, applicant, replies=replies)
    payload["history"] = history_before
    return 200, payload


def post_message(body: Dict[str, Any]) -> ApiResponse:
    session_id = body.get("session_id")
    text = body.get("text", "")
    if not session_id:
        return 400, {"error": "session_id is required"}
    if not db.get_session(session_id):
        return 404, {"error": "session not found"}

    db.add_message(session_id, "user", text)
    try:
        result = conv.handle_text_message(session_id, text)
    except ValueError as e:
        return 404, {"error": str(e)}
    return 200, _session_payload(result.session, result.applicant, replies=result.reply_messages)


def post_upload(form: MultipartForm) -> ApiResponse:
    session_id = form.get("session_id")
    if not session_id:
        return 400, {"error": "session_id is required"}
    session = db.get_session(session_id)
    if not session:
        return 404, {"error": "session not found"}

    upload = form.files.get("file")
    if not upload:
        return 400, {"error": "file is required"}

    ext = Path(upload.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return 400, {"error": f"Unsupported file type '{ext}'. Use JPG, PNG, or PDF."}
    if upload.size > MAX_UPLOAD_BYTES:
        return 400, {"error": "File is too large (max 15MB)."}
    if upload.size == 0:
        return 400, {"error": "Uploaded file is empty."}

    db.add_message(session_id, "user", f"[Uploaded: {upload.filename}]", kind="file")

    # Persist the file (audit trail — plan requires a human-reviewable trail)
    safe_name = f"{uuid.uuid4().hex}{ext}"
    dest = db.UPLOADS_DIR / safe_name
    dest.write_bytes(upload.data)

    result = ocr_service.classify_document(upload.data, upload.filename)
    db.create_document(
        applicant_id=session["applicant_id"],
        doc_type=result.doc_type,
        status=result.status,
        file_ref=safe_name,
        validation_notes=result.reason_key,
    )

    turn = conv.handle_document_upload(session_id, result)
    payload = _session_payload(turn.session, turn.applicant, replies=turn.reply_messages)
    payload["validation"] = {
        "doc_type": result.doc_type,
        "status": result.status,
        "reason_key": result.reason_key,
        "issues": result.issues,
    }
    return 200, payload


def get_history(session_id: str) -> ApiResponse:
    session = db.get_session(session_id)
    if not session:
        return 404, {"error": "session not found"}
    applicant = db.get_applicant(session["applicant_id"])
    payload = _session_payload(session, applicant)
    payload["history"] = db.messages_for(session_id)
    return 200, payload
