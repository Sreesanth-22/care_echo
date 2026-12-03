"""Post-fill 'Mentioned-but-Missing' verification against source transcript/notes."""

import re

_PROCEDURE_PATTERNS = [
    ("Nerve block", re.compile(r"\bnerve\s+block\b", re.IGNORECASE)),
    ("Angioplasty / PCI", re.compile(r"\b(?:angioplasty|pci)\b", re.IGNORECASE)),
    ("CABG", re.compile(r"\bcabg\b", re.IGNORECASE)),
    ("Stent", re.compile(r"\bstent(?:ing)?\b", re.IGNORECASE)),
    ("Pacemaker", re.compile(r"\bpacemaker\b", re.IGNORECASE)),
    ("Dialysis", re.compile(r"\bdialysis\b", re.IGNORECASE)),
    ("Physiotherapy", re.compile(r"\bphysiotherapy\b", re.IGNORECASE)),
    ("Nebulization", re.compile(r"\bnebuli[sz]ation\b", re.IGNORECASE)),
    ("Endoscopy", re.compile(r"\bendoscopy\b", re.IGNORECASE)),
    ("Ablation", re.compile(r"\bablation\b", re.IGNORECASE)),
    ("Biopsy", re.compile(r"\bbiopsy\b", re.IGNORECASE)),
    ("Catheterization", re.compile(r"\bcatheteri[sz]ation\b", re.IGNORECASE)),
    ("Intubation", re.compile(r"\bintubation\b", re.IGNORECASE)),
    ("Injection", re.compile(r"\binjection\b", re.IGNORECASE)),
]

_EXAM_PATTERNS = [
    ("Auscultation", re.compile(r"\bauscultat(?:e|ion)\b", re.IGNORECASE)),
    ("Palpation", re.compile(r"\bpalpat(?:e|ion)\b", re.IGNORECASE)),
    ("Percussion", re.compile(r"\bpercussion\b", re.IGNORECASE)),
    ("Fundoscopy", re.compile(r"\bfundoscopy\b", re.IGNORECASE)),
    ("Neurological exam", re.compile(r"\bneurological\s+exam(?:ination)?\b", re.IGNORECASE)),
    ("Deep tendon reflexes", re.compile(r"\b(?:reflexes|dtr)\b", re.IGNORECASE)),
    ("Heart murmur", re.compile(r"\bmurmur\b", re.IGNORECASE)),
    ("Crackles / crepitations", re.compile(r"\b(?:crackles|crepitations|creps)\b", re.IGNORECASE)),
    ("Wheeze", re.compile(r"\bwheeze\b", re.IGNORECASE)),
    ("Tenderness", re.compile(r"\btenderness\b", re.IGNORECASE)),
    ("Pedal edema", re.compile(r"\bpedal\s+edema\b", re.IGNORECASE)),
]

_DURATION_RX_RE = re.compile(
    r"(?:tablet|tab|cap|capsule|syrup|course|medicine|medication|drug|take|continue|rx|மாத்திரை)"
    r"[^.\n]{0,45}?\b(\d+\s*[- ]?(?:day|days|week|weeks|month|months)(?:\s+course)?)\b",
    re.IGNORECASE,
)


def _flatten_values(field_values: dict, keys: tuple[str, ...]) -> str:
    parts = []
    for k in keys:
        v = (field_values or {}).get(k)
        if not v:
            continue
        if isinstance(v, list):
            for item in v:
                if isinstance(item, dict):
                    parts.append(" ".join(str(x) for x in item.values() if x))
                else:
                    parts.append(str(item))
        elif isinstance(v, dict):
            parts.append(" ".join(str(x) for x in v.values() if x))
        else:
            parts.append(str(v))
    return " ".join(parts).lower()


def verify_populated_fields(source_text: str, field_values: dict) -> list[dict]:
    """Compare source transcript/notes against populated fields and flag missed clinical items."""
    text = (source_text or "").strip()
    if not text:
        return []

    warnings: list[dict] = []

    procedure_haystack = _flatten_values(
        field_values,
        (
            "provisional_diagnosis",
            "findings",
            "present_complaints",
            "other_instructions",
            "tests",
            "admission_reason",
            "new_complaints_diagnosis",
            "plan",
            "assessment",
        ),
    )
    for label, pat in _PROCEDURE_PATTERNS:
        m = pat.search(text)
        if m and not pat.search(procedure_haystack):
            warnings.append({
                "category": "procedure",
                "label": f"Unmapped therapeutic procedure: {label}",
                "mention": m.group(0),
                "target_field": "other_instructions",
            })

    exam_haystack = _flatten_values(
        field_values,
        ("findings", "signs_and_symptoms", "objective", "present_complaints"),
    )
    for label, pat in _EXAM_PATTERNS:
        m = pat.search(text)
        if m and not pat.search(exam_haystack):
            warnings.append({
                "category": "clinical_exam",
                "label": f"Unmapped clinical exam action/finding: {label}",
                "mention": m.group(0),
                "target_field": "findings",
            })

    meds = (field_values or {}).get("medications") or []
    med_durations = " ".join(
        str(m.get("duration") or "") for m in meds if isinstance(m, dict)
    ).lower()
    instr_haystack = _flatten_values(field_values, ("other_instructions", "plan"))

    for m in _DURATION_RX_RE.finditer(text):
        dur_phrase = m.group(1).strip()
        num_match = re.search(r"\d+", dur_phrase)
        num_token = num_match.group(0) if num_match else dur_phrase.lower()
        if num_token not in med_durations and dur_phrase.lower() not in instr_haystack:
            warnings.append({
                "category": "duration_only_rx",
                "label": f"Spoken prescription duration not mapped: {dur_phrase}",
                "mention": m.group(0).strip(),
                "target_field": "medications",
            })

    if isinstance(meds, list):
        for row in meds:
            if isinstance(row, dict) and (row.get("drug") or "").strip() and not (row.get("duration") or "").strip():
                warnings.append({
                    "category": "duration_only_rx",
                    "label": f"Medication '{row['drug']}' has no duration specified",
                    "mention": row["drug"],
                    "target_field": "medications",
                })

    return warnings
