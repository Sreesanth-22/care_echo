# CareEcho (KGH Ambient Scribe)

Listens to Nurse, Jr. Doctor, and Sr. Doctor consultations (Tamil + English), displays **verbatim** transcripts across 3 role panels, and continuously updates an **editable A4 PDF-style assessment form** using background English translations. Includes a **`formulary_drugs` correction layer** (auto-match + candidate dropdown + manual typing), **cursor-to-transcript provenance mapping**, **manual-edit locks**, and **Jr. vs. Sr. Doctor diff tracking**.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the full system design.

## Stack

- **Frontend** — React + Vite + Tailwind (`frontend/`)
- **Backend** — Python FastAPI + Alembic (`backend/`)
- **Database** — PostgreSQL 16 (JSONB drafts, locks, provenance, `formulary_drugs`)
- **STT** — Soniox (real-time & batch transcription)
- **LLM** — Groq (continuous draft generation & provenance mapping)

---

## Flow 1: Running Locally (Development)

### 1. Prerequisites
- Python 3.13+, Node.js 20+, PostgreSQL running locally, and `ffmpeg` on `PATH`.

### 2. Backend Setup
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

cd backend
copy .env.example .env   # Fill in DATABASE_URL, SONIOX_API_KEY, GROQ_API_KEY
alembic upgrade head
```

### 3. Load `formulary_drugs.csv` into Local PostgreSQL
From the project root (adjust `-U` and `-d` to match your local `DATABASE_URL`):
```powershell
cmd /c 'psql -U postgres -d care_echo -c "\copy formulary_drugs (id, drug_name, chemical_name) FROM STDIN WITH (FORMAT csv, HEADER true)" < formulary_drugs.csv'
```

### 4. Start Backend & Frontend
```powershell
# Terminal 1 (from backend/)
uvicorn main:app --reload --host 0.0.0.0 --port 8001

# Terminal 2 (from frontend/)
npm install
npm run dev
```
- Frontend: `http://localhost:5173`
- Backend API: `http://localhost:8001`

---

## Flow 2: Running on Docker (UAT / Production)

### 1. Configure Environment
Ensure `backend/.env` exists with `SONIOX_API_KEY`, `GROQ_API_KEY`, `APPROVAL_PIN`, and any required settings (`DATABASE_URL` is automatically overridden in `docker-compose.yml` to point to the `db` service).

### 2. Build & Start Containers
```powershell
docker compose up -d --build
```
The `backend` container automatically runs `alembic upgrade head` before starting Uvicorn, and `frontend` serves the built SPA via Nginx (proxying `/api/`, `/health`, and `/ws/` to `backend:8001`).

### 3. Load `formulary_drugs.csv` into Docker PostgreSQL
Using `cmd /c` (avoids PowerShell adding a trailing blank line):
```powershell
cmd /c 'docker compose exec -T db psql -U careecho -d careecho -c "\copy formulary_drugs (id, drug_name, chemical_name) FROM STDIN WITH (FORMAT csv, HEADER true)" < formulary_drugs.csv'
```
Or copy the CSV into the container first:
```powershell
docker compose cp formulary_drugs.csv db:/tmp/formulary_drugs.csv
docker compose exec db psql -U careecho -d careecho -c "\copy formulary_drugs (id, drug_name, chemical_name) FROM '/tmp/formulary_drugs.csv' WITH (FORMAT csv, HEADER true)"
```
*(If updating formulary drugs on a running backend container, run `docker compose restart backend` so the in-memory formulary cache reloads.)*

- App URL: `http://localhost` (port `80`)

---

## Verification & Tests

```powershell
# Backend tests (from repo root)
$env:PYTHONPATH='backend'; .\.venv\Scripts\pytest.exe backend\tests -q

# Frontend production build
npm.cmd --prefix frontend run build
```
