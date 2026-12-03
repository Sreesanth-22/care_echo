"""drop dataset tables and add draft fields to notes

Revision ID: c8d2e4f6a1b9
Revises: b7c9d1e3f5a2

Removes Dataset Studio tables and adds jr_field_values, locked_fields,
source_map, and ambiguities JSONB columns to notes for continuous draft
generation, manual edit locking, cursor-to-transcript provenance, and
Jr vs Sr doctor diff tracking.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "c8d2e4f6a1b9"
down_revision = "b7c9d1e3f5a2"
branch_labels = None
depends_on = None

_DATASET_TABLES_DROP_ORDER = (
    "annotation_reviews",
    "dataset_items",
    "clinical_note_references",
    "clinical_annotations",
    "terminology_annotations",
    "audio_transcripts",
    "audio_corpus_recordings",
    "dataset_splits",
    "datasets",
)

_NOTE_COLUMNS = (
    ("jr_field_values", postgresql.JSONB(astext_type=sa.Text()), "'{}'::jsonb"),
    ("locked_fields", postgresql.JSONB(astext_type=sa.Text()), "'[]'::jsonb"),
    ("source_map", postgresql.JSONB(astext_type=sa.Text()), "'{}'::jsonb"),
    ("ambiguities", postgresql.JSONB(astext_type=sa.Text()), "'{}'::jsonb"),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    for table_name in _DATASET_TABLES_DROP_ORDER:
        if table_name in existing_tables:
            op.drop_table(table_name)

    existing_note_cols = {col["name"] for col in inspector.get_columns("notes")}
    for col_name, col_type, server_default in _NOTE_COLUMNS:
        if col_name not in existing_note_cols:
            op.add_column(
                "notes",
                sa.Column(
                    col_name,
                    col_type,
                    nullable=False,
                    server_default=sa.text(server_default),
                ),
            )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_note_cols = {col["name"] for col in inspector.get_columns("notes")}
    for col_name, _, _ in reversed(_NOTE_COLUMNS):
        if col_name in existing_note_cols:
            op.drop_column("notes", col_name)
