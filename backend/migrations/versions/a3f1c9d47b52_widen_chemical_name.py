"""widen chemical_name to text

Revision ID: a3f1c9d47b52
Revises: 310dbec37f77
"""
from alembic import op
import sqlalchemy as sa

revision = "a3f1c9d47b52"
down_revision = "310dbec37f77"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column(
        "drugs",
        "chemical_name",
        existing_type=sa.String(length=200),
        type_=sa.Text(),
        existing_nullable=True,
    )


def downgrade():
    op.alter_column(
        "drugs",
        "chemical_name",
        existing_type=sa.Text(),
        type_=sa.String(length=200),
        existing_nullable=True,
    )