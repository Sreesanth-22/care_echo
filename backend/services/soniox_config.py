import json
import logging
from pathlib import Path
from soniox.realtime import RealtimeSTTConfig
from soniox.types.api import (
    TranslationConfig,
    StructuredContext,
    StructuredContextGeneralItem,
    StructuredContextTranslationTerm,
    CreateTranscriptionConfig,
)

logger = logging.getLogger(__name__)

CONTEXTS_DIR = Path(__file__).parent.parent / "data" / "contexts"

# Soniox caps context at 8,000 tokens (~10,000 characters) and returns an error
# rather than truncating, so stay under it with room to spare. The doctor's drug
# list is the only section that grows without bound, so it is the one we trim.
CONTEXT_CHAR_BUDGET = 9000

# Realtime language identification is token-level but biased toward sentence
# coherence, so a consultation that opens in Tamil tends to stay locked in Tamil
# even once the doctor switches to English. These two keys are the documented
# lever for that (Context -> Improving language detection).
#
# Keep this language-neutral: naming only Tamil here made Soniox transcribe a
# Telugu consultation as Tamil, because context outweighs language ID.
LANGUAGE_GENERAL = {
    "language": "English mixed with an Indian language such as Tamil, Telugu, Kannada, Hindi or Malayalam, ",
    "instructions": (
        "Patients may speak Tamil, Telugu, Malayalam, Kannada, Hindi or English, and speakers code-switch "
        "with English, often within a single sentence. Identify the language from the audio "
        "itself and transcribe every word in the language it was actually spoken. Do not "
        "assume Tamil, and do not carry the language of the opening sentence across the "
        "rest of the conversation."
    ),
}

# Not strict: hints bias language ID, they don't restrict it.
LANGUAGE_HINTS = ["en", "ta", "te", "ml", "kn", "hi"]

_cache = {}


def _load_context(department: str) -> dict:
    key = department.lower().replace(" ", "_")
    if key in _cache:
        return _cache[key]

    file_path = CONTEXTS_DIR / f"{key}.json"
    if not file_path.exists():
        return {}

    with open(file_path, "r", encoding="utf-8") as f:
        context = json.load(f)

    _cache[key] = context
    return context


def _general_items(ctx: dict) -> list:
    """Soniox weights `general` heavily and wants short key/value pairs (ideally
    10 or fewer), so a context file may give either a dict of pairs or a single
    legacy sentence. The language keys are appended in both cases.
    """
    raw = ctx.get("general")
    if isinstance(raw, dict):
        pairs = {**raw, **LANGUAGE_GENERAL}
    elif isinstance(raw, str) and raw.strip():
        pairs = {"domain": raw.strip(), **LANGUAGE_GENERAL}
    else:
        pairs = dict(LANGUAGE_GENERAL)

    return [StructuredContextGeneralItem(key=k, value=v) for k, v in pairs.items()]


def _translation_terms(ctx: dict) -> list | None:
    if not ctx.get("translation_terms"):
        return None
    return [
        StructuredContextTranslationTerm(source=t["from"], target=t["to"])
        for t in ctx["translation_terms"]
    ]


def _merge_terms(ctx: dict) -> list:
    """Department vocabulary plus its drug list, deduplicated.

    Both come from the department's context file. The drugs are named as a
    doctor says them ("Sorbitrate"), not as the formulary stores them
    ("SORBITRATE_5MG") -- the strength is spoken separately as a number, and
    `terms` exists to bias what Soniox hears.
    """
    seen, terms = set(), []
    for term in list(ctx.get("terms") or []) + list(ctx.get("drugs") or []):
        cleaned = (term or "").strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            terms.append(cleaned)
    return terms


def _fit_budget(general: list, text: str, terms: list, translation_terms: list) -> list | None:
    """Trim `terms` so the whole context stays inside Soniox's size limit."""
    fixed = len(json.dumps(
        {
            "general": [g.model_dump() for g in general or []],
            "text": text or "",
            "translation_terms": [t.model_dump() for t in translation_terms or []],
        },
        ensure_ascii=False,
    ))

    budget = CONTEXT_CHAR_BUDGET - fixed
    kept, used = [], 0
    for term in terms or []:
        cost = len(term) + 4          # quotes, comma and a space in the JSON payload
        if used + cost > budget:
            break
        kept.append(term)
        used += cost

    dropped = len(terms or []) - len(kept)
    if dropped:
        logger.warning(
            "Soniox context: dropped %d of %d terms to stay under the %d char limit",
            dropped, len(terms), CONTEXT_CHAR_BUDGET,
        )
    return kept or None


def _build_context(ctx: dict):
    general = _general_items(ctx)
    text = ctx.get("text")
    translation_terms = _translation_terms(ctx)
    terms = _fit_budget(general, text, _merge_terms(ctx), translation_terms)

    logger.info("Soniox context: %d general pairs, %d terms (%d drugs)",
                len(general), len(terms or []), len(ctx.get("drugs") or []))
    return StructuredContext(
        general=general,
        text=text,
        terms=terms,
        translation_terms=translation_terms,
    )


def _build_translation():
    return TranslationConfig(
        type="one_way",
        target_language="en",
    )


def build_realtime_config(department: str = None):
    ctx = _load_context(department) if department else {}

    return RealtimeSTTConfig(
        model="stt-rt-v6",
        audio_format="pcm_s16le",
        sample_rate=16000,
        num_channels=1,
        language_hints=LANGUAGE_HINTS,
        language_hints_strict=False,
        enable_language_identification=True,
        enable_speaker_diarization=True,
        enable_endpoint_detection=True,
        endpoint_sensitivity=-0.3,
        max_endpoint_delay_ms=3000,
        translation=_build_translation(),
        context=_build_context(ctx),
    )


def build_batch_config(department: str = None):
    ctx = _load_context(department) if department else {}

    return CreateTranscriptionConfig(
        model="stt-async-v6",
        language_hints=LANGUAGE_HINTS,
        language_hints_strict=False,
        enable_language_identification=True,
        enable_speaker_diarization=True,
        translation=_build_translation(),
        context=_build_context(ctx),
    )
