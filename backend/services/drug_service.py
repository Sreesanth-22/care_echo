import logging
from sqlalchemy.orm import Session as DBSession
from models.formulary_drug import FormularyDrug

logger = logging.getLogger(__name__)

_formulary_cache = None
_terms_hits = 0

def get_formulary_drugs(db: DBSession) -> list[dict]:
    """Hospital-wide formulary (~9k drugs) — cached in memory since it rarely changes."""
    global _formulary_cache
    if _formulary_cache is not None:
        return _formulary_cache

    rows = db.query(FormularyDrug.drug_name, FormularyDrug.chemical_name).all()
    _formulary_cache = [
        {"drug_name": row.drug_name, "chemical_name": row.chemical_name}
        for row in rows
    ]
    return _formulary_cache