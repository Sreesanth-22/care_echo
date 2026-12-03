"""Three-speaker diarization & role tagging (Doctor / Patient / Attendant / Staff/Background)."""

import re

_DOCTOR_CUES = re.compile(
    r"\b(take|tablet|mg|mcg|ecg|mri|ct\b|review|come\s+after|any\s+pain|any\s+sugar|"
    r"do\s+you\s+have|how\s+long|stop\s+taking|continue|prescribe|advised|diagnosis)\b|"
    r"(இருக்கா|உண்டா|வலிக்குதா|சாப்பிடுங்க|மாத்திரை|டெஸ்ட்)",
    re.IGNORECASE,
)

_ATTENDANT_CUES = re.compile(
    r"\b(he\s+has|she\s+has|my\s+father|my\s+mother|my\s+husband|my\s+wife|"
    r"his\s+pain|her\s+pain|they\s+have|patient\s+is\s+not|we\s+brought)\b|"
    r"(அவருக்கு|இவருக்கு|அவங்க|இவங்க|அப்பாவுக்கு|அம்மாவுக்கு)",
    re.IGNORECASE,
)

_STAFF_BACKGROUND_CUES = re.compile(
    r"\b(discharge\s+advice|next\s+patient|bed\s+number|opd\s+token|billing|ward\s+boy|sister\s+call)\b|"
    r"(டிஸ்சார்ஜ்\s+அட்வைஸ்|அடுத்த\s+பேஷன்ட்)",
    re.IGNORECASE,
)


def classify_speaker_roles(lines: list[dict]) -> dict[str, str]:
    """Score each diarized speaker ID across turns to tag Doctor / Patient / Attendant / Staff."""
    scores: dict[str, dict[str, int]] = {}
    for line in lines or []:
        spk = str(line.get("speaker") or "").strip()
        if not spk:
            continue
        text = f"{line.get('original') or ''} {line.get('translated') or ''}".strip()
        bucket = scores.setdefault(spk, {"Doctor": 0, "Patient": 0, "Attendant": 0, "Staff/Background": 0})
        if _STAFF_BACKGROUND_CUES.search(text):
            bucket["Staff/Background"] += 3
        if _DOCTOR_CUES.search(text):
            bucket["Doctor"] += 2
        if _ATTENDANT_CUES.search(text):
            bucket["Attendant"] += 2
        if re.search(r"\b(i\s+have|i\s+feel|my\s+chest|i\s+am|i\s+get)\b|எனக்கு", text, re.IGNORECASE):
            bucket["Patient"] += 2

    roles: dict[str, str] = {}
    for spk, bucket in scores.items():
        best_role, best_score = max(bucket.items(), key=lambda kv: kv[1])
        roles[spk] = best_role if best_score > 0 else "Speaker"
    return roles


def format_diarized_transcript(lines: list[dict]) -> str:
    """Format transcript lines with [Speaker X / Role] prefixes when diarization is present."""
    role_map = classify_speaker_roles(lines)
    formatted = []
    for line in lines or []:
        orig = (line.get("original") or "").strip()
        trans = (line.get("translated") or "").strip()
        if orig and trans and orig.casefold() != trans.casefold():
            body = f"{orig} | {trans}"
        else:
            body = orig or trans
        if not body:
            continue
        spk = str(line.get("speaker") or "").strip()
        if spk:
            role_label = role_map.get(spk, "Speaker")
            formatted.append(f"[Speaker {spk} / {role_label}] {body}")
        else:
            formatted.append(body)
    return "\n".join(formatted)


def format_display_lines(lines: list[dict] | None, field: str = "original") -> str:
    """Format transcript lines for UI display, prefixing 'Speaker X: ' when diarized."""
    out = []
    for l in lines or []:
        text = (l.get(field) or "").strip()
        if not text:
            continue
        spk = str(l.get("speaker") or "").strip()
        if spk and not re.match(r"^Speaker\s+\S+:", text, re.IGNORECASE):
            out.append(f"Speaker {spk}: {text}")
        else:
            out.append(text)
    return "\n".join(out)
