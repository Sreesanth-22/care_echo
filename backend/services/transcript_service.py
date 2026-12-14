import re
from sqlalchemy.orm import Session as DBSession
from models.session import Session

# Indian script blocks, Devanagari through Malayalam (Tamil, Telugu, Kannada,
# Malayalam, Hindi and others). A line holding one was not (fully) spoken in
# English. Checking only Tamil let untranslated Telugu or Malayalam lines pass
# into the English column unflagged.
_INDIC_RE = re.compile(r"[\u0900-\u0D7F]")


def needs_translation(original: str | None, translated: str | None) -> bool:
    """True when a line has Indian-language text but no usable English
    translation: either nothing came back, or the 'translation' is the
    original text itself.

    The draft reads the English side, and used to fall back to the original
    text silently, so a dropped translation looked like any other line.
    """
    orig = (original or "").strip()
    trans = (translated or "").strip()
    if not orig or not _INDIC_RE.search(orig):
        return False
    return not trans or trans == orig


def mark_translation(line: dict) -> dict:
    """Set or clear `translation_failed` on a transcript line, in place."""
    if needs_translation(line.get("original"), line.get("translated")):
        line["translation_failed"] = True
    else:
        line.pop("translation_failed", None)
    return line


def save_transcript(db: DBSession, session_id, lines: list, role: str = "senior_doctor",
                    commit: bool = True):
    session = db.query(Session).filter(Session.id == session_id).first()
    if session:
        role_lower = (role or "senior_doctor").lower()
        if role_lower == "nurse":
            session.nurse_transcript = lines
        elif role_lower in ("junior", "junior_doctor"):
            session.junior_transcript = lines
        else:
            session.transcript = lines
        if commit:
            db.commit()


def lines_from_text(text: str) -> list:
    """A pasted transcript as session transcript lines: one line per non-blank
    row of text. There is no speech-to-text here, so no translation — the same
    text sits in both halves and the prompt sends it once."""
    return [
        {"original": row, "translated": row}
        for row in (r.strip() for r in text.splitlines())
        if row
    ]


def lines_from_pair(original_text: str, english_text: str = None) -> list:
    """Build transcript lines from original text and separate English translation text."""
    orig_rows = [r.strip() for r in (original_text or "").splitlines() if r.strip()]
    eng_rows = [r.strip() for r in (english_text or "").splitlines() if r.strip()]

    if not orig_rows and not eng_rows:
        return []
    if not orig_rows:
        return [{"original": r, "translated": r} for r in eng_rows]
    if not eng_rows:
        return [{"original": r, "translated": ""} for r in orig_rows]

    # Map aligned rows
    lines = []
    full_eng = " ".join(eng_rows)
    for i, orig in enumerate(orig_rows):
        trans = eng_rows[i] if i < len(eng_rows) else ""
        lines.append({"original": orig, "translated": trans or (full_eng if i == 0 else "")})
    return lines


def role_lines(session, role: str) -> list:
    """The transcript lines saved on the session for one role (a copy)."""
    role_lower = (role or "senior_doctor").lower()
    if "nurse" in role_lower:
        lines = getattr(session, "nurse_transcript", None)
    elif "junior" in role_lower:
        lines = getattr(session, "junior_transcript", None)
    else:
        lines = getattr(session, "transcript", None)
    return [dict(l) for l in (lines or []) if isinstance(l, dict)]
