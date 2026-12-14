"""Helpers for backup_careecho.ps1 and restore_careecho.ps1.

Reads the same settings as the app (backend/.env through config.py), so the
PowerShell scripts never parse .env themselves.

    python scripts_backup_tools.py info                 # settings as JSON
    python scripts_backup_tools.py counts               # rows per table as JSON
    python scripts_backup_tools.py manifest <dump>      # writes <dump>.json beside it
    python scripts_backup_tools.py busy                 # exit 1 if anything is connected to <db>
    python scripts_backup_tools.py prepare-temp         # empty <db>_restore_tmp, prints its URL
    python scripts_backup_tools.py verify <dump>.json   # rows match the backup?
    python scripts_backup_tools.py relink-audio         # point audio paths at AUDIO_DIR
    python scripts_backup_tools.py swap                 # <db>_restore_tmp becomes <db>
    python scripts_backup_tools.py drop-temp            # remove <db>_restore_tmp

counts, verify and relink-audio take --db <name> to work on another database
on the same server (restore uses it on <db>_restore_tmp before the swap).

Restore never overwrites the live database. It restores into
<db>_restore_tmp, checks it, and only then renames the live database to
<db>_before_restore_<date> and the restored one to <db>. If anything fails
before the swap, the live database was never touched.

relink-audio is what makes a backup portable: the database keeps each
recording's full path (C:\\kgh\\audio\\2026\\12\\10\\<file>.opus). On another
machine, or with a different AUDIO_DIR, those paths are rewritten to
<AUDIO_DIR>\\2026\\12\\10\\<file>.opus. Only the folder in front of the
yyyy/mm/dd part changes; file names and dates never do.
"""
import json
import os
import re
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

import config

# <anything>\yyyy\mm\dd\<file>, with either slash (Windows or Docker paths).
_LAYOUT = re.compile(r"^(?P<root>.*)[\\/](?P<rel>\d{4}[\\/]\d{2}[\\/]\d{2}[\\/][^\\/]+)$")
_SESSION_AUDIO_COLUMNS = ("audio_path", "nurse_audio_path", "junior_audio_path")


def _url():
    if not config.DATABASE_URL:
        raise SystemExit("DATABASE_URL is not set in backend/.env")
    return make_url(config.DATABASE_URL)


def _backup_dir() -> Path:
    return Path(os.getenv("BACKUP_DIR") or "C:/kgh")


_DB_OVERRIDE: str | None = None   # set by --db


def _engine(database: str | None = None):
    url = _url()
    database = database or _DB_OVERRIDE
    if database:
        url = url.set(database=database)
    return create_engine(url)


def _admin():
    """The server's maintenance database, same login; for create/rename/drop."""
    return _engine("postgres").execution_options(isolation_level="AUTOCOMMIT")


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _temp_name() -> str:
    return f"{_url().database}_restore_tmp"


def _libpq_url(database: str | None = None) -> str:
    # pg_dump / pg_restore want postgresql://, not postgresql+psycopg2://
    url = _url().set(drivername="postgresql")
    if database:
        url = url.set(database=database)
    return url.render_as_string(hide_password=False)


def info() -> dict:
    url = _url()
    return {
        "pg_url": _libpq_url(),
        "db_name": url.database,
        "db_host": url.host or "localhost",
        "audio_dir": str(config.AUDIO_DIR),
        "backup_dir": str(_backup_dir()),
        "app_port": config.APP_PORT,
    }


def _tables(conn) -> list[str]:
    return [r[0] for r in conn.execute(text(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name"))]


def counts() -> dict:
    """Rows per table, plus the Alembic revision. {} if the database is empty or missing."""
    try:
        with _engine().connect() as conn:
            out = {}
            for t in _tables(conn):
                if t == "alembic_version":
                    out["_alembic_revision"] = conn.execute(
                        text("SELECT string_agg(version_num, ',') FROM alembic_version")).scalar()
                else:
                    out[t] = conn.execute(text(f'SELECT count(*) FROM "{t}"')).scalar()
            return out
    except Exception as e:  # database missing or unreachable
        if "does not exist" in str(e):
            return {}
        raise


def manifest(dump: str) -> Path:
    path = Path(dump)
    data = {
        "dump_file": path.name,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "machine": socket.gethostname(),
        "database": _url().database,
        "audio_dir": str(config.AUDIO_DIR),
        "rows": counts(),
    }
    out = path.with_name(path.name + ".json")
    out.write_text(json.dumps(data, indent=2))
    return out


def _exists(conn, name: str) -> bool:
    return bool(conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}).scalar())


def prepare_temp() -> dict:
    tmp = _temp_name()
    with _admin().connect() as conn:
        if _exists(conn, tmp):   # left over from a restore that stopped half way
            conn.execute(text(f"DROP DATABASE {_q(tmp)}"))
        conn.execute(text(f"CREATE DATABASE {_q(tmp)}"))
    return {"name": tmp, "pg_url": _libpq_url(tmp)}


def drop_temp() -> str:
    tmp = _temp_name()
    with _admin().connect() as conn:
        if _exists(conn, tmp):
            conn.execute(text(f"DROP DATABASE {_q(tmp)}"))
    return f"Removed {tmp}."


def _busy(conn, name: str) -> int:
    n = conn.execute(text(
        "SELECT count(*) FROM pg_stat_activity WHERE datname = :n AND pid <> pg_backend_pid()"),
        {"n": name}).scalar()
    if n:
        print(f"{n} connection(s) are open on {name} (the backend, pgAdmin, psql?). "
              "Close them and run the restore again. Nothing was changed.")
    return n


def busy() -> int:
    with _admin().connect() as conn:
        return 1 if _busy(conn, _url().database) else 0


def swap() -> int:
    live, tmp = _url().database, _temp_name()
    kept = f"{live}_before_restore_{datetime.now():%Y%m%d_%H%M%S}"
    with _admin().connect() as conn:
        if not _exists(conn, tmp):
            print(f"{tmp} does not exist; nothing to swap.")
            return 1
        if _busy(conn, live):
            return 1
        had_live = _exists(conn, live)
        if had_live:
            conn.execute(text(f"ALTER DATABASE {_q(live)} RENAME TO {_q(kept)}"))
        try:
            conn.execute(text(f"ALTER DATABASE {_q(tmp)} RENAME TO {_q(live)}"))
        except Exception:
            if had_live:   # put the live one back
                conn.execute(text(f"ALTER DATABASE {_q(kept)} RENAME TO {_q(live)}"))
            raise
    if had_live:
        print(f"Restored database is now {live}. The previous one is kept as {kept}.")
    else:
        print(f"Restored database is now {live} (there was none before).")
    return 0


def verify(manifest_path: str) -> int:
    saved = json.loads(Path(manifest_path).read_text())["rows"]
    now = counts()
    problems = []
    for table, n in saved.items():
        if table.startswith("_"):
            continue
        if now.get(table) != n:
            problems.append(f"{table}: {n} in backup, {now.get(table)} after restore")
    print("rows now:", {k: v for k, v in now.items() if not k.startswith("_")})
    if problems:
        print("PROBLEMS:")
        for p in problems:
            print("  -", p)
        return 1
    print(f"OK: every table has the same number of rows as the backup ({len(saved) - 1} tables).")
    return 0


def _relink(old: str | None, audio_dir: Path) -> str | None:
    """New path for a stored path, or None when it needs no change (or isn't ours)."""
    if not old:
        return None
    m = _LAYOUT.match(old)
    if not m:
        return None
    new = str(audio_dir.joinpath(*re.split(r"[\\/]", m.group("rel"))))
    return new if new != old else None


def relink_audio() -> int:
    audio_dir = config.AUDIO_DIR
    changed = unchanged = 0
    missing = []

    def check(p):
        if p and not Path(p).is_file():
            missing.append(p)

    with _engine().begin() as conn:   # one transaction: all paths change or none
        cols = {(r[0], r[1]) for r in conn.execute(text(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public'"))}

        for col in _SESSION_AUDIO_COLUMNS:
            if ("sessions", col) not in cols:
                continue
            rows = conn.execute(text(
                f"SELECT id, {col} FROM sessions WHERE {col} IS NOT NULL AND {col} <> ''")).fetchall()
            for sid, old in rows:
                new = _relink(old, audio_dir)
                if new:
                    conn.execute(text(f"UPDATE sessions SET {col} = :p WHERE id = :id"),
                                 {"p": new, "id": sid})
                    changed += 1
                else:
                    unchanged += 1
                check(new or old)

        if ("recordings", "audio_files") in cols:
            rows = conn.execute(text(
                "SELECT id, audio_files FROM recordings WHERE audio_files <> '[]'::jsonb")).fetchall()
            for rid, files in rows:
                touched = False
                for entry in files or []:
                    old = entry.get("path") if isinstance(entry, dict) else None
                    new = _relink(old, audio_dir)
                    if new:
                        entry["path"] = new
                        touched = True
                        changed += 1
                    elif old:
                        unchanged += 1
                    check(new or old)
                if touched:
                    conn.execute(text("UPDATE recordings SET audio_files = CAST(:f AS jsonb) WHERE id = :id"),
                                 {"f": json.dumps(files), "id": rid})

    print(f"Audio paths now point at {audio_dir}: {changed} rewritten, {unchanged} already right.")
    if missing:
        print(f"WARNING: {len(missing)} recording file(s) listed in the database are not in "
              f"{audio_dir}. First few:")
        for p in missing[:5]:
            print("   ", p)
        print("Copy the audio backup into AUDIO_DIR (restore does this unless -SkipAudio) "
              "and run this again.")
    else:
        print("Every recording listed in the database is on disk.")
    return 0


def main() -> int:
    global _DB_OVERRIDE
    args = sys.argv[1:]
    if "--db" in args:
        i = args.index("--db")
        _DB_OVERRIDE = args[i + 1]
        del args[i:i + 2]
    cmd = args[0] if args else ""
    arg = args[1] if len(args) > 1 else None
    if cmd == "info":
        print(json.dumps(info()))
    elif cmd == "counts":
        print(json.dumps(counts()))
    elif cmd == "manifest" and arg:
        print(manifest(arg))
    elif cmd == "prepare-temp":
        print(json.dumps(prepare_temp()))
    elif cmd == "drop-temp":
        print(drop_temp())
    elif cmd == "busy":
        return busy()
    elif cmd == "swap":
        return swap()
    elif cmd == "verify" and arg:
        return verify(arg)
    elif cmd == "relink-audio":
        return relink_audio()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
