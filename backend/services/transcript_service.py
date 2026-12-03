from sqlalchemy.orm import Session as DBSession
from models.session import Session


def save_transcript(db: DBSession, session_id, lines: list, role: str = "senior_doctor"):
    session = db.query(Session).filter(Session.id == session_id).first()
    if session:
        role_lower = (role or "senior_doctor").lower()
        if role_lower == "nurse":
            session.nurse_transcript = lines
        elif role_lower in ("junior", "junior_doctor"):
            session.junior_transcript = lines
        else:
            session.transcript = lines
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
