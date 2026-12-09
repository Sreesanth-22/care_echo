"""Counts before and after the Phase 1 migration, to prove no row was lost.

    python scripts_phase1_check.py before   # saves counts to phase1_counts.json
    python scripts_phase1_check.py after    # compares; exits 1 if any count dropped
"""
import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

from config import DATABASE_URL

SAVED = Path(__file__).parent / "phase1_counts.json"
QUERIES = {
    "notes": "SELECT count(*) FROM notes",
    "sessions": "SELECT count(*) FROM sessions",
    "notes_signed_by_senior": "SELECT count(*) FROM notes WHERE approvals ? 'SENIOR_DOCTOR'",
    "notes_with_field_values": "SELECT count(*) FROM notes WHERE field_values <> '{}'::jsonb",
}


def counts(conn) -> dict:
    return {k: conn.execute(text(q)).scalar() for k, q in QUERIES.items()}


def main() -> int:
    stage = sys.argv[1] if len(sys.argv) > 1 else "before"
    with create_engine(DATABASE_URL).connect() as conn:
        now = counts(conn)
        print(f"{stage}: {now}")
        if stage == "before":
            print("database time zone:", conn.execute(text("SHOW timezone")).scalar())
            SAVED.write_text(json.dumps(now))
            return 0
        was = json.loads(SAVED.read_text())
        lost = {k: (was[k], now[k]) for k in was if now.get(k, 0) < was[k]}
        status = conn.execute(text("SELECT status, count(*) FROM notes GROUP BY status")).fetchall()
        print("notes by status:", dict(status))
        if lost:
            print("ROWS MISSING (before, after):", lost)
            print("Restore from the backup before using the app.")
            return 1
        print("OK: no notes or sessions lost.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
