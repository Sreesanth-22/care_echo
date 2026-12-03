"""add audio_path to sessions

Revision ID: a2c7e91d3f45
Revises: f1b8d24a6c93

Where this session's recording was archived. Nullable: sessions predating the
archive have none, and a session whose transcode failed keeps its raw file
under a different name.
"""
from alembic import op
import sqlalchemy as sa

revision = "a2c7e91d3f45"
down_revision = "f1b8d24a6c93"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sessions", sa.Column("audio_path", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("sessions", "audio_path")
