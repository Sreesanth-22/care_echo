import logging
from sqlalchemy import text as sa_text
from sqlalchemy.orm import Session as DBSession
from models.drug import Drug
from models.formulary_drug import FormularyDrug

logger = logging.getLogger(__name__)

_cache = {}
_hit_count = {}
REFRESH_EVERY = 10

_formulary_cache = None
_terms_hits = 0

def get_doctor_drugs(db: DBSession, doctor_name: str) -> list[dict]:
    _hit_count[doctor_name] = _hit_count.get(doctor_name, 0) + 1  #for cache hit tracking

    if doctor_name in _cache and _hit_count[doctor_name] % REFRESH_EVERY != 0:
        return _cache[doctor_name]


    rows = db.query(Drug.drug_name, Drug.chemical_name).filter(
        Drug.doctor_name == doctor_name
    ).all()

    result =  [
        {"drug_name": row.drug_name, "chemical_name": row.chemical_name}
        for row in rows
    ]

    _cache[doctor_name] = result
    return result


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