# KGH Ambient Scribe — Clean Architecture

## What It Does

Listens to doctor-patient conversations (Tamil + English), transcribes in real-time,
generates structured clinical notes from a configurable template, doctor reviews and approves.

Template-driven — SOAP is one template, cardiology assessment is another.
Drop a new JSON file = new specialty. No code changes.

---

## Two Services

```
┌──────────────────┐                          ┌──────────────────────┐
│   FRONTEND       │         REST             │   BACKEND            │
│   React + Vite   │────────────────────────▶│   Python FastAPI     │
│   Port 5173      │                          │   Port 8001          │
│                  │       WebSocket 1        │                      │
│                  │─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─▶│              ┌──────┐│
│                  │   (audio ↑ transcript ↓) │              │WS 2  ││──→ Soniox
│                  │                          │              └──────┘│
└──────────────────┘                          └──────────┬───────────┘
                                                         │
                                              ┌──────────┴───────────┐
                                              │                      │
                                    ┌─────────┴──┐          ┌───────┴────────┐
                                    │ PostgreSQL │          │ Soniox, Groq   │
                                    └────────────┘          └────────────────┘
```

| Service | What it does |
|---------|-------------|
| **Frontend** | UI, mic capture, template rendering, edit + approve |
| **Backend** | REST API, WebSocket relay, DB, STT, LLM, safety — all server work |

**2 WebSocket connections for real-time:**
- **WS 1:** Browser ↔ Python — browser sends audio chunks, Python sends transcript back
- **WS 2:** Python ↔ Soniox — Python forwards audio, Soniox sends transcription

Browser never talks to Soniox directly. Python relays both directions.

---

## PHP HMS Integration

PHP opens a URL. That's it.

```
PHP:    window.open("scribe.kgh.com?uhid=P123&username=Dr.Arun&role=doctor&dept=Cardiology&template=soap_default")
React:  reads URL params → calls POST /api/sessions
```

### Drug List for Doctors

When `role=doctor`, Python fetches the **drug name list** prescribed to this patient
from the PHP HMS API. Not full prescription history — just the drug names.

```
Python → GET {HMS_URL}/api/patients/{uhid}/drugs
      ← ["Ecosprin", "Atorvastatin", "Metoprolol"]
```

This list is injected into the LLM prompt so the AI recognizes drug names
the doctor mentions. Small payload, specific to the patient.

---

## Screen Flow

```
URL params → AudioCapture page → LiveTranscript → Generate → FieldRenderer + NoteReview → Approve
                                                                    ↑
                                                   ManualEntry (always available)
```

- No separate "choose mode" screen — Manual Entry is a toggle on the recording page
- FieldRenderer renders the same template whether data comes from LLM or manual typing

---

## Template System

### JSON Structure

```json
{
  "template_id": "cardiology_initial_assessment",
  "display_name": "Initial Assessment — Cardiology",
  "sections": [
    {
      "section_id": "vitals",
      "title": "Vitals",
      "fields": [
        {
          "key": "blood_pressure",
          "label": "Blood Pressure",
          "type": "text",
          "roles": ["NURSE"]
        },
        {
          "key": "medications",
          "label": "Medications",
          "type": "list",
          "roles": ["JUNIOR_DOCTOR", "SENIOR_DOCTOR"],
          "safety_checked": true,
          "vocab_domain": "medication",
          "line_format": "Drug name with dosage, Frequency",
          "line_example": "Tab. Ecosprin 75mg, Once daily",
          "force_one_per_line": true
        }
      ]
    }
  ]
}
```

### 8 Field Types

| Type | What it is | LLM output | UI |
|------|-----------|------------|-----|
| `text` | Single line | Plain string | `<input>` |
| `textarea` | Multi-line | Plain string | `<textarea>` |
| `list` | One item per line | Newline-separated | `<textarea>` monospace |
| `boolean` | Yes/No | `"Yes"` / `"No"` | Toggle |
| `boolean_with_date` | Yes/No + when | `"Yes, Since 2024"` | Toggle + date |
| `boolean_with_text` | Yes/No + detail | `"Yes, Penicillin"` | Toggle + text |
| `checkbox_group` | Multi-select | One per line | Chips (multi) |
| `radio_group` | Single-select | One option | Chips (single) |

### Field Properties

| Property | Required | What it does |
|----------|----------|-------------|
| `key` | yes | Unique ID → key in stored `field_values` and LLM output |
| `label` | yes | Display label + LLM output header (parser splits on this) |
| `type` | yes | One of 8 types above |
| `roles` | no | Who sees this: `["NURSE"]`, `["JUNIOR_DOCTOR"]`. Omit = everyone |
| `instructions` | no | Extra guidance injected into LLM prompt for this field |
| `default` | no | Fallback if nothing said (e.g. `"Not discussed"`) |
| `safety_checked` | no | If true → value verified against transcript |
| `vocab_domain` | no | `"medication"` / `"test"` → fuzzy name correction post-LLM |
| `line_format` | no | For `list`: format description per line |
| `line_example` | no | For `list`: example line |
| `force_one_per_line` | no | For `list`: split comma-separated items |
| `options` | for groups | Valid choices for `checkbox_group` / `radio_group` |
| `text_label` | no | For `boolean_with_text`: sub-field label |
| `date_label` | no | For `boolean_with_date`: sub-field label |

### How Templates Drive the Pipeline

```
Template JSON
     │
     ├─→ prompt_builder    → type-specific LLM prompt per field
     ├─→ llm_service       → parses LLM output using labels as headers
     ├─→ vocab_service     → corrects vocab_domain fields ("Ecospin" → "Ecosprin")
     ├─→ safety_service    → verifies safety_checked fields against transcript
     ├─→ FieldRenderer     → maps type → React component
     └─→ Database          → stores as JSONB {field_key: value}
```

New specialty = drop a JSON file in `data/templates/`. No code changes anywhere.

---

## The Pipeline

```
STEP 1: LAUNCH
  PHP opens URL with: uhid, role, department, template_id
  React reads params → POST /api/sessions
  Python creates session
  If role=doctor → fetches patient's drug name list from PHP HMS

STEP 2: RECORD
  Browser captures mic audio (Web Audio API, PCM 16kHz mono)
  Audio is ALWAYS saved locally as backup (MediaRecorder → Blob)
  AudioWorklet buffers ~250ms → sends buffer over WS 1
  Python receives → forwards to Soniox over WS 2
  Soniox transcribes (Tamil→English) → returns text over WS 2
  Python sends transcript back to browser over WS 1
  Browser shows live transcript updating

  FALLBACK (if WS fails mid-recording):
    Audio keeps recording locally (backup buffer)
    Transcript panel shows: "⚠ Live transcription lost. Audio still recording."
    After stop → "Batch Transcribe" button appears in transcript panel
    Click → sends full audio via REST: POST /api/sessions/{id}/transcribe-batch
    Python sends to Soniox batch API → returns full transcript
    Normal flow continues (cleanup → generate)

STEP 3: TRANSCRIPT CLEANUP (before LLM)
  cleanup_service removes fillers from transcript: "um", "uh", "ah", "like"
  Cleaned transcript saved to session

STEP 4: GENERATE NOTE
  Frontend calls POST /api/sessions/{id}/generate
  Python loads template → filters fields by role
  prompt_builder creates type-specific prompt per field:
    text/textarea  → "Label:\n[instructions]"
    list           → "Label:\n[one per line, no explanations]"
    boolean        → "Label:\n[EXACTLY 'Yes' or 'No']"
    boolean+date   → "Label:\n[EXACTLY 'Yes, Since <date>' or 'No']"
    boolean+text   → "Label:\n[EXACTLY 'Yes, <detail>' or 'No']"
    checkbox_group → "Label:\n[one per line from: opt1, opt2, ...]"
    radio_group    → "Label:\n[exactly one of: opt1, opt2, ...]"
  Injects: transcript (fillers removed) + department + patient drug list
  Sends to LLM (Groq llama-3.3-70b)

STEP 5: PARSE LLM OUTPUT
  Parser splits LLM text using template labels as section headers
  Each field parsed by type:
    text/textarea    → plain string
    list             → newline-split (comma-split if force_one_per_line)
    boolean          → regex extract Yes/No
    boolean_with_date → Yes/No + date
    boolean_with_text → Yes/No + detail
    checkbox_group   → fuzzy match each line against options
    radio_group      → exact match against options

STEP 6: POST-PROCESSING
  vocab_service: fields with vocab_domain get drug/test name correction
    "Ecospin 75mg" → "Ecosprin 75mg" (fuzzy match against drug_vocab.json)
  safety_service: fields with safety_checked verified against transcript
    medication not in transcript → red flag (NOT_IN_TRANSCRIPT)
    dosage outside normal range → yellow flag
    unclear mention → UNCLEAR marker

STEP 7: REVIEW
  Frontend fetches template schema + generated note
  FieldRenderer renders form: type → component, with safety badges
  Doctor/nurse edits any field
  Manual Entry toggle always available (same FieldRenderer, user types directly)

STEP 8: APPROVE & SAVE
  Doctor clicks Approve
  Frontend calls POST /api/sessions/{id}/approve
  Note saved, session status → completed
  (Storage details for edited vs original to be decided later)
```

---

## Audio: Buffer vs WebSocket

```
AudioWorklet (separate thread)
  │
  │  collects PCM samples for ~250ms
  │  (250ms = buffer size, ~4000 samples at 16kHz)
  │
  ▼
Buffer full → postMessage to main thread
  │
  ├─→ sent over WebSocket 1 (one message per buffer) → Python → Soniox
  │
  └─→ ALSO fed to MediaRecorder (local backup, always running)
       saved as audio Blob in memory
       used for batch fallback if WS fails
```

- **250ms is the buffer duration** — how long AudioWorklet collects before sending
- **WebSocket is the transport** — each buffer becomes one WS message
- **MediaRecorder runs in parallel** — local backup, always on, no extra cost
- AudioWorklet runs in a separate thread so buffering doesn't block UI

---

## Folder Structure

```
kgh-ambient-scribe/
│
├── frontend/                              # React (port 5173)
│   ├── package.json
│   ├── vite.config.js
│   ├── index.html
│   └── src/
│       ├── main.jsx                       # Entry → <App/>
│       ├── App.jsx                        # Screen state machine + URL params
│       │
│       ├── pages/
│       │   ├── RecordingPage.jsx          # Audio capture + live transcript + manual toggle
│       │   ├── ReviewPage.jsx             # FieldRenderer + edit + approve
│       │   └── CompletedPage.jsx          # Done
│       │
│       ├── components/
│       │   ├── TopBar.jsx                 # Header: role + patient info
│       │   ├── PatientCard.jsx            # Patient info strip
│       │   ├── AudioWaveform.jsx          # Recording visualizer
│       │   ├── TranscriptPanel.jsx        # Live/static transcript
│       │   ├── SafetyBadge.jsx            # Flag markers
│       │   └── ModeToggle.jsx             # Ambient ↔ Manual switch
│       │
│       ├── components/fields/             # 1 component per field type
│       │   ├── FieldRenderer.jsx          # Maps type → component
│       │   ├── TextField.jsx
│       │   ├── TextareaField.jsx
│       │   ├── ListField.jsx
│       │   ├── BooleanField.jsx
│       │   ├── BooleanWithDateField.jsx
│       │   ├── BooleanWithTextField.jsx
│       │   ├── CheckboxGroupField.jsx
│       │   └── RadioGroupField.jsx
│       │
│       ├── hooks/
│       │   ├── useAudioCapture.js         # Mic → AudioWorklet → PCM buffers + local backup
│       │   ├── useWebSocket.js            # WS 1: connect/send/receive + failure detection
│       │   └── useSession.js              # Session state + API calls
│       │
│       ├── api/
│       │   └── client.js                  # All backend calls
│       │
│       └── styles/
│           └── index.css                  # Tailwind
│
├── backend/                               # Python FastAPI (port 8001)
│   ├── requirements.txt
│   ├── main.py                            # App + router registration
│   ├── config.py                          # All env vars
│   ├── database.py                        # SQLAlchemy engine + session
│   │
│   ├── routers/
│   │   ├── session_router.py              # /api/sessions/* (CRUD + generate + approve + batch)
│   │   ├── stream_router.py               # /ws/stream/{id} (WS 1 + WS 2 relay)
│   │   ├── template_router.py             # /api/templates/{id}
│   │   └── health_router.py               # /health endpoint
│   │
│   ├── services/
│   │   ├── session_service.py             # Session lifecycle + DB
│   │   ├── stt_service.py                 # Soniox WS 2 (stream) + batch API (fallback)
│   │   ├── llm_service.py                 # LLM call + template-aware parser
│   │   ├── prompt_builder.py              # Template → type-specific prompt
│   │   ├── template_service.py            # Load, validate, filter by role
│   │   ├── cleanup_service.py             # Filler removal from transcript
│   │   ├── safety_service.py              # Hallucination + dosage check
│   │   ├── vocab_service.py               # Drug/test fuzzy+phonetic match
│   │   └── hms_client.py                  # PHP HMS API → patient drug list
│   │
│   ├── models/                            # SQLAlchemy
│   │   ├── session.py
│   │   └── note.py                        # JSONB field_values
│   │
│   ├── schemas/                           # Pydantic request/response
│   │   ├── session_schemas.py
│   │   └── note_schemas.py
│   │
│   ├── migrations/                        # Alembic
│   │   └── versions/
│   │       ├── 001_create_sessions.py
│   │       └── 002_create_notes.py
│   │
│   └── data/
│       ├── drug_vocab.json                # Known drug names
│       ├── test_vocab.json                # Known test names
│       └── templates/
│           ├── soap_default.json
│           └── cardiology_initial_assessment.json
│
├── .env.example
└── ARCHITECTURE.md
```

---

## Database

2 tables. No patients table — patient data comes from PHP HMS via URL params.

```sql
CREATE TABLE sessions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    uhid            VARCHAR(50) NOT NULL,          -- patient ID from PHP HMS (URL param)
    username        VARCHAR(200) NOT NULL,          -- who is recording — doctor/nurse name (URL param)
    role            VARCHAR(20) NOT NULL,           -- NURSE, JUNIOR_DOCTOR, SENIOR_DOCTOR
    template_id     VARCHAR(100) NOT NULL,          -- which template JSON to use
    department      VARCHAR(100),                   -- from URL params, injected into LLM prompt
    drug_list       JSONB,                          -- ["Ecosprin", "Atorvastatin"] (doctor only, from PHP HMS)
    status          VARCHAR(20) DEFAULT 'started',  -- started → recording → generating → review → completed
    transcript      TEXT,                           -- full transcript after filler removal (LLM input)
    created_at      TIMESTAMP DEFAULT NOW(),        -- when session was created (for audit + session duration calc)
    completed_at    TIMESTAMP                       -- when approved (completed_at - created_at = total session time)
);

CREATE TABLE notes (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id      UUID REFERENCES sessions(id) UNIQUE,  -- one note per session
    template_id     VARCHAR(100) NOT NULL,                 -- copied from session
    field_values    JSONB NOT NULL,                        -- {field_key: value} — LLM output, any template
    safety_flags    JSONB,                                 -- [{type, field_key, message}]
    approved        BOOLEAN DEFAULT FALSE,
    created_at      TIMESTAMP DEFAULT NOW(),               -- when LLM generated
    approved_at     TIMESTAMP                              -- when doctor approved
);
```

### What gets saved when

| Step | What happens | DB write |
|------|-------------|----------|
| 1. URL opened | POST /api/sessions | INSERT sessions (uhid, username, role, template_id, department, drug_list, status='started') |
| 2. Recording stops | Transcript saved | UPDATE sessions SET transcript = '...', status = 'generating' |
| 3. LLM generates | Note created | INSERT notes (session_id, template_id, field_values, safety_flags) |
| 4. Doctor approves | Final save | UPDATE notes SET field_values = edited, approved = true; UPDATE sessions SET status = 'completed' |

`field_values` is JSONB — works for any template. Keys are template field keys, values are whatever the LLM or doctor wrote. No schema changes needed for new templates.

Edit storage (how to track what doctor changed vs LLM original) — to be decided later.

---

## API

### REST (Frontend → Backend)

```
POST   /api/sessions                       create session (uhid, username, role, department, template_id)
GET    /api/sessions/{id}                  get session details
PUT    /api/sessions/{id}/transcript       save cleaned transcript
POST   /api/sessions/{id}/generate         generate note
POST   /api/sessions/{id}/transcribe-batch batch transcribe (fallback, sends audio file)
PUT    /api/sessions/{id}/note             save edited field_values
POST   /api/sessions/{id}/approve          approve and finalize
GET    /api/templates/{id}                 get template schema
```

### WebSocket (Frontend → Backend → Soniox)

```
WS 1: ws://localhost:8001/ws/stream/{session_id}
  Browser → Python:  binary PCM buffers (~250ms each)
  Python → Browser:  JSON {"type": "transcript", "text": "...", "is_final": bool}

WS 2: Python → Soniox (internal, browser doesn't see this)
  Python → Soniox:   binary PCM buffers
  Soniox → Python:   transcription results
```

### PHP HMS (Backend → PHP)

```
GET    {HMS_URL}/api/patients/{uhid}/drugs
  ← ["Ecosprin", "Atorvastatin", "Metoprolol"]
```

---

## Design Decisions

**No separate patient select page** — URL params provide patient. Session starts immediately.

**Manual Entry always available** — toggle on recording page, not a separate flow.
Same FieldRenderer, same template. Difference: data from user typing vs LLM.

**Cleanup happens before LLM** — filler removal only. Medical term correction
is not feasible on full transcript vs full vocab list. Drug/test name fixes
happen after LLM, on the small extracted field values (vocab_service).

**Drug list, not prescription history** — just names. Keeps LLM context small.
LLM uses the list to recognize drug names the doctor says.

**No regenerate** — doctor edits the generated note directly. Simpler.

**No computed fields** — removed BMI/formulas/thresholds. 8 field types, not 9.

**JSONB for notes** — any template works without DB migration.

**2 WebSockets** — browser↔Python for audio/transcript relay, Python↔Soniox for STT.
Browser never touches external APIs.

---

## Implementation Phases

### Phase 1: Skeleton
- Frontend: Vite + React + Tailwind + screen state machine
- Backend: FastAPI + SQLAlchemy + PostgreSQL + Alembic + /health
- **Verify:** browser shows screens, /health returns OK

### Phase 2: Session + Template
- DB migrations: sessions, notes
- Template service: load JSON, validate, filter by role
- Session creation: URL params → POST /api/sessions → create session
- HMS client: fetch patient drug list (doctor only)
- **Verify:** open URL with params, session created in DB

### Phase 3: Recording
- useAudioCapture: mic → AudioWorklet → PCM buffers
- Recording page: waveform + start/stop + transcript panel + manual toggle
- stream_router: WS 1 (receive audio) + WS 2 (relay to Soniox)
- cleanup_service: filler removal from transcript
- **Verify:** record speech, see cleaned Tamil→English transcript live

### Phase 4: Note Generation
- prompt_builder: template → type-specific prompt blocks
- llm_service: Groq call + template-aware output parser
- vocab_service: drug/test fuzzy matching on LLM output
- safety_service: verify safety_checked fields against transcript
- Generate endpoint: template → prompt → LLM → parse → vocab → safety → save
- **Verify:** record, generate, see correct note

### Phase 5: Review + Approve
- FieldRenderer: 8 type components + safety badges
- Review page: load template + note, render editable form
- Approve: save note, mark session completed
- **Verify:** full flow end-to-end

### Phase 6: Polish
- Manual entry via FieldRenderer (user types instead of LLM)
- Multi-role chaining: nurse data → doctor session context
- Error handling: loading states, retries, error messages
