# ZAN AI — ZHELBU Student Assistant (MVP)

A working, demoable MVP of the conversational application assistant described in
`ZAN_AI_ZHELBU_Student_Assistant_Proposal.pdf`, built to the scope in
`ZAN_AI_Implementation_Plan.md`. A student chats with ZAN AI in **English or Kiswahili**,
gives their personal details, uploads their **Form IV (NECTA) Certificate**, and gets
real-time OCR validation — including catching the exact failure case from the proposal
demo (a Result Slip uploaded instead of the Certificate). The dashboard on the right
updates live, and the whole session survives a refresh/close ("Welcome back, Fatma —
we stopped at Final Review").

---

## 1. Run it (zero setup)

You need **Python 3.9+**. That's it for the chat + dashboard flow — no `pip install`,
no database server, no Node/npm build step.

```bash
cd zan-ai
python3 app.py
```

Open **http://localhost:8000** in a browser. Data is stored in a local SQLite file at
`data/zanai.db`; uploaded files are saved to `data/uploads/`.

To reset the demo (wipe all applicants/sessions), just delete `data/zanai.db` and
restart.

### Enabling real OCR

The chat/dashboard flow above works with **zero dependencies**. To get real document
validation (instead of every upload being flagged for manual review), install:

```bash
# System packages (Tesseract OCR engine + Poppler for PDF support)
# Debian/Ubuntu:
sudo apt-get install tesseract-ocr poppler-utils
# macOS:
brew install tesseract poppler

# Python packages
pip install pillow pytesseract pdf2image --break-system-packages
```

Then restart `python3 app.py`. No code changes needed — `backend/ocr_service.py`
detects the libraries automatically.

> Optional: `sudo apt-get install tesseract-ocr-swa` adds a Swahili OCR language pack,
> used automatically when available (falls back to English-only OCR otherwise).

---

## 2. What's actually implemented (Definition of Done, per the plan)

- [x] Chat with ZAN AI in Swahili or English
- [x] Upload one document type — Form IV Certificate — as JPG/PNG/PDF
- [x] Real-time OCR validation with a specific reason (wrong document type, blurry
      scan, unrecognised file) — reliably catches "Result Slip instead of Certificate"
- [x] Live dashboard: Personal Details / Certificate / Guarantor status pills +
      an animated progress indicator (see design note below)
- [x] Leave and return: session is restored from a token in the browser, and the
      bot greets the student back at the exact step they left off at

**Deliberately out of scope for this MVP** (per the plan's Phase 2 list): NIDA/birth
certificate document types, multi-officer review workflows, a management analytics
dashboard, and real student pilot recruitment/data-residency sign-off.

---

## 3. Architecture

```
zan-ai/
├── app.py                  # HTTP server entrypoint (stdlib http.server — no framework needed to run)
├── backend/
│   ├── database.py         # SQLite schema + CRUD (Applicant, Document, Session, Message)
│   ├── conversation.py     # Fixed state machine + bilingual (EN/SW) prompt library
│   ├── ocr_service.py      # Tesseract OCR + document classification/quality checks
│   ├── api.py               # Route handlers (transport-agnostic — see note below)
│   └── multipart.py        # Zero-dependency multipart/form-data parser (file uploads)
├── frontend/
│   ├── index.html          # Two-pane console: chat (left) + live dashboard (right)
│   ├── styles.css          # Design system (see design note below)
│   └── app.js              # Chat state, drag-drop upload, dashboard rendering
└── data/                   # Created at runtime: zanai.db + uploads/
```

**Why stdlib `http.server` instead of FastAPI?** This sandbox had no internet access
to `pip install` FastAPI/SQLAlchemy, so the MVP was built dependency-free so *you* can
run it immediately on any machine with plain Python. The code is already structured
the way the implementation plan asks for the real stack:

- `backend/api.py` handlers take/return plain dicts — they don't touch sockets or
  FastAPI request objects. Swapping `app.py`'s routing for real FastAPI `@app.post(...)`
  decorators that call these same functions is a small, mechanical change.
- `backend/database.py` functions are the only place SQL happens. Swapping SQLite for
  PostgreSQL + SQLAlchemy means rewriting this one file; nothing else references SQL.
- `backend/conversation.py` is already the "fixed state machine, not free-form chat"
  the plan calls for — the swap-in point for a real LLM (Claude/GPT) to paraphrase
  these same fixed prompts is noted in that file's docstring.

This keeps the MVP honest to the plan's own architecture while being something you
can literally just run today.

---

## 4. Design notes

Visual identity is drawn from Zanzibar's own materials rather than generic UI
defaults: lagoon teal, coral-stone cream, and carved clove-wood brown, with a brass
gold accent. The signature element is the **progress indicator**: a pair of carved
door leaves (referencing Zanzibar's iconic carved doors) that swing open as the
application's completion percentage rises — a concrete visual metaphor for "your
application is opening the door to ZHELBU," tied to the actual `progress_pct` the
backend computes from personal-details + certificate completion.

Typography: **Fraunces** (display) for the ZAN AI wordmark and progress number,
**Work Sans** (body) for chat and form content — legible for mixed English/Swahili
text — and **IBM Plex Mono** for status pills, session IDs, and other "official
document" data points.

---

## 5. Known limitations / what to tell the Director

Be upfront about these in the demo (per the plan's Day 11 prep):

- **OCR classification is heuristic** (keyword matching + a blur-variance check), not
  a trained ML classifier. It reliably catches the one demo scenario it was tuned for
  (Result Slip vs. Certificate). Edge cases — heavily stylized certificates, unusual
  lighting, non-NECTA formats — will need the Week-4 Cloud Vision benchmark the plan
  calls for before this goes near real student data.
- **No authentication** — sessions are identified by an opaque token in the browser's
  local storage, fine for an internal demo, not for production without adding real
  login (the plan's Phase 2 concern about database residency ties in here too).
- **SQLite, not PostgreSQL** — totally fine for a demo and even a small pilot; migrate
  before scaling to concurrent multi-officer review (see Architecture note above).
- **Data residency is still an open decision** exactly as the plan flags it — nothing
  here decides where real NIDA numbers/certificates may legally be stored. Uploaded
  files stay local on whatever machine runs this server; nothing is sent to any
  cloud API. Resolve the residency question before connecting real OCR cloud
  providers or real student data.

---

## 6. Quick test files

If you want to see the OCR catch the demo failure case without a real certificate on
hand, any clear photo of a printed document containing the words "CERTIFICATE" and
"NECTA"/"CSEE" will be accepted; a document containing "RESULT SLIP" or "STATEMENT OF
RESULTS" will be correctly rejected with the exact message from the proposal's demo
script.
