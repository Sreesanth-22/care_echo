"""dedupe drug tables and stop duplicates coming back

Revision ID: e5a7c31b9f02
Revises: c4d8e2f61a73

The import that seeded these tables had no uniqueness guard, so the same row
could land more than once. Vocabulary building already collapses them
(build_vocabulary uses setdefault), so this is not a correctness fix -- it keeps
the source data honest and stops a re-import multiplying rows again.

Only exact duplicates are removed. Rows sharing a drug_name but carrying a
different chemical_name are left alone: some are typos, some are genuinely
different formulations, and telling them apart is a clinical judgement, not a
migration's job.

chemical_name is nullable and Postgres treats NULLs as distinct, so the
constraint is a unique index over coalesce(chemical_name, '') -- otherwise two
rows with a null chemical name would still slip through.
"""
from alembic import op

revision = "e5a7c31b9f02"
down_revision = "c4d8e2f61a73"
branch_labels = None
depends_on = None


def upgrade():
    # Keep the lowest id of each duplicate group.
    op.execute("""
        DELETE FROM formulary_drugs a
         USING formulary_drugs b
         WHERE a.id > b.id
           AND a.drug_name = b.drug_name
           AND COALESCE(a.chemical_name, '') = COALESCE(b.chemical_name, '')
    """)
    op.execute("""
        DELETE FROM drugs a
         USING drugs b
         WHERE a.id > b.id
           AND a.doctor_name = b.doctor_name
           AND a.drug_name = b.drug_name
           AND COALESCE(a.chemical_name, '') = COALESCE(b.chemical_name, '')
    """)

    op.execute("""
        CREATE UNIQUE INDEX uq_formulary_drug
            ON formulary_drugs (drug_name, COALESCE(chemical_name, ''))
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_doctor_drug
            ON drugs (doctor_name, drug_name, COALESCE(chemical_name, ''))
    """)


def downgrade():
    # The deleted rows are not recoverable here; only the guard is dropped.
    op.execute("DROP INDEX IF EXISTS uq_doctor_drug")
    op.execute("DROP INDEX IF EXISTS uq_formulary_drug")
