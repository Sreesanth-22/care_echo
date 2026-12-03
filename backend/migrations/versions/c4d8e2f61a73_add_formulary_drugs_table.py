"""add formulary_drugs table

Revision ID: c4d8e2f61a73
Revises: a3f1c9d47b52
"""
from alembic import op
import sqlalchemy as sa

revision = "c4d8e2f61a73"
down_revision = "a3f1c9d47b52"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "formulary_drugs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("drug_name", sa.Text(), nullable=False),
        sa.Column("chemical_name", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("formulary_drugs")
