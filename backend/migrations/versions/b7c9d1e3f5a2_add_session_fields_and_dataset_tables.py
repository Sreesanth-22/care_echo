"""add session fields

Revision ID: b7c9d1e3f5a2
Revises: a2c7e91d3f45

Adds patient_name, custom_field_name, custom_field_value, nurse_audio_path,
nurse_transcript, junior_audio_path, and junior_transcript to sessions.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "b7c9d1e3f5a2"
down_revision = "a2c7e91d3f45"
branch_labels = None
depends_on = None

_SESSION_COLUMNS = (
    ("patient_name", sa.String(length=200)),
    ("custom_field_name", sa.String(length=100)),
    ("custom_field_value", sa.String(length=200)),
    ("nurse_audio_path", sa.Text()),
    ("nurse_transcript", postgresql.JSONB(astext_type=sa.Text())),
    ("junior_audio_path", sa.Text()),
    ("junior_transcript", postgresql.JSONB(astext_type=sa.Text())),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {col["name"] for col in inspector.get_columns("sessions")}

    for col_name, col_type in _SESSION_COLUMNS:
        if col_name not in existing_cols:
            op.add_column("sessions", sa.Column(col_name, col_type, nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_cols = {col["name"] for col in inspector.get_columns("sessions")}
    for col_name, _ in reversed(_SESSION_COLUMNS):
        if col_name in existing_cols:
            op.drop_column("sessions", col_name)
