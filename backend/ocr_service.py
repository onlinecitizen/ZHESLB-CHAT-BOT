"""
OCR + document validation service.

MVP scope (per implementation plan): classify one document type —
Form IV (NECTA) Certificate — and reliably catch the exact failure case
from the proposal demo: a Result Slip uploaded instead of the official
Certificate. Also does a basic image-quality (blur / resolution) check
so a bad scan is flagged rather than silently accepted.

Engine: Tesseract OCR via pytesseract (free, local, no cloud dependency —
matches the plan's "start with Tesseract for $0 cost in MVP" decision).
PDFs are rasterized with pdf2image (poppler) before OCR.

This module is intentionally isolated behind classify_document() so it can
be swapped for Google Cloud Vision (better stamp/seal detection, per the
plan's Week-4 benchmark) without touching the conversation state machine.
"""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional

logger = logging.getLogger("zanai.ocr")

try:
    import pytesseract
    from PIL import Image, ImageFilter, ImageStat
    _OCR_AVAILABLE = True
except ImportError:  # pragma: no cover
    _OCR_AVAILABLE = False

try:
    from pdf2image import convert_from_bytes
    _PDF_AVAILABLE = True
except ImportError:  # pragma: no cover
    _PDF_AVAILABLE = False


CERTIFICATE_KEYWORDS = [
    "certificate", "cheti", "necta", "csee", "acsee",
    "national examinations council", "baraza la mitihani",
    "kidato cha nne", "kidato cha sita",
]
RESULT_SLIP_KEYWORDS = [
    "result slip", "results slip", "statement of result",
    "statement of results", "matokeo", "provisional result",
    "examination result", "result notification",
]

BLUR_VARIANCE_THRESHOLD = 90.0   # heuristic edge-variance cutoff; tune with real samples
MIN_DIMENSION_PX = 700           # below this, treat scan as too low-res


@dataclass
class ValidationResult:
    doc_type: str                 # FORM_IV_CERTIFICATE | RESULT_SLIP | UNKNOWN
    status: str                   # VERIFIED | ACTION_REQUIRED
    reason_key: str                # machine key for the specific reason (i18n on frontend/prompts)
    extracted_text_preview: str = ""
    issues: List[str] = field(default_factory=list)


def _ocr_available() -> bool:
    return _OCR_AVAILABLE


def _keyword_present(keyword: str, text: str) -> bool:
    """Match a keyword against OCR'd text tolerating the ragged spacing
    Tesseract often produces (missing/extra spaces, odd line breaks)."""
    pattern = r"\s*".join(re.escape(word) for word in keyword.split())
    return re.search(pattern, text) is not None


def _load_image_from_upload(data: bytes, filename: str) -> Optional["Image.Image"]:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        if not _PDF_AVAILABLE:
            logger.warning("pdf2image/poppler not available; cannot rasterize PDF")
            return None
        pages = convert_from_bytes(data, dpi=200, first_page=1, last_page=1)
        return pages[0] if pages else None
    try:
        return Image.open(io.BytesIO(data)).convert("RGB")
    except Exception as exc:  # pragma: no cover
        logger.warning("Could not open image: %s", exc)
        return None


def _extract_text(image: "Image.Image") -> str:
    try:
        # eng+swa gives Tesseract a shot at Swahili-labelled certificates too;
        # falls back silently to eng-only if the swa language pack isn't installed.
        try:
            return pytesseract.image_to_string(image, lang="eng+swa")
        except Exception:
            return pytesseract.image_to_string(image, lang="eng")
    except Exception as exc:  # pragma: no cover
        logger.warning("OCR extraction failed: %s", exc)
        return ""


def _quality_issues(image: "Image.Image") -> List[str]:
    issues = []
    w, h = image.size
    if min(w, h) < MIN_DIMENSION_PX:
        issues.append("LOW_RESOLUTION")
    try:
        gray = image.convert("L")
        edges = gray.filter(ImageFilter.FIND_EDGES)
        variance = ImageStat.Stat(edges).var[0]
        if variance < BLUR_VARIANCE_THRESHOLD:
            issues.append("LIKELY_BLURRY")
    except Exception:  # pragma: no cover
        pass
    return issues


def classify_document(data: bytes, filename: str) -> ValidationResult:
    """
    Run OCR + heuristic classification on an uploaded document.
    Never raises — always returns a ValidationResult so the chat flow
    can give the student a concrete next step instead of a crash.
    """
    if not _ocr_available():
        return ValidationResult(
            doc_type="UNKNOWN",
            status="ACTION_REQUIRED",
            reason_key="OCR_UNAVAILABLE",
            issues=["OCR_ENGINE_MISSING"],
        )

    image = _load_image_from_upload(data, filename)
    if image is None:
        return ValidationResult(
            doc_type="UNKNOWN",
            status="ACTION_REQUIRED",
            reason_key="UNREADABLE_FILE",
        )

    issues = _quality_issues(image)
    text = _extract_text(image)
    text_lower = re.sub(r"[ \t]+", " ", text.lower())

    cert_hits = sum(1 for kw in CERTIFICATE_KEYWORDS if _keyword_present(kw, text_lower))
    slip_hits = sum(1 for kw in RESULT_SLIP_KEYWORDS if _keyword_present(kw, text_lower))

    preview = " ".join(text.split())[:220]

    # Decisive case: Result Slip uploaded instead of Certificate (the exact
    # failure case called out in the proposal demo script).
    if slip_hits > 0 and slip_hits >= cert_hits:
        return ValidationResult(
            doc_type="RESULT_SLIP",
            status="ACTION_REQUIRED",
            reason_key="WRONG_DOCUMENT_RESULT_SLIP",
            extracted_text_preview=preview,
            issues=issues,
        )

    if cert_hits > 0:
        if issues:
            return ValidationResult(
                doc_type="FORM_IV_CERTIFICATE",
                status="ACTION_REQUIRED",
                reason_key="LOW_QUALITY_SCAN",
                extracted_text_preview=preview,
                issues=issues,
            )
        return ValidationResult(
            doc_type="FORM_IV_CERTIFICATE",
            status="VERIFIED",
            reason_key="OK",
            extracted_text_preview=preview,
            issues=issues,
        )

    # OCR ran but found nothing we recognise
    return ValidationResult(
        doc_type="UNKNOWN",
        status="ACTION_REQUIRED",
        reason_key="UNRECOGNISED_DOCUMENT",
        extracted_text_preview=preview,
        issues=issues,
    )
