"""one row per drug_name

Revision ID: f1b8d24a6c93
Revises: e5a7c31b9f02

e5a7c31b9f02 removed byte-identical rows. This goes further: where a brand name
appears more than once with a *different* chemical_name, only the lowest id
survives. Most of those pairs are transcription noise in the source import
("METHYL SULPHONYL" vs "METHYL SULPHONYLl", "THERABAND" vs "THERA BAND"), but a
few are genuinely different formulations sharing a brand -- CLOMISAVE PLUS and
ANTI SNAKE VENOM among them -- so the surviving chemical_name is arbitrary for
those. Matching only ever reads drug_name and chemical_name as vocabulary
entries, so this cannot change which drug a name resolves to; it only changes
which chemical string is stored alongside it.

The dropped rows were exported to formulary_same_name_removed.csv before the
migration ran.
"""
from alembic import op

revision = "f1b8d24a6c93"
down_revision = "e5a7c31b9f02"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        DELETE FROM formulary_drugs a
         WHERE a.id > (SELECT MIN(b.id) FROM formulary_drugs b
                        WHERE b.drug_name = a.drug_name)
    """)
    op.execute("""
        DELETE FROM drugs a
         WHERE a.id > (SELECT MIN(b.id) FROM drugs b
                        WHERE b.doctor_name = a.doctor_name
                          AND b.drug_name = a.drug_name)
    """)

    # Supersedes the (name, chemical_name) guards -- name alone is now unique.
    op.execute("DROP INDEX IF EXISTS uq_formulary_drug")
    op.execute("DROP INDEX IF EXISTS uq_doctor_drug")
    op.execute("CREATE UNIQUE INDEX uq_formulary_drug_name ON formulary_drugs (drug_name)")
    op.execute("CREATE UNIQUE INDEX uq_doctor_drug_name ON drugs (doctor_name, drug_name)")


def downgrade():
    op.execute("DROP INDEX IF EXISTS uq_doctor_drug_name")
    op.execute("DROP INDEX IF EXISTS uq_formulary_drug_name")
    op.execute("""
        CREATE UNIQUE INDEX uq_formulary_drug
            ON formulary_drugs (drug_name, COALESCE(chemical_name, ''))
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_doctor_drug
            ON drugs (doctor_name, drug_name, COALESCE(chemical_name, ''))
    """)
