import re

# Rapid-fire yes/no checklist items ("DM yes, HT yes, DLP yes") get mangled by
# STT: the trailing "yes" merges into the abbreviation ("DMS", "DLPS"), or the
# abbreviation itself drifts a letter ("HT" -> "HD" -> "HDS"), or Tamil-script
# transliterates "yes" phonetically as "எஸ்" instead of transcribing the English
# word. All three are the same underlying answer — restore it as "<abbrev> Yes".
_CARDIAC_ABBREVS = ("DM", "HT", "DLP", "MI", "CVA", "COPD", "CRF")

_ABBREV_YES_PATTERN = re.compile(
    rf"\b({'|'.join(_CARDIAC_ABBREVS)})'?s\b", re.IGNORECASE
)

# Exact known mutations that don't fit the generic suffix pattern above
# (e.g. a letter substitution, not just a merged trailing "s").
_ABBREV_YES_EXACT = {
    "hds": "HT Yes",
}

_TAMIL_YES_TOKEN = "எஸ்"


def _fix_yes_no_merges(text: str) -> str:
    text = text.replace(_TAMIL_YES_TOKEN, "Yes")
    text = _ABBREV_YES_PATTERN.sub(lambda m: f"{m.group(1).upper()} Yes", text)
    for garbled, fixed in _ABBREV_YES_EXACT.items():
        text = re.sub(rf"\b{garbled}\b", fixed, text, flags=re.IGNORECASE)
    return text


_FILLERS = [
    r"\bum\b", r"\buh\b", r"\bah\b", r"\beh\b",
    r"\bhmm\b", r"\bohh?\b", r"\bumm\b", r"\buhh\b",
    r"\bokay so\b", r"\bokay\b(?=\s*,)", r"\bokey\b",
    r"\byou know\b", r"\blike\b(?=\s*,)", r"\bI mean\b",
    r"\bso+\b(?=\s*,)", r"\bbasically\b", r"\bactually\b",
    r"\bright\b(?=\s*,)", r"\byeah\b(?=\s*,)",
    r"\balright\s*so\b", r"\blet me see\b",
]

_PATTERN = re.compile("|".join(_FILLERS), re.IGNORECASE)


# Common medical colloquialisms and abbreviations mapped to standard medical terminology
_MEDICAL_NORMALIZATIONS = {
    # Tamil / Indian colloquial expressions
    r"\bnenju\s*vali\b": "chest pain",
    r"\bmarchal\s*vali\b": "chest pain",
    r"\bmoochu\s*thinaval\b": "dyspnea",
    r"\bmoochu\s*vaanguthu\b": "shortness of breath",
    r"\bthalai\s*vali\b": "headache",
    r"\bthalai\s*suthal\b": "dizziness",
    r"\bmayakkam\b": "syncope",
    r"\bkaal\s*veekkam\b": "pedal edema",
    r"\bkai\s*kaal\s*veekkam\b": "peripheral edema",
    r"\bvayiru\s*vali\b": "abdominal pain",
    r"\bvandhi\b": "vomiting",
    r"\bbhedhi\b": "diarrhea",
    r"\bpathattam\b": "palpitations",
    r"\bkashtama\s*irukku\b": "discomfort",
    # Abbreviations & terms
    r"\bsugar\b": "diabetes mellitus",
    r"\bpressure\b": "hypertension",
    r"\bhigh\s*bp\b": "hypertension",
    r"\blow\s*bp\b": "hypotension",
    r"\bheart\s*attack\b": "myocardial infarction",
    r"\bstroke\b": "cerebrovascular accident",
    r"\bkidney\s*problem\b": "chronic kidney disease",
    r"\bfit\s*problem\b": "epilepsy/seizure disorder",
    r"\bduration\s*two\s*days\b": "duration of 2 days",
    r"\btwo\s*days-?ah\b": "for 2 days",
}


def normalize_medical_terms(text: str) -> str:
    """Normalize colloquial expressions, Tamil medical slang, and abbreviations to standard medical English."""
    if not text:
        return ""
    normalized = text
    for pattern, replacement in _MEDICAL_NORMALIZATIONS.items():
        normalized = re.sub(pattern, replacement, normalized, flags=re.IGNORECASE)
    # Tidy spacing and commas
    normalized = re.sub(r"\s*,\s*", ", ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def clean_transcript(text: str) -> str:
    cleaned = _fix_yes_no_merges(text)
    cleaned = _PATTERN.sub("", cleaned)
    cleaned = re.sub(r"\s*,\s*(?=[,.])", "", cleaned)
    cleaned = re.sub(r"([.!?])\s*,\s*", r"\1 ", cleaned)
    cleaned = re.sub(r"^[\s,.]+", "", cleaned)
    cleaned = re.sub(r" {2,}", " ", cleaned)
    return cleaned.strip()