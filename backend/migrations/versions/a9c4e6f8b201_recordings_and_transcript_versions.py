"""recordings and transcript versions (multi-recording notes, step 4)

Adds only. No existing row or column is changed or dropped:

- recordings: one row per recording (take) of a role in a consultation, with
  its audio files.
- transcript_versions: every version of a recording's transcript. Insert only:
  a database trigger refuses any UPDATE or DELETE, so a version can never be
  changed or lost by the app.
- notes.conflicts: values two recordings disagree on, and who picked which.
- note_versions gets reason-independent context: recording_id, source_map,
  conflicts, created_by.

Backfill: every existing role transcript (sessions.transcript,
junior_transcript, nurse_transcript) and audio path becomes take 1 of that
role, with its lines copied into transcript_versions as source "legacy".
The old columns stay exactly as they are and the app keeps using them until
the next step. Audio files are not moved or renamed.

Revision ID: a9c4e6f8b201
Revises: f3a9c2d7e104
Create Date: 2026-12-08
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a9c4e6f8b201"
down_revision: Union[str, None] = "f3a9c2d7e104"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# role in recordings -> (transcript column, audio column) on sessions
LEGACY_COLUMNS = (
    ("senior_doctor", "transcript", "audio_path"),
    ("junior_doctor", "junior_transcript", "junior_audio_path"),
    ("nurse", "nurse_transcript", "nurse_audio_path"),
)


def upgrade() -> None:
    op.create_table(
        "recordings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        # RESTRICT: a consultation with recordings can never be deleted.
        sa.Column("session_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("sessions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("note_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("notes.id", ondelete="SET NULL"), nullable=True),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("take_no", sa.Integer(), nullable=False),
        sa.Column("take_key", sa.String(length=16)),
        sa.Column("recorded_by", sa.String(length=200)),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("duration_s", sa.Float()),
        sa.Column("audio_files", postgresql.JSONB(), nullable=False,
                  server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="recording"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint("role IN ('nurse', 'junior_doctor', 'senior_doctor')",
                           name="ck_recordings_role"),
        sa.CheckConstraint("status IN ('recording', 'finished', 'no_speech')",
                           name="ck_recordings_status"),
        sa.CheckConstraint("take_no >= 1", name="ck_recordings_take_no"),
        sa.UniqueConstraint("session_id", "role", "take_no", name="uq_recording_take"),
    )
    op.create_index("ix_recordings_session_id", "recordings", ["session_id"])
    op.create_index("ix_recordings_note_id", "recordings", ["note_id"])

    op.create_table(
        "transcript_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("recording_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("recordings.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("lines", postgresql.JSONB(), nullable=False),
        sa.Column("created_by", sa.String(length=200)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint("source IN ('live', 'batch', 'edited', 'legacy')",
                           name="ck_transcript_versions_source"),
        sa.CheckConstraint("version_no >= 1", name="ck_transcript_versions_no"),
        sa.UniqueConstraint("recording_id", "version_no", name="uq_transcript_version"),
    )
    op.create_index("ix_transcript_versions_recording_id", "transcript_versions", ["recording_id"])

    # Insert only, enforced by the database itself. (TRUNCATE, which only an
    # administrator would run, is not covered; the test suite uses it.)
    op.execute("""
        CREATE FUNCTION refuse_transcript_version_change() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'transcript versions are kept forever: % refused', TG_OP;
        END;
        $$ LANGUAGE plpgsql
    """)
    op.execute("""
        CREATE TRIGGER transcript_versions_insert_only
        BEFORE UPDATE OR DELETE ON transcript_versions
        FOR EACH ROW EXECUTE FUNCTION refuse_transcript_version_change()
    """)

    op.add_column("notes", sa.Column("conflicts", postgresql.JSONB(), nullable=False,
                                     server_default=sa.text("'{}'::jsonb")))

    op.add_column("note_versions", sa.Column(
        "recording_id", postgresql.UUID(as_uuid=True),
        sa.ForeignKey("recordings.id", ondelete="RESTRICT"), nullable=True))
    op.add_column("note_versions", sa.Column("source_map", postgresql.JSONB(), nullable=True))
    op.add_column("note_versions", sa.Column("conflicts", postgresql.JSONB(), nullable=True))
    op.add_column("note_versions", sa.Column("created_by", sa.String(length=200), nullable=True))

    # Backfill: each existing role transcript or audio file becomes take 1.
    # A transcript counts when it is a non-empty JSON array; anything else
    # (null, [], an old text value) still gets a recording row if there is
    # audio, and non-array JSON is copied as it is so nothing is left behind.
    for role, tcol, acol in LEGACY_COLUMNS:
        op.execute(f"""
            INSERT INTO recordings (session_id, note_id, role, take_no, started_at, ended_at,
                                    audio_files, status, created_at)
            SELECT s.id, s.note_id, '{role}', 1,
                   coalesce(s.created_at, now()), s.completed_at,
                   CASE WHEN s.{acol} IS NOT NULL AND s.{acol} <> ''
                        THEN jsonb_build_array(jsonb_build_object('path', s.{acol}, 'kind', 'legacy'))
                        ELSE '[]'::jsonb END,
                   CASE WHEN s.{tcol} IS NOT NULL AND s.{tcol} <> '[]'::jsonb
                             AND s.{tcol} <> 'null'::jsonb
                        THEN 'finished' ELSE 'no_speech' END,
                   now()
            FROM sessions s
            WHERE ((s.{tcol} IS NOT NULL AND s.{tcol} <> '[]'::jsonb AND s.{tcol} <> 'null'::jsonb)
                   OR (s.{acol} IS NOT NULL AND s.{acol} <> ''))
              AND NOT EXISTS (SELECT 1 FROM recordings r
                              WHERE r.session_id = s.id AND r.role = '{role}')
        """)
        op.execute(f"""
            INSERT INTO transcript_versions (recording_id, version_no, source, lines, created_at)
            SELECT r.id, 1, 'legacy', s.{tcol}, now()
            FROM recordings r JOIN sessions s ON s.id = r.session_id
            WHERE r.role = '{role}' AND r.take_no = 1
              AND s.{tcol} IS NOT NULL AND s.{tcol} <> '[]'::jsonb AND s.{tcol} <> 'null'::jsonb
              AND NOT EXISTS (SELECT 1 FROM transcript_versions v WHERE v.recording_id = r.id)
        """)


def downgrade() -> None:
    # Only removes what upgrade added. The transcripts are still in the old
    # session columns, which this migration never touched.
    op.drop_column("note_versions", "created_by")
    op.drop_column("note_versions", "conflicts")
    op.drop_column("note_versions", "source_map")
    op.drop_column("note_versions", "recording_id")
    op.drop_column("notes", "conflicts")
    op.execute("DROP TRIGGER IF EXISTS transcript_versions_insert_only ON transcript_versions")
    op.execute("DROP FUNCTION IF EXISTS refuse_transcript_version_change()")
    op.drop_index("ix_transcript_versions_recording_id", table_name="transcript_versions")
    op.drop_table("transcript_versions")
    op.drop_index("ix_recordings_note_id", table_name="recordings")
    op.drop_index("ix_recordings_session_id", table_name="recordings")
    op.drop_table("recordings")
