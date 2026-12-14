"""Turn real signed consultations into accuracy-test cases.

The senior doctor's signed form is taken as the right answer for the
transcripts recorded in that visit. Yes/No answers, vitals, options, drugs and
tests are filled in automatically. Free-text fields (complaints, findings,
diagnosis, advice) are left out of scoring and listed under "_signed_text":
add "mentions" for them by hand if you want them scored.

The cases contain real patient conversations, so they are written to
eval/cases_local/, which run_eval only reads with --include-local. Keep that
folder on the hospital machine; do not share or upload it.

    python -m eval.export_signed --limit 20
"""

import argparse
import json
import re
import sys
from pathlib import Path
from uuid import UUID

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from database import get_db  # noqa: E402
from models.note import Note  # noqa: E402
from models.session import Session  # noqa: E402
from services import template_service  # noqa: E402

_ROLE_ATTR = {"nurse": "nurse_transcript", "junior_doctor": "junior_transcript", "senior_doctor": "transcript"}


def _expected_for(field: dict, value):
    t = field.get("type")
    if value in (None, "", [], {}):
        return None
    if t == "boolean":
        return value if isinstance(value, bool) else None
    if t == "boolean_with_text":
        return {"answer": value.get("answer")} if isinstance(value, dict) and value.get("answer") is not None else None
    if t in ("radio_group", "checkbox_group"):
        return value
    if t == "list" and field.get("item_fields"):
        meds = []
        for row in value:
            name = str(row.get("drug") or "").strip()
            if not name:
                continue
            exp = {"drug": [re.split(r"[\s\-(]", name.lower())[0]]}
            nums = re.findall(r"\d+(?:\.\d+)?", name)
            if nums:
                exp["strength"] = nums[0]
            for t_ in ("morning", "afternoon", "evening", "night"):
                exp[t_] = bool(row.get(t_))
            if str(row.get("duration") or "").strip():
                exp["duration"] = [str(row["duration"]).strip().lower()]
            meds.append(exp)
        return meds or None
    if t == "list":
        items = [str(v).strip().lower() for v in value if str(v).strip()]
        return [[i] for i in items] or None
    if t == "text" and re.search(r"\d", str(value)) and field["key"] in (
            "temp", "pulse", "rr", "bp", "bp_lying", "bp_sitting", "bp_standing", "spo2", "height", "weight"):
        return str(value)
    return "FREE_TEXT"


def build_case(note: Note, sessions: list) -> dict | None:
    template = template_service.load_template(note.template_id)
    if template is None:
        return None
    transcripts = {}
    for role, attr in _ROLE_ATTR.items():
        for s in sessions:
            lines = getattr(s, attr) or []
            lines = [{"speaker": l.get("speaker"), "original": l.get("original") or l.get("translated") or "",
                      "translated": l.get("translated") or l.get("original") or ""}
                     for l in lines if isinstance(l, dict) and (l.get("original") or l.get("translated"))]
            if lines:
                transcripts.setdefault(role, []).extend(lines)
    if not transcripts:
        return None

    expected, optional, free = {}, [], {}
    for field in template_service.iter_fields(template):
        exp = _expected_for(field, (note.field_values or {}).get(field["key"]))
        if exp == "FREE_TEXT":
            optional.append(field["key"])
            free[field["key"]] = note.field_values[field["key"]]
        elif exp is not None:
            expected[field["key"]] = exp
    return {
        "id": f"uat_{str(note.id)[:8]}",
        "title": f"Signed UAT visit {note.visit_date}",
        "template_id": note.template_id,
        "transcripts": transcripts,
        "expected": expected,
        "optional": optional,
        "_signed_text": free,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--out", type=Path, default=HERE / "cases_local")
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)

    db = next(get_db())
    try:
        notes = (db.query(Note).filter(Note.approvals.has_key("SENIOR_DOCTOR"))
                 .order_by(Note.visit_date.desc()).limit(args.limit).all())
        written = 0
        for note in notes:
            ids = []
            for sid in note.session_ids or []:
                try:
                    ids.append(UUID(sid))
                except ValueError:
                    pass
            sessions = db.query(Session).filter(Session.id.in_(ids)).all() if ids else []
            case = build_case(note, sessions)
            if case is None:
                continue
            (args.out / f"{case['id']}.json").write_text(json.dumps(case, indent=1, ensure_ascii=False), encoding="utf-8")
            written += 1
        print(f"Wrote {written} case(s) to {args.out}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
