"""store clinicians' term picks per note (neurology correction layer)

notes.term_picks holds, per form field, what a clinician chose for an unclear
term: {field_key: {span_key: {"term_id": ..., "keep": bool, "by": ..., "at": ...}}}.
Picks apply to that note only.

Revision ID: e7f2b4c6d813
Revises: d5e1a7c3b902
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "e7f2b4c6d813"
down_revision: Union[str, None] = "d5e1a7c3b902"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("notes", sa.Column("term_picks", postgresql.JSONB(), nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("notes", "term_picks")
