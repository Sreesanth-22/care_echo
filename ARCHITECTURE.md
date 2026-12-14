# CareEcho (KGH Ambient Scribe) — Architecture

## Overview

CareEcho listens to multi-role clinical consultations (**Nurse**, **Jr. Doctor**, **Sr. Doctor**) in Tamil + English, displays **verbatim** transcripts on the right, and continuously updates an **editable A4 PDF-style assessment form** on the left using background English translations.

Template-driven: each department's `<dept>_initial_assessment` and the shared reassessment form (`reassessment_opd.json`, opened as `<dept>_reassessment_opd`) render inside the same A4 boxed layout.

---

## System Topology (Local & Docker)

### Local Flow
```text
Browser (:5173 Vite) ──REST / WS──▶ FastAPI (:8001 Uvicorn) ──▶ Local PostgreSQL (:5432)
                                              │
                                              ├──▶ Soniox (STT + Translation)
                                              └──▶ Groq (Continuous Draft & Provenance)
```

### Docker Flow (`docker-compose.yml`)
```text
Browser (:80 Nginx) ─┬─ static SPA (/)
                     └─ /api, /health, /ws ──▶ backend (:8001) ──▶ db (postgres:16-alpine :5432)
                                                      │
                                                      └── /data/audio (audio_data volume)
```

---

## Frontend Routes & Workspace

- **`/` — Dashboard ([DashboardPage.jsx](frontend/src/pages/DashboardPage.jsx)):**
  - Displays all consultations in one list with assessment-type badges (**Initial Assessment** / **Reassessment**), audio playback, and PDF export links.
  - Separate **+ Add Initial Assessment** and **+ Add Reassessment** buttons (no toggle).
- **`/consultation/new` & `/consultation/:sessionId` — Consultation ([ConsultationPage.jsx](frontend/src/pages/ConsultationPage.jsx)):**
  - **Left Pane ([PdfAssessmentForm.jsx](frontend/src/components/PdfAssessmentForm.jsx)):** Editable A4 hospital layout mirroring [pdf_service.py](backend/services/pdf_service.py):
    - **Section 1 — Nurse Assessment:** Patient details, Vitals grid, Allergies.
    - **Section 2 — Doctor Assessment (Shared by Jr. & Sr. Doctor):** Past History / Clinical Notes (or Reassessment Notes), Investigations, Medications (with `formulary_drugs` autocomplete + uncertain-drug dropdown + manual typing), Tests, Plan, Instructions.
  - **Right Pane (independently scrollable) — 3 Verbatim [TranscriptPanel.jsx](frontend/src/components/TranscriptPanel.jsx)s:**
    - `1. Nurse Transcript`, `2. Jr. Doctor Transcript`, `3. Sr. Doctor Transcript`, each with its own Mic/Stop control and audio playback.
    - Displays **verbatim** text only; keeps English translations in background state for LLM draft generation.

---

## Key Backend Flows

### 1. Continuous Draft Engine ([continuous_draft_service.py](backend/services/continuous_draft_service.py))
- During live recording (every 12s + on Stop), `POST /api/notes/continuous-draft` sends background English-translated segments prefixed with `[seg:<segment_id>]` to the LLM.
- **No silent hallucinations:** Ambiguous or unsupported details are placed in `notes.ambiguities` with a prompt for the clinician rather than guessed into `field_values`.
- **Manual-edit locks:** Manual edits auto-save via `POST /api/notes/draft` (debounced 750ms) and record keys in `notes.locked_fields` so live AI updates never overwrite clinician edits.

### 2. Extensible Drug Correction Layer ([correction_service.py](backend/services/correction_service.py))
- Uses `formulary_drugs` cached in memory by [drug_service.py](backend/services/drug_service.py):
  - **High confidence (≥ 0.85):** Auto-corrects to official `drug_name` and attaches `chemical_name`.
  - **Uncertain (0.48–0.84):** Keeps draft text and attaches candidate `formulary_drugs` options in `ambiguities.medications` so the UI shows a dropdown while still allowing manual typing.
  - **Manual search:** `GET /api/notes/formulary/search?q=...` powers live autocomplete when typing.

### 3. Cursor-to-Transcript Provenance (`source_map`)
- Focusing or hovering any form field (including vitals) or Jr. vs. Sr. diff highlights and scrolls to the matching `segment_id`(s) in the right-hand verbatim transcript panels.
- For already-saved consultations without `source_map`, `POST /api/notes/map-sources` runs fast zero-LLM local matching first (`_local_match_sources`), followed by a single compact LLM pass only for unmapped fields.

### 4. Jr. Doctor vs. Sr. Doctor Diffs
- `notes.jr_field_values` stores Jr. Doctor's Doctor-section snapshot.
- `compute_jr_sr_diffs()` compares `jr_field_values` against `field_values` (only when Sr. Doctor has participated or edited).
- Modified fields highlight on the A4 form with an inline `Jr. Doctor` strikethrough preview, a `Modified by Sr.` popover, and a one-click **Revert** action.

---

## Database Schema (PostgreSQL)

- **`sessions`:** Consultation metadata, `nurse_audio_path`, `junior_audio_path`, `audio_path`, and role transcripts (`nurse_transcript`, `junior_transcript`, `transcript` JSONB).
- **`notes`:** `field_values`, `jr_field_values`, `locked_fields`, `source_map`, `ambiguities`, `safety_flags`, `approvals` (JSONB).
- **`formulary_drugs`:** Hospital formulary (`id`, `drug_name`, `chemical_name`) imported from `formulary_drugs.csv` for drug correction & autocomplete.
- **`drugs`:** Doctor-specific drug vocabulary.
- *(Dataset Studio tables were removed in Alembic revision `c8d2e4f6a1b9`.)*
