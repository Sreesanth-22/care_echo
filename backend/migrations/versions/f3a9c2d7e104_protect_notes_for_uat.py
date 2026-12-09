"""protect notes for UAT: signing status, signed copies, time zones, checks

Adds only. No row is deleted and no existing value is changed:

- notes.status ("draft" for every existing note, so all of them stay editable)
  and notes.signed_at. Notes signed from now on become "signed" and frozen.
- note_versions: a copy of each note as it was signed.
- The one-note-per-visit rule now counts open notes only, so a second visit the
  same day after sign-off gets its own note.
- created_at / completed_at / updated_at become timestamptz. Existing values
  were written by now() in the database's time zone, so they are read in that
  same zone: the instants do not move.
- Role and status checks on sessions, added NOT VALID (existing rows are not
  rewritten), and only when no existing row breaks them.

Revision ID: f3a9c2d7e104
Revises: e7f2b4c6d813
Create Date: 2026-12-05
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f3a9c2d7e104"
down_revision: Union[str, None] = "e7f2b4c6d813"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SESSION_CHECKS = (
    ("ck_sessions_role",
     "upper(role) IN ('NURSE', 'JUNIOR_DOCTOR', 'SENIOR_DOCTOR', 'DOCTOR', 'ADMIN')"),
    ("ck_sessions_status",
     "status IS NULL OR status IN ('started', 'transcribed', 'completed')"),
)

_TIMESTAMPS = (
    ("sessions", "created_at"),
    ("sessions", "completed_at"),
    ("notes", "created_at"),
    ("notes", "updated_at"),
)


def upgrade() -> None:
    op.add_column("notes", sa.Column("status", sa.String(length=20), nullable=False,
                                     server_default="draft"))
    op.add_column("notes", sa.Column("signed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint("ck_notes_status", "notes",
                               "status IN ('draft', 'signed', 'amended')")

    op.drop_constraint("uq_note_visit", "notes", type_="unique")
    op.create_index("uq_note_visit_open", "notes", ["uhid", "visit_date", "template_id"],
                    unique=True, postgresql_where=sa.text("status <> 'signed'"))

    op.create_table(
        "note_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("note_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("notes.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("uhid", sa.String(length=50), nullable=False),
        sa.Column("visit_date", sa.Date(), nullable=False),
        sa.Column("template_id", sa.String(length=100), nullable=False),
        sa.Column("field_values", postgresql.JSONB(), nullable=False),
        sa.Column("jr_field_values", postgresql.JSONB(), nullable=False),
        sa.Column("locked_fields", postgresql.JSONB(), nullable=False),
        sa.Column("term_picks", postgresql.JSONB(), nullable=False),
        sa.Column("approvals", postgresql.JSONB(), nullable=False),
        sa.Column("signed_by", sa.String(length=200)),
        sa.Column("signed_role", sa.String(length=20)),
        sa.Column("reason", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.UniqueConstraint("note_id", "version_no", name="uq_note_version"),
    )
    op.create_index("ix_note_versions_note_id", "note_versions", ["note_id"])

    for table, col in _TIMESTAMPS:
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN {col} TYPE timestamptz "
            f"USING {col} AT TIME ZONE current_setting('TimeZone')"
        )

    # A row that breaks a check can't be updated afterwards, even under NOT
    # VALID. So each check is only added when no existing row breaks it;
    # otherwise it is skipped (with a message) and nothing else changes.
    bind = op.get_bind()
    for name, cond in _SESSION_CHECKS:
        bad = bind.execute(sa.text(f"SELECT count(*) FROM sessions WHERE NOT ({cond})")).scalar()
        if bad:
            print(f"  skipped {name}: {bad} existing session row(s) have other values")
            continue
        op.execute(f"ALTER TABLE sessions ADD CONSTRAINT {name} CHECK ({cond}) NOT VALID")

    # Databases built before Alembic managed this table may lack the legacy
    # column the first migration created; the model declares it, so add it back
    # empty where missing. Nothing is dropped.
    op.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS drug_list jsonb")


def downgrade() -> None:
    op.execute("ALTER TABLE sessions DROP CONSTRAINT IF EXISTS ck_sessions_status")
    op.execute("ALTER TABLE sessions DROP CONSTRAINT IF EXISTS ck_sessions_role")
    for table, col in _TIMESTAMPS:
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN {col} TYPE timestamp "
            f"USING {col} AT TIME ZONE current_setting('TimeZone')"
        )
    op.drop_index("ix_note_versions_note_id", table_name="note_versions")
    op.drop_table("note_versions")
    op.drop_index("uq_note_visit_open", table_name="notes")
    # Fails if two open-or-signed notes now share a visit day; resolve those by
    # hand before downgrading.
    op.create_unique_constraint("uq_note_visit", "notes", ["uhid", "visit_date", "template_id"])
    op.drop_constraint("ck_notes_status", "notes", type_="check")
    op.drop_column("notes", "signed_at")
    op.drop_column("notes", "status")
