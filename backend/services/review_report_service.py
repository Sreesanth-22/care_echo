"""Structured advised tests & review date extraction for Upcoming Review Report (FR-105)."""

import re
from datetime import date, datetime, timedelta
from sqlalchemy.orm import Session as DBSession
from models.note import Note
from services import clock

_REL_RE = re.compile(r"\b(\d+)\s*(day|days|week|weeks|month|months)\b", re.IGNORECASE)
_ISO_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_DMY_RE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\b")


def resolve_review_date(raw_value: str | None, visit_date: date | None) -> str | None:
    """Resolve explicit or relative review date ('15 days', '1 month', '2026-12-15') to ISO YYYY-MM-DD."""
    if not raw_value or not str(raw_value).strip():
        return None
    text = str(raw_value).strip()

    m_iso = _ISO_RE.search(text)
    if m_iso:
        return m_iso.group(1)

    m_dmy = _DMY_RE.search(text)
    if m_dmy:
        d, m, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if y < 100:
            y += 2000
        try:
            return date(y, m, d).isoformat()
        except ValueError:
            pass

    base = visit_date or clock.today()
    m_rel = _REL_RE.search(text)
    if m_rel:
        qty = int(m_rel.group(1))
        unit = m_rel.group(2).lower()
        if unit.startswith("day"):
            return (base + timedelta(days=qty)).isoformat()
        if unit.startswith("week"):
            return (base + timedelta(weeks=qty)).isoformat()
        if unit.startswith("month"):
            return (base + timedelta(days=30 * qty)).isoformat()

    return None


def extract_advised_tests(field_values: dict) -> list[str]:
    """Combine structured tests and ticked investigations without duplicates."""
    seen, out = set(), []
    for key in ("tests", "investigations"):
        items = (field_values or {}).get(key) or []
        if not isinstance(items, list):
            continue
        for item in items:
            name = str(item).strip()
            if name and name.lower() not in seen:
                seen.add(name.lower())
                out.append(name)
    return out


def build_upcoming_reviews_report(db: DBSession, limit: int = 100) -> list[dict]:
    """Return structured upcoming review entries powered by review_date / follow_up and advised tests."""
    notes = db.query(Note).order_by(Note.visit_date.desc()).limit(limit).all()
    rows = []
    for n in notes:
        fv = n.field_values or {}
        raw_review = fv.get("review_date") or fv.get("follow_up")
        if raw_review in (None, "", "Not discussed"):
            raw_review = None
        resolved = resolve_review_date(raw_review, n.visit_date)
        advised_tests = extract_advised_tests(fv)
        if not raw_review and not advised_tests:
            continue
        rows.append({
            "note_id": str(n.id),
            "uhid": n.uhid,
            "template_id": n.template_id,
            "visit_date": n.visit_date.isoformat() if n.visit_date else None,
            "review_date_raw": raw_review,
            "resolved_review_date": resolved,
            "advised_tests": advised_tests,
            "medications_count": len(fv.get("medications") or []),
            "approved": bool(n.approvals),
        })
    return rows
