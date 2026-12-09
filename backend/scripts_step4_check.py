"""Counts before and after the step 4 migration (recordings tables).

    python scripts_step4_check.py before   # saves counts to step4_counts.json
    python scripts_step4_check.py after    # compares; exits 1 on any problem

After the migration it also checks that every role transcript and audio path
was copied as take 1, with identical lines, and that transcript versions are
protected by the database.
"""
import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

from config import DATABASE_URL

SAVED = Path(__file__).parent / "step4_counts.json"

LEGACY = (("senior_doctor", "transcript", "audio_path"),
          ("junior_doctor", "junior_transcript", "junior_audio_path"),
          ("nurse", "nurse_transcript", "nurse_audio_path"))


def _has_lines(col):
    return f"({col} IS NOT NULL AND {col} <> '[]'::jsonb AND {col} <> 'null'::jsonb)"


def _has_audio(col):
    return f"({col} IS NOT NULL AND {col} <> '')"


QUERIES = {
    "notes": "SELECT count(*) FROM notes",
    "sessions": "SELECT count(*) FROM sessions",
    "note_versions": "SELECT count(*) FROM note_versions",
    "notes_signed": "SELECT count(*) FROM notes WHERE status = 'signed'",
    "notes_with_field_values": "SELECT count(*) FROM notes WHERE field_values <> '{}'::jsonb",
    "role_transcripts": "SELECT " + " + ".join(
        f"(SELECT count(*) FROM sessions WHERE {_has_lines(t)})" for _, t, _ in LEGACY),
    "role_takes": "SELECT " + " + ".join(
        f"(SELECT count(*) FROM sessions WHERE {_has_lines(t)} OR {_has_audio(a)})"
        for _, t, a in LEGACY),
}


def counts(conn) -> dict:
    return {k: conn.execute(text(q)).scalar() for k, q in QUERIES.items()}


def after_checks(conn) -> list[str]:
    problems = []
    for role, tcol, acol in LEGACY:
        missing = conn.execute(text(f"""
            SELECT count(*) FROM sessions s
            WHERE ({_has_lines('s.' + tcol)} OR {_has_audio('s.' + acol)})
              AND NOT EXISTS (SELECT 1 FROM recordings r
                              WHERE r.session_id = s.id AND r.role = '{role}' AND r.take_no = 1)
        """)).scalar()
        if missing:
            problems.append(f"{missing} {role} take(s) not copied")
        differ = conn.execute(text(f"""
            SELECT count(*) FROM sessions s
            JOIN recordings r ON r.session_id = s.id AND r.role = '{role}' AND r.take_no = 1
            LEFT JOIN transcript_versions v ON v.recording_id = r.id AND v.version_no = 1
            WHERE {_has_lines('s.' + tcol)} AND (v.lines IS DISTINCT FROM s.{tcol})
        """)).scalar()
        if differ:
            problems.append(f"{differ} {role} transcript(s) copied with different lines")
    trigger = conn.execute(text(
        "SELECT count(*) FROM pg_trigger WHERE tgname = 'transcript_versions_insert_only'")).scalar()
    if not trigger:
        problems.append("insert-only protection on transcript_versions is missing")
    return problems


def main() -> int:
    stage = sys.argv[1] if len(sys.argv) > 1 else "before"
    with create_engine(DATABASE_URL).connect() as conn:
        now = counts(conn)
        print(f"{stage}: {now}")
        if stage == "before":
            SAVED.write_text(json.dumps(now))
            return 0
        was = json.loads(SAVED.read_text())
        problems = [f"{k}: {was[k]} before, {now.get(k, 0)} after"
                    for k in was if now.get(k, 0) < was[k]]
        problems += after_checks(conn)
        recs = conn.execute(text("SELECT role, count(*) FROM recordings GROUP BY role")).fetchall()
        vers = conn.execute(text("SELECT count(*) FROM transcript_versions")).scalar()
        print("recordings by role:", dict(recs), "| transcript versions:", vers,
              f"(expected {now['role_takes']} recordings, {now['role_transcripts']} versions)")
        if problems:
            print("PROBLEMS:")
            for p in problems:
                print("  -", p)
            print("Restore from the backup before using the app.")
            return 1
        print("OK: nothing lost, every transcript copied as take 1, versions protected.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
