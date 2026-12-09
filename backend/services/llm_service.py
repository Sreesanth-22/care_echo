import logging
from services.llm import get_llm_provider

logger = logging.getLogger(__name__)

# Groq bills the token-per-minute limit on prompt + this reservation, not on
# what the model actually returns — so an oversized value is spent whether it is
# used or not. The largest note ever produced here was ~385 tokens of JSON
# (median 163), so 1024 is roughly 2.5x the worst case observed.
#
# Raise it if `finish_reason == "length"` starts appearing in the log below:
# that means the JSON was truncated mid-object and will not parse.
MAX_COMPLETION_TOKENS = 1000
TEMPERATURE = 0.1


async def generate(
    system: str,
    user: str,
    *,
    provider_name: str | None = None,
    json_mode: bool = True,
    temperature: float = TEMPERATURE,
    max_tokens: int = MAX_COMPLETION_TOKENS,
) -> str:
    provider = get_llm_provider(provider_name)
    return await provider.generate(
        system,
        user,
        json_mode=json_mode,
        temperature=temperature,
        max_tokens=max_tokens,
    )


_NORMALIZATION_SYSTEM_PROMPT = """You are an expert clinical linguist and medical documentation specialist.
Your task is to transform conversational healthcare dialogues or speech transcripts (which may contain spoken Tamil-English, colloquialisms, slang, hesitation words, or colloquial abbreviations) into a concise, professional, medically normalized English clinical transcript.

Guidelines:
1. Translate and normalize colloquial symptom descriptions and medical slang to standard clinical terminology (e.g., "nenju vali" / "marchal vali" -> "chest pain / angina", "moochu vaanguthu" -> "dyspnea on exertion", "kaal veekkam" -> "pedal edema", "mayakkam" -> "syncope", "high bp" / "pressure" -> "hypertension", "sugar" -> "diabetes mellitus", "heart attack" -> "myocardial infarction", "fit problem" -> "seizure disorder").
2. Accurately preserve all vital values, medication names, dosages, durations, dates, timelines, and negations (e.g. "no chest pain", "ruled out").
3. Eliminate non-informative verbal fillers and disfluencies ("um", "ah", "okay so", "basically").
4. Output strictly a JSON object with a single key "normalized_text", for example:
{"normalized_text": "Patient presents with chest pain and shortness of breath for 2 days. History of hypertension and diabetes mellitus. Current medications include Amlodipine 5mg."}
"""


_TRANSLATION_SYSTEM_PROMPT = """You are an expert medical translator specializing in Indian clinical consultations.
Your task is to translate spoken Tamil or Tamil-English code-mixed consultation text into clear, fluent, natural English.

Guidelines:
1. Translate Tamil sentences, colloquial symptoms, and patient descriptions into clear, natural English.
2. Accurately preserve all vital signs, drug names, dosages, frequencies, numbers, durations, and clinical details verbatim.
3. If parts of the text are already in English, preserve them naturally.
4. Output strictly a JSON object with a single key "english_translation", for example:
{"english_translation": "Doctor, he has had a severe headache for 3 days and is unable to eat. He also feels like vomiting."}
"""


async def translate_to_english_checked(transcript_text: str) -> tuple[str, bool]:
    """Translate Tamil or code-mixed text to English.

    Returns (text, ok). On failure `text` is the input unchanged and `ok` is
    False, so callers can flag the line instead of passing Tamil off as English.
    """
    if not transcript_text or not transcript_text.strip():
        return "", True

    import json
    try:
        raw_json = await generate(_TRANSLATION_SYSTEM_PROMPT, transcript_text.strip())
        parsed = json.loads(raw_json)
        translated = parsed.get("english_translation", "").strip()
        if translated:
            return translated, True
    except Exception as e:
        logger.warning(f"Translation to English failed: {type(e).__name__}")

    return transcript_text.strip(), False


async def translate_to_english(transcript_text: str) -> str:
    """Translate Tamil or code-mixed transcript to natural English using Groq.
    Falls back to the input text when translation fails."""
    text, _ok = await translate_to_english_checked(transcript_text)
    return text


async def normalize_transcript_with_qwen(transcript_text: str) -> str:
    """Use Qwen (via Groq) to medically normalize a dialogue/transcript to standard clinical English."""
    if not transcript_text or not transcript_text.strip():
        return ""

    import json
    try:
        raw_json = await generate(_NORMALIZATION_SYSTEM_PROMPT, transcript_text.strip())
        parsed = json.loads(raw_json)
        normalized = parsed.get("normalized_text", "").strip()
        if normalized:
            return normalized
    except Exception as e:
        logger.warning(f"Qwen medical normalization failed: {type(e).__name__}: {e}")

    return ""