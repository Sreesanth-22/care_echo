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
| `BACKUP_DIR` | no | `C:\kgh` | folder for backups (`db-backups`, `audio-backup`); used by the backup and restore scripts |

**Audio is never deleted.** Every recording is kept as patient dataset, so
`AUDIO_DIR` grows over time. Keep it on a drive with room and back it up
together with the database (see [Backup and restore](#backup-and-restore)).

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
- App: `http://localhost:5173` (opens the department list: Neurology, Nephrology, Orthopedics, Cardiology, Diabetology, ENT, General Medicine)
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
Always back up first: if a migration goes wrong, `restore_careecho.ps1`
puts the data back (see [Backup and restore](#backup-and-restore)).
In Docker, `docker compose up -d --build` runs the migration on start; back up
the `pgdata` and `audio_data` volumes before rebuilding.

---

## Backup and restore

Two scripts in the project root, for a local (Windows) install:

- `backup_careecho.ps1` saves the database to a `.dump` file and copies new
  recordings to an audio backup folder.
- `restore_careecho.ps1` puts a backup back, on the same machine or on a
  different one.

Both read their settings from `backend/.env`, so nothing is hardcoded:

| Setting | What the scripts use it for |
|---|---|
| `DATABASE_URL` | the database to back up, or to restore into |
| `AUDIO_DIR` | where the recordings are (backup), or where they are copied to (restore) |
| `BACKUP_DIR` | the backup folder, e.g. `C:\kgh`. Default `C:\kgh` when it is not set |
| `APP_PORT` | restore refuses to run while the backend is listening on it |

A backup folder looks like this, and everything in it moves together:
```
<BACKUP_DIR>\
  db-backups\careecho_<label>_<date>.dump        the database
  db-backups\careecho_<label>_<date>.dump.json   rows per table, machine, source AUDIO_DIR
  audio-backup\2026\12\10\...                    copy of AUDIO_DIR
```

You need the PostgreSQL client tools (`pg_dump`, `pg_restore`): on `PATH`, or
in `C:\Program Files\PostgreSQL\<version>\bin`, where the scripts find them.

### Back up

1. Open PowerShell in the project folder.
2. Run one of:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\backup_careecho.ps1              # database + audio
   powershell -ExecutionPolicy Bypass -File .\backup_careecho.ps1 -SkipAudio   # database only
   powershell -ExecutionPolicy Bypass -File .\backup_careecho.ps1 -Label mytag # tag in the file name
   powershell -ExecutionPolicy Bypass -File .\backup_careecho.ps1 -BackupDir E:\kgh  # another folder or drive
   ```
   The app can keep running. The script checks the `.dump` after writing it
   (it must contain notes and sessions) and stops with an error if it doesn't.
3. Copy the `BACKUP_DIR` folder to another drive or cloud storage now and
   then: a backup on the same laptop is lost with the laptop.

It can be scheduled nightly with Task Scheduler. The audio copy only adds new
files, so after the first run it is quick.

### Restore on the same machine

1. Stop the backend (and close pgAdmin or psql windows connected to the
   database).
2. Open PowerShell in the project folder and run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\restore_careecho.ps1
   ```
   This restores the newest `.dump` in `<BACKUP_DIR>\db-backups`. To pick an
   older one, add `-File C:\kgh\db-backups\careecho_<label>_<date>.dump`.
   Add `-SkipAudio` to restore the database only.
3. Check the summary it prints (which backup, when and where it was made, how
   many notes and sessions, which database and audio folder), then type
   `RESTORE`.
4. Start the backend and open a few notes and recordings.

### Restore on another machine

1. On the old machine, run a backup (above), then copy the whole `BACKUP_DIR`
   folder (`db-backups` and `audio-backup`) to the new machine, e.g. to
   `C:\kgh` or a USB drive.
2. On the new machine, install CareEcho as in [Flow 1](#flow-1-running-locally-development-windows),
   steps 1 and 4 (venv, requirements, `backend/.env`, frontend). Skip steps 2
   and 3: the restore creates the database and brings `formulary_drugs` with it.
3. In the new machine's `backend/.env`, set:
   - `DATABASE_URL` for the new PostgreSQL. The database itself doesn't need
     to exist; the user in the URL needs permission to create databases
     (`postgres` has it).
   - `AUDIO_DIR`: where recordings should live on this machine. It can differ
     from the old machine's.
   - `BACKUP_DIR`: the folder you copied in step 1 (or pass `-BackupDir`).
4. Run the restore as in "Restore on the same machine", steps 2 to 4.

Use PostgreSQL client tools of the same or a newer version than the machine
that made the backup.

### What the restore does

It never overwrites anything in place, so a failed or wrong restore loses nothing:

1. Copies `<BACKUP_DIR>\audio-backup` into `AUDIO_DIR`, adding missing files
   only. Nothing already there is overwritten or deleted.
2. Restores the `.dump` into a new, separate database `<db>_restore_tmp`, and
   checks that every table has the same number of rows as when the backup was
   made (from the `.dump.json`).
3. Points every recording's stored audio path at this machine's `AUDIO_DIR`
   (the date folders and file names stay the same), then checks that each
   listed recording file is on disk and names any that are missing.
4. Renames the current database to `<db>_before_restore_<date>` and the
   restored one to `<db>`. If anything failed before this step, the current
   database was not touched.
5. Runs `alembic upgrade head`, in case the backup is older than the code.

The previous database stays as `<db>_before_restore_<date>`. Once you are
happy with the restore, drop it in pgAdmin or psql to free the space.

### Docker

The scripts are for the local install. In Docker, back up with
```powershell
docker compose exec db pg_dump -U careecho -Fc -f /tmp/careecho.dump careecho
docker compose cp db:/tmp/careecho.dump .\careecho.dump
docker compose cp backend:/data/audio .\audio-backup
```
and restore (on the same or another machine, after `docker compose up -d`) with
```powershell
docker compose stop backend
docker compose cp .\careecho.dump db:/tmp/careecho.dump
docker compose exec db pg_restore -U careecho -d careecho --clean --if-exists --no-owner /tmp/careecho.dump
docker compose cp .\audio-backup\. backend:/data/audio
docker compose start backend
```
Audio paths inside Docker are always under `/data/audio`, so they need no change.

---

## Departments

Departments are listed in `frontend/src/config.js` (`DEPARTMENTS`: consultant,
nurse and Jr. doctor names, template ids). Each department has its own initial
assessment, `backend/data/templates/<dept>_initial_assessment.json`. Reassessment
is one form for every department, `backend/data/templates/reassessment_opd.json`;
it is opened as `<dept>_reassessment_opd`, and the backend fills in that
department's name and consultant from its initial assessment, so each
department's reassessments stay separate notes. ENT is the exception: its paper
form is the same for both visits, so its initial template sets
`"reassessment_form": "same_as_initial"` and `ent_reassessment_opd` serves the ENT
form. A department also has its term list in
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
