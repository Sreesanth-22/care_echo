# KGH Ambient Scribe

Listens to doctor-patient conversations (Tamil + English), transcribes in real-time, and generates
structured clinical notes from a configurable template. Doctor reviews and approves the note before
it's saved.

Template-driven — SOAP is one template, cardiology assessment is another. Drop a new JSON file into
`backend/data/templates` to support a new specialty; no code changes required.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full system design.

## Stack

- **Frontend** — React + Vite + Tailwind (`frontend/`), port 5173
- **Backend** — Python FastAPI (`backend/`), port 8001
- **Database** — PostgreSQL
- **STT** — Soniox (real-time transcription)
- **LLM** — Groq (note generation)

## Setup

### Backend

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

cd backend
copy .env.example .env   # then fill in DATABASE_URL, SONIOX_API_KEY, GROQ_API_KEY
alembic upgrade head
uvicorn main:app --reload --port 8001
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

## Tests

```bash
cd backend
pytest
```
