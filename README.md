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

## What you need

| Item | Version | Notes |
|---|---|---|
| Python | 3.13+ | |
| Node.js | 20+ | for the frontend |
| PostgreSQL | 16 | local install, or the `db` container in Docker |
| ffmpeg | any recent | must be on `PATH` (or set `FFMPEG_BIN`); compresses recordings to `.opus` |
| Soniox API key | | speech to text |
| Groq API key | | form filling |

### Environment settings (`backend/.env`)

Copy `backend/.env.example` to `backend/.env` and fill it in. Never commit `.env`.

| Setting | Required | Default | What it is |
|---|---|---|---|
| `DATABASE_URL` | yes | | e.g. `postgresql://user:pass@localhost:5432/care_echo` (Docker sets it for you) |
| `SONIOX_API_KEY` | yes | | Soniox key |
| `GROQ_API_KEY` | yes | | Groq key |
| `GROQ_MODEL` | yes | none | Groq model id, e.g. `qwen/qwen3-32b`. The app fails without it. |
| `APPROVAL_PIN` | no | `1234` | PIN the Sr. doctor types to sign. Change it. |
| `AUDIO_DIR` | no | `C:/kgh/audio` | where recordings are kept (Docker: `/data/audio` volume) |
| `FFMPEG_BIN` | no | `ffmpeg` | full path to ffmpeg if it is not on `PATH` |
| `SIGNATURE_DIR` | no | `backend/data/signatures` | clinician signature images |
| `LLM_PROVIDER` | no | `groq` | `medgemma` uses a local OpenAI-compatible server (see `backend/eval/README.md`) |
| `APP_PORT` | no | `8001` | backend port |

**Audio is never deleted.** Every recording is kept as patient dataset, so
`AUDIO_DIR` grows over time. Keep it on a drive with room and back it up
together with the database (see [Backups](#backups)).

---

## Flow 1: Running Locally (Development, Windows)

### 1. Backend setup
From the project root:
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

cd backend
copy .env.example .env   # then edit .env (see the table above)
```

### 2. Create the database and tables
Create an empty database once (adjust user and name to match `DATABASE_URL`):
```powershell
psql -U postgres -c "CREATE DATABASE care_echo"
```
Then, from `backend/` with the venv active:
```powershell
alembic upgrade head
```

### 3. Load `formulary_drugs.csv`
From the project root (adjust `-U` and `-d` to match your `DATABASE_URL`):
```powershell
cmd /c 'psql -U postgres -d care_echo -c "\copy formulary_drugs (id, drug_name, chemical_name) FROM STDIN WITH (FORMAT csv, HEADER true)" < formulary_drugs.csv'
```

### 4. Start backend and frontend
```powershell
# Terminal 1 (from backend/, venv active)
uvicorn main:app --reload --host 0.0.0.0 --port 8001

# Terminal 2 (from frontend/)
npm install
npm run dev
```
- App: `http://localhost:5173` (opens the department list: Neurology, Nephrology, Orthopedics)
- Backend API: `http://localhost:8001` (health check: `/health`)

---

## Flow 2: Running on Docker (UAT / Production)

### 1. Configure environment
Create `backend/.env` as above. `DATABASE_URL`, `AUDIO_DIR` and `FFMPEG_BIN`
are set by `docker-compose.yml`. Database user, password and name default to
`careecho`; override with `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`
in a root `.env` file. `FRONTEND_PORT` (default `80`) changes the app port.

### 2. Build and start
```powershell
docker compose up -d --build
```
The `backend` container runs `alembic upgrade head` before starting Uvicorn.
`frontend` serves the built app through Nginx and forwards `/api/`, `/health`
and `/ws/` to `backend:8001`. Recordings are stored in the `audio_data`
volume, the database in `pgdata`.

### 3. Load `formulary_drugs.csv`
```powershell
cmd /c 'docker compose exec -T db psql -U careecho -d careecho -c "\copy formulary_drugs (id, drug_name, chemical_name) FROM STDIN WITH (FORMAT csv, HEADER true)" < formulary_drugs.csv'
```
Or copy the CSV into the container first:
```powershell
docker compose cp formulary_drugs.csv db:/tmp/formulary_drugs.csv
docker compose exec db psql -U careecho -d careecho -c "\copy formulary_drugs (id, drug_name, chemical_name) FROM '/tmp/formulary_drugs.csv' WITH (FORMAT csv, HEADER true)"
```
*(After updating formulary drugs on a running container, run `docker compose restart backend` so the cached list reloads.)*

- App URL: `http://localhost` (port `80`)

---

## Updating an existing install

Pull or copy the new code, then:
```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\backup_careecho.ps1 -Label before_update
cd backend
alembic upgrade head
cd ..\frontend
npm install
```
Stop the backend before `alembic upgrade head` and start it again after.
Always back up first: if a migration goes wrong, the `.dump` file restores the
data (`pg_restore --clean -d <DATABASE_URL> <file>.dump`).
In Docker, `docker compose up -d --build` runs the migration on start; back up
the `pgdata` and `audio_data` volumes before rebuilding.

---

## Backups

`backup_careecho.ps1` (project root, local install) backs up the database to
`C:\kgh\db-backups\careecho_<date>.dump` (checked after writing) and copies
new audio files to `C:\kgh\audio-backup`.
```powershell
powershell -ExecutionPolicy Bypass -File .\backup_careecho.ps1              # database + audio
powershell -ExecutionPolicy Bypass -File .\backup_careecho.ps1 -SkipAudio   # database only
powershell -ExecutionPolicy Bypass -File .\backup_careecho.ps1 -Label mytag # tag in the file name
```
It needs `pg_dump` (PostgreSQL client tools) and can be scheduled nightly with
Task Scheduler. Copy both backup folders to another drive or cloud storage now
and then: a backup on the same laptop is lost with the laptop.

---

## Departments

Departments are listed in `frontend/src/config.js` (`DEPARTMENTS`: consultant,
nurse and Jr. doctor names, template ids). Each department has its form
templates in `backend/data/templates/`, its term list in
`backend/data/terms/<dept>.json`, speech hints in
`backend/data/contexts/<dept>.json`, and its clinicians in
`backend/data/clinicians.json` (signature images in `backend/data/signatures/`).

---

## Verification & Tests

```powershell
# Backend tests (from repo root)
$env:PYTHONPATH='backend'; .\.venv\Scripts\pytest.exe backend\tests -q

# Frontend production build
npm.cmd --prefix frontend run build
```
Database tests are skipped unless `TEST_DATABASE_URL` points at a **separate,
throwaway** database migrated with `alembic upgrade head`. The tests empty its
tables, so never point it at the real database:
```powershell
psql -U postgres -c "CREATE DATABASE careecho_test"
$env:DATABASE_URL='postgresql://postgres:<password>@localhost:5432/careecho_test'
cd backend; alembic upgrade head; cd ..
$env:TEST_DATABASE_URL=$env:DATABASE_URL
$env:PYTHONPATH='backend'; .\.venv\Scripts\pytest.exe backend\tests -q
```
Open a new terminal afterwards (or clear both variables) before starting the
app, so it uses `backend/.env` again.

Draft accuracy test (calls the model, saves nothing): see
[backend/eval/README.md](backend/eval/README.md). Exported real consultations
go to `backend/eval/cases_local/`, which git ignores: keep it on the hospital
machine.
