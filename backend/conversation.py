"""
Conversation state machine for ZAN AI.

Per the implementation plan, the LLM/chat layer is deliberately a FIXED
STATE MACHINE, not free-form chat — predictable, auditable behaviour for a
government-facing demo. This module owns: what step the applicant is on,
what to say next in English or Swahili, and how a student's message moves
them to the next step.

Swap-in point for a real LLM later: replace `_free_text_ack()` with a call
to Claude/GPT that paraphrases these same fixed prompts — never let the
model decide *what* is asked or *what* counts as valid, only *how* it's
worded.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from . import database as db
from .ocr_service import ValidationResult

STEPS = [
    "LANG_SELECT",
    "GREETING",
    "ASK_NAME",
    "ASK_NIDA",
    "ASK_INDEX_NO",
    "ASK_PROGRAM",
    "ASK_CONTACT",
    "ASK_DOCUMENT",
    "DOCUMENT_ACTION_REQUIRED",
    "REVIEW",
    "COMPLETE",
]

# --------------------------------------------------------------- Prompts

T = {
    "en": {
        "welcome": "Karibu! Welcome to the ZHELBU Application Assistant. Would you like to continue in English or Kiswahili?",
        "greeting": "Hello{name_suffix}! I'm ZAN AI. I'll help you complete your ZHELBU loan/grant application step by step. It only takes a few minutes. Let's start with your personal details — what is your full name?",
        "ask_nida": "Thanks, {name}. What is your NIDA number? (20-digit national ID number)",
        "nida_invalid": "That doesn't look like a valid NIDA number — it should be digits only, around 20 characters. Please re-enter it.",
        "ask_index_no": "Got it. What is your Form IV examination index number? (e.g. S1234/0001/2025)",
        "index_invalid": "That index number format doesn't look right. It usually looks like S1234/0001/2025. Please try again.",
        "ask_program": "Which university program are you applying for?",
        "ask_contact": "Last personal detail — what's the best phone number to reach you on?",
        "contact_invalid": "That doesn't look like a valid phone number. Please enter a number like 0777xxxxxx.",
        "personal_done": "Perfect — your personal details are verified. Now let's handle your documents.",
        "ask_document": "Please upload your **original Form IV (NECTA) Certificate** — a clear photo or scan, or a PDF.",
        "processing": "Got it, checking your document now...",
        "reupload": "Please upload the correct document to continue.",
        "review_intro": "Great news — everything checks out! Here's a summary before you submit:",
        "review_line": "• Name: {name}\n• NIDA: {nida}\n• Index No: {index_no}\n• Program: {program}\n• Contact: {contact}\n• Certificate: VERIFIED ✅",
        "complete": "Your application is complete and ready for ZHELBU review. You can close this window any time — we'll remember exactly where you left off if you come back. Asante!",
        "resume": "Welcome back, {name}! We stopped at **{step_label}**. Ready to continue?",
        "fallback": "Sorry, I didn't quite catch that. Could you rephrase?",
        "lang_set": "Great, we'll continue in English.",
        "reasons": {
            "WRONG_DOCUMENT_RESULT_SLIP": "ACTION REQUIRED: I noticed this document looks like a **Result Slip**, but ZHELBU requires the official **NECTA Form IV Certificate**. Please scan and upload the original certificate so we can lock this section.",
            "LOW_QUALITY_SCAN": "ACTION REQUIRED: This looks like the right document, but the image is blurry or too small to verify the official seal clearly. Please re-upload a clearer, well-lit copy.",
            "UNRECOGNISED_DOCUMENT": "ACTION REQUIRED: I couldn't recognise this as a Form IV Certificate. Please double-check the file and upload the correct document.",
            "UNREADABLE_FILE": "ACTION REQUIRED: I couldn't open that file. Please upload a JPG, PNG, or PDF of your certificate.",
            "OCR_UNAVAILABLE": "Our document scanner is temporarily unavailable. Please try again shortly, or a ZHELBU officer will review this manually.",
        },
        "step_labels": {
            "ASK_NAME": "Personal Details",
            "ASK_NIDA": "Personal Details",
            "ASK_INDEX_NO": "Personal Details",
            "ASK_PROGRAM": "Personal Details",
            "ASK_CONTACT": "Personal Details",
            "ASK_DOCUMENT": "Document Upload",
            "DOCUMENT_ACTION_REQUIRED": "Document Upload",
            "REVIEW": "Final Review",
            "COMPLETE": "Complete",
        },
    },
    "sw": {
        "welcome": "Karibu ZAN AI, msaidizi wa maombi wa ZHELBU! Je, uendelee kwa Kiingereza au Kiswahili?",
        "greeting": "Habari{name_suffix}! Mimi ni ZAN AI. Nitakusaidia kukamilisha ombi lako la mkopo/ruzuku la ZHELBU hatua kwa hatua. Tuanze na taarifa zako binafsi — jina lako kamili ni nani?",
        "ask_nida": "Asante, {name}. Namba yako ya NIDA ni ipi? (namba za tarakimu 20)",
        "nida_invalid": "Hiyo haionekani kama namba sahihi ya NIDA — inapaswa kuwa tarakimu pekee, karibu herufi 20. Tafadhali jaribu tena.",
        "ask_index_no": "Sawa. Namba yako ya mtihani wa Kidato cha Nne ni ipi? (mfano S1234/0001/2025)",
        "index_invalid": "Muundo huo wa namba hauonekani sahihi. Kwa kawaida huwa kama S1234/0001/2025. Tafadhali jaribu tena.",
        "ask_program": "Unaomba kusoma kozi gani chuoni?",
        "ask_contact": "Taarifa ya mwisho binafsi — namba yako ya simu ni ipi?",
        "contact_invalid": "Hiyo haionekani kama namba sahihi ya simu. Tafadhali andika kama 0777xxxxxx.",
        "personal_done": "Vizuri — taarifa zako binafsi zimethibitishwa. Sasa tushughulikie hati zako.",
        "ask_document": "Tafadhali pakia **Cheti chako halisi cha Kidato cha Nne (NECTA)** — picha au PDF iliyo wazi.",
        "processing": "Sawa, ninakagua hati yako sasa...",
        "reupload": "Tafadhali pakia hati sahihi ili kuendelea.",
        "review_intro": "Habari njema — kila kitu ni sawa! Hii ni muhtasari kabla ya kuwasilisha:",
        "review_line": "• Jina: {name}\n• NIDA: {nida}\n• Namba ya Mtihani: {index_no}\n• Kozi: {program}\n• Simu: {contact}\n• Cheti: KIMETHIBITISHWA ✅",
        "complete": "Ombi lako limekamilika na liko tayari kwa ukaguzi wa ZHELBU. Unaweza kufunga dirisha hili wakati wowote — tutakumbuka ulipoishia ukirudi. Asante!",
        "resume": "Karibu tena, {name}! Tulisimama katika **{step_label}**. Uko tayari kuendelea?",
        "fallback": "Samahani, sijaelewa vizuri. Unaweza kuelezea tena?",
        "lang_set": "Vizuri, tutaendelea kwa Kiswahili.",
        "reasons": {
            "WRONG_DOCUMENT_RESULT_SLIP": "HATUA INAHITAJIKA: Hati hii inaonekana kama **Matokeo (Result Slip)**, lakini ZHELBU inahitaji **Cheti halisi cha NECTA cha Kidato cha Nne**. Tafadhali pakia cheti halisi.",
            "LOW_QUALITY_SCAN": "HATUA INAHITAJIKA: Hii inaonekana ni hati sahihi, lakini picha haiko wazi au ni ndogo mno kuthibitisha muhuri rasmi. Tafadhali pakia picha iliyo wazi zaidi.",
            "UNRECOGNISED_DOCUMENT": "HATUA INAHITAJIKA: Sikuweza kutambua hati hii kama Cheti cha Kidato cha Nne. Tafadhali angalia faili na upakie hati sahihi.",
            "UNREADABLE_FILE": "HATUA INAHITAJIKA: Sikuweza kufungua faili hilo. Tafadhali pakia JPG, PNG, au PDF ya cheti chako.",
            "OCR_UNAVAILABLE": "Kikagua hati chetu hakipatikani kwa sasa. Tafadhali jaribu tena baadaye, au afisa wa ZHELBU atakagua kwa mkono.",
        },
        "step_labels": {
            "ASK_NAME": "Taarifa Binafsi",
            "ASK_NIDA": "Taarifa Binafsi",
            "ASK_INDEX_NO": "Taarifa Binafsi",
            "ASK_PROGRAM": "Taarifa Binafsi",
            "ASK_CONTACT": "Taarifa Binafsi",
            "ASK_DOCUMENT": "Kupakia Hati",
            "DOCUMENT_ACTION_REQUIRED": "Kupakia Hati",
            "REVIEW": "Ukaguzi wa Mwisho",
            "COMPLETE": "Imekamilika",
        },
    },
}

STEP_WEIGHT = 100 / 6  # 5 personal-detail fields + 1 document = 6 units


def _t(lang: str, key: str) -> str:
    return T.get(lang, T["en"]).get(key, T["en"].get(key, ""))


def _validate_nida(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    return 12 <= len(digits) <= 22


def _validate_index_no(value: str) -> bool:
    return bool(re.search(r"[A-Za-z]?\d{2,6}\s*/\s*\d{3,5}\s*/\s*\d{4}", value)) or len(value.strip()) >= 6


def _validate_contact(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    return 8 <= len(digits) <= 15


def _compute_progress(session: Dict[str, Any], applicant: Dict[str, Any]) -> int:
    filled = sum(1 for k in ("name", "nida", "index_no", "program", "contact") if applicant.get(k))
    doc_done = 1 if session.get("certificate_status") == "VERIFIED" else 0
    return round((filled + doc_done) * STEP_WEIGHT)


@dataclass
class TurnResult:
    reply_messages: List[str]
    session: Dict[str, Any]
    applicant: Dict[str, Any]


def start_or_resume_session(session_id: Optional[str]) -> Tuple[Dict[str, Any], Dict[str, Any], List[str]]:
    """Return (session, applicant, greeting_messages_to_send). Reuses an
    existing session whenever session_id is valid — only creates a brand
    new applicant/session when there's genuinely nothing to resume."""
    if session_id:
        session = db.get_session(session_id)
        if session:
            applicant = db.get_applicant(session["applicant_id"])
            lang = session.get("lang", "en")
            if session["current_step"] != "LANG_SELECT" and applicant.get("name"):
                label = _t(lang, "step_labels").get(session["current_step"], session["current_step"])
                msg = _t(lang, "resume").format(name=applicant.get("name", ""), step_label=label)
                return session, applicant, [msg]
            # Still at the very start (language never picked yet) — re-send
            # the welcome prompt against the SAME session, don't fork a new one.
            return session, applicant, [_t(lang, "welcome")]
    applicant_id = db.create_applicant()
    new_sid = db.create_session(applicant_id)
    session = db.get_session(new_sid)
    applicant = db.get_applicant(applicant_id)
    return session, applicant, [_t("en", "welcome")]


def _advance_after_lang(session: Dict[str, Any], applicant: Dict[str, Any], lang: str) -> List[str]:
    db.update_session(session["id"], lang=lang, current_step="ASK_NAME")
    name_suffix = ""
    return [_t(lang, "lang_set"), _t(lang, "greeting").format(name_suffix=name_suffix)]


def handle_text_message(session_id: str, text: str) -> TurnResult:
    session = db.get_session(session_id)
    if not session:
        raise ValueError("Unknown session")
    applicant = db.get_applicant(session["applicant_id"])
    lang = session.get("lang", "en")
    step = session["current_step"]
    text = (text or "").strip()
    replies: List[str] = []

    if step == "LANG_SELECT":
        low = text.lower()
        lang = "sw" if ("sw" in low or "kiswahili" in low) else "en"
        replies = _advance_after_lang(session, applicant, lang)

    elif step == "ASK_NAME":
        if not text:
            replies = [_t(lang, "fallback")]
        else:
            db.update_applicant(applicant["id"], name=text)
            applicant["name"] = text
            db.update_session(session["id"], current_step="ASK_NIDA")
            replies = [_t(lang, "ask_nida").format(name=text)]

    elif step == "ASK_NIDA":
        if _validate_nida(text):
            db.update_applicant(applicant["id"], nida=text)
            applicant["nida"] = text
            db.update_session(session["id"], current_step="ASK_INDEX_NO")
            replies = [_t(lang, "ask_index_no")]
        else:
            replies = [_t(lang, "nida_invalid")]

    elif step == "ASK_INDEX_NO":
        if _validate_index_no(text):
            db.update_applicant(applicant["id"], index_no=text)
            applicant["index_no"] = text
            db.update_session(session["id"], current_step="ASK_PROGRAM")
            replies = [_t(lang, "ask_program")]
        else:
            replies = [_t(lang, "index_invalid")]

    elif step == "ASK_PROGRAM":
        if not text:
            replies = [_t(lang, "fallback")]
        else:
            db.update_applicant(applicant["id"], program=text)
            applicant["program"] = text
            db.update_session(session["id"], current_step="ASK_CONTACT")
            replies = [_t(lang, "ask_contact")]

    elif step == "ASK_CONTACT":
        if _validate_contact(text):
            db.update_applicant(applicant["id"], contact=text)
            applicant["contact"] = text
            db.update_session(session["id"], current_step="ASK_DOCUMENT", personal_status="VERIFIED")
            replies = [_t(lang, "personal_done"), _t(lang, "ask_document")]
        else:
            replies = [_t(lang, "contact_invalid")]

    elif step in ("ASK_DOCUMENT", "DOCUMENT_ACTION_REQUIRED"):
        replies = [_t(lang, "ask_document")]

    elif step == "REVIEW":
        db.update_session(session["id"], current_step="COMPLETE")
        replies = [_t(lang, "complete")]

    else:
        replies = [_t(lang, "fallback")]

    session = db.get_session(session["id"])
    applicant = db.get_applicant(applicant["id"])
    session["completion_pct"] = _compute_progress(session, applicant)
    db.update_session(session["id"], completion_pct=session["completion_pct"])
    for r in replies:
        db.add_message(session_id, "bot", r)
    return TurnResult(replies, session, applicant)


def handle_document_upload(session_id: str, result: ValidationResult) -> TurnResult:
    session = db.get_session(session_id)
    if not session:
        raise ValueError("Unknown session")
    applicant = db.get_applicant(session["applicant_id"])
    lang = session.get("lang", "en")
    replies: List[str] = [_t(lang, "processing")]

    if result.status == "VERIFIED":
        db.update_session(session["id"], current_step="REVIEW", certificate_status="VERIFIED")
        session = db.get_session(session["id"])
        applicant = db.get_applicant(applicant["id"])
        summary = _t(lang, "review_line").format(
            name=applicant.get("name", ""),
            nida=applicant.get("nida", ""),
            index_no=applicant.get("index_no", ""),
            program=applicant.get("program", ""),
            contact=applicant.get("contact", ""),
        )
        replies += [_t(lang, "review_intro"), summary]
    else:
        reason = _t(lang, "reasons").get(result.reason_key, _t(lang, "reasons")["UNRECOGNISED_DOCUMENT"])
        db.update_session(session["id"], current_step="DOCUMENT_ACTION_REQUIRED", certificate_status="ACTION_REQUIRED")
        replies += [reason, _t(lang, "reupload")]

    session = db.get_session(session["id"])
    session["completion_pct"] = _compute_progress(session, applicant)
    db.update_session(session["id"], completion_pct=session["completion_pct"])
    for r in replies:
        db.add_message(session_id, "bot", r)
    return TurnResult(replies, session, applicant)


def dashboard_state(session: Dict[str, Any], applicant: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "personal_details": {
            "status": session.get("personal_status", "PENDING"),
            "fields": {
                "name": applicant.get("name"),
                "nida": applicant.get("nida"),
                "index_no": applicant.get("index_no"),
                "program": applicant.get("program"),
                "contact": applicant.get("contact"),
            },
        },
        "certificate": {"status": session.get("certificate_status", "PENDING")},
        "guarantor_info": {"status": "PENDING"},  # Phase 2 per plan — shown for parity with proposal mockup
        "progress_pct": session.get("completion_pct", 0),
        "current_step": session.get("current_step"),
        "lang": session.get("lang", "en"),
    }
