"""link sessions to their note; track live-draft progress

Notes were looked up by (uhid, template_id, today), so once the date changed a
consultation lost its note: PDF export 404'd and a next-day edit started an
empty note. Sessions now carry note_id. Existing rows are linked from
notes.session_ids.

notes.draft_progress records, per role, how far through the transcript the live
draft has read, so a failed draft cycle is retried instead of skipped.

Revision ID: d5e1a7c3b902
Revises: c8d2e4f6a1b9
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "d5e1a7c3b902"
down_revision: Union[str, None] = "c8d2e4f6a1b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("note_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key("sessions_note_id_fkey", "sessions", "notes", ["note_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_sessions_note_id", "sessions", ["note_id"])
    op.add_column(
        "notes",
        sa.Column("draft_progress", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    # Link existing consultations to the note that already lists them. Where a
    # session appears in more than one note, take the most recent visit.
    op.execute(
        """
        UPDATE sessions s
           SET note_id = n.id
          FROM (
                SELECT DISTINCT ON (sid) sid, id
                  FROM notes, jsonb_array_elements_text(session_ids) AS sid
                 ORDER BY sid, visit_date DESC, updated_at DESC
               ) n
         WHERE s.id::text = n.sid
        """
    )


def downgrade() -> None:
    op.drop_column("notes", "draft_progress")
    op.drop_index("ix_sessions_note_id", table_name="sessions")
    op.drop_constraint("sessions_note_id_fkey", "sessions", type_="foreignkey")
    op.drop_column("sessions", "note_id")
