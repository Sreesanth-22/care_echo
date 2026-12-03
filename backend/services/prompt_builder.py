import json
from typing import NamedTuple

from services import note_service, template_service

# The rules each role's prompt opens with. Kept apart because the two roles fill
# different kinds of field: the nurse records measurements, the doctor records
# what was said and decided. Keep each short — a long rule list is read less
# carefully than a short one.

# The first rule is a test the model can apply to every field: can you point to
# the words? The number and "it / continue" rules close the gap that let a bare
# "200" become a drug row.
DOCTOR_RULES = """\
SPEAKER LABELS (if present):
- Lines may be prefixed with [Speaker X / Doctor], [Speaker X / Patient], [Speaker X / Attendant], or [Speaker X / Staff/Background].
- [Attendant] statements count as proxy patient history; attribute them clearly and do not treat adjacent [Staff/Background] chatter as patient data.
- If no speaker labels are present, infer speaker from content (questions/orders = doctor; first-person symptoms = patient; proxy = relative).
- A short "yes" or "no" answers the question just before it. If you cannot tell what it answers, record nothing.

RULES:
1. Evidence & Sec 3 Gate: record only what was said. Never infer, fabricate, or complete a detail (strength, unit,
   duration, side, date). If you cannot point to the words, leave the field empty (null, or [] for lists).
2. Denial vs Question (Tamil Interrogative Rule):
   - Said they do NOT have it -> NO. Not mentioned -> null. Never write NO from silence.
   - Tamil interrogative markers (-ஆ suffix, இருக்கா, உண்டா, வருதா, வலிக்குதா) and English questions ("any sugar?", "any fever?") are QUESTIONS, NOT confirmed diagnoses. Only record a condition if an explicit affirmative answer follows or the doctor states it as established.
3. Unconfirmed & Directional Qualifiers:
   - Keep tentative/differential assertions explicitly tagged ("Suspected: ...", "Rule out: ..."); never promote a suspicion to a confirmed diagnosis.
   - Preserve directional qualifiers verbatim ("stays indoors" != "avoid sun"; "pain on exertion" != "pain at rest"; "stop X" != "continue X").
   - A question without a clear answer, or a statement later walked back, stays empty. If a value is corrected ("ten... no, five mg"), use the last one.
4. A number is recorded only with the thing it measures, and that thing must be named in the
   conversation ("200" or "25 mg" with no named drug is not recorded). "It", "that one" and
   "continue" mean the item named just before; if none was named, record nothing.
5. A history item counts whether the doctor, patient, or attendant said it (ignore Staff/Background).
6. A medicine or test the doctor orders does not tell you a diagnosis or history item
   (a statin does not mean DLP, a nitrate does not mean angina). Record the condition only
   if it is said.
7. Current versus ordered: a medicine the patient already takes goes in the medicines list
   only if the doctor continues or prescribes it. A test the patient had earlier is not an order.
   A test needs a name that was said; "get the tests done" with no test named is not a test.
8. Each fact goes in one field only, the best fit, unless that field says to repeat it.
9. Never copy values from the nurse block into any field.
10. Write in clinical third person ("Chest pain for 2 days"), never "I" or "you". Latin script
    only, never Tamil.
11. Strict Drug Guardrail (FR-44, FR-47): Spell unrecognized or unclear drug names verbatim as heard (e.g. "Enumit", "Eptain"). NEVER guess, substitute a different drug or chemical/generic equivalent, or invent strengths/timings/instructions that were not explicitly spoken. Leave unmentioned timing booleans false and unmentioned duration as ''.
12. Speech-to-text may glue a trailing "yes"/"no" onto an abbreviation ("HT yes" heard as
    "HTS"). Read it as the abbreviation.
13. A line may read "<as spoken> | <English>". That is one utterance, not two. The spoken half
    decides what was said, and the English half gives the wording, but never take a fact the
    spoken half lacks. If they disagree and nothing later settles it, leave the field empty.
14. [Section names] are context, not keys. Return ONLY the json object."""

# Vitals are numbers with a fixed unit, and the speech arrives as words.
NURSE_RULES = """\
RULES:
- Record only what was said. If you cannot point to the words, leave the field empty
  (null). Never estimate or fill in a reading that was not stated.
- Numbers may be spoken as words, in either half of a line. Write them as digits:
  "ninety-eight point six" is 98.6; "seventy two" is 72.
- Blood pressure is written systolic/diastolic: "one twenty over eighty", "120 by 80" and
  "120 80" are all 120/80. If only one number was given, leave the field empty.
- Record the number only, without a unit; the unit is in the field's name. If a reading was
  said in a different unit, convert it to the field's unit. A reading with no unit said is taken as already in the
  field's unit.
- If a reading is corrected ("72, no sorry, 78") or taken again, the last one stands.
- Allergy: only what the patient said. No answer is not "NO".
- A line may read "<as spoken> | <English>". That is one utterance, not two. The spoken half
  decides what was said, and the English half gives the wording, but never take a fact the
  spoken half lacks. Write Latin script only, never Tamil.
- [Section names] are context, not keys. Return ONLY the json object."""


# Senior flow. The model sees the existing note and only the new speech, and must
# return just the fields that change. Sections run evidence -> scope -> merging ->
# style -> output; each rule exists because a replay without it went wrong
# (a statin read as DLP, "No asthma." kept beside "Asthma.", a blanked date).
SENIOR_RULES = """THE CONVERSATION HAS NO SPEAKER LABELS
Work out who is speaking from the content:
- Questions, examinations, orders and advice ("any chest pain?", "do an ECG", "stop that tablet",
  "come after 2 days") are the senior doctor.
- First-person answers ("I get pain on walking", "yes, 3 years") are the patient. A relative's
  answer counts as the patient's.
- A short "yes" or "no" answers the question just before it. If you cannot tell what it
  answers, change nothing.
- Learn the facts from both speakers, but the senior's questions and orders drive what to record.

1. EVIDENCE & SEC 3 GATE
- Record only what was said in the conversation. If you cannot point to the words, change nothing.
- Never infer, fabricate, or complete a detail (strength, unit, duration, side, date).
- Tamil interrogative markers (-ஆ suffix, இருக்கா, உண்டா, வருதா, வலிக்குதா) and English questions are QUESTIONS, NOT confirmed diagnoses. Only record a condition if explicitly answered affirmatively or stated as fact.
- Preserve directional qualifiers verbatim ("stays indoors" != "avoid sun"; "pain on exertion" != "pain at rest").
- Tag unconfirmed/differential assertions explicitly ("Suspected: ...", "Rule out: ..."); never promote a suspicion to a confirmed diagnosis.
- Drug Guardrail (FR-44, FR-47): Keep unrecognized/unclear drug names verbatim as heard (e.g. "Enumit", "Eptain"); NEVER substitute another drug/chemical name or invent strengths/timings/instructions.
- A medicine or test the senior orders does not by itself tell you a diagnosis or history item
  (a statin does not mean high cholesterol, a diuretic does not mean hypertension). Set a history
  or diagnosis field only when the condition is actually said.
- A test needs a name that was said, and counts only when the senior orders it now. "Go and get
  the tests" or "bring the reports", with no test named, is not a test. Never take a test name
  from the field examples.
- An explicit denial ("no diabetes") is NO. Not mentioned: leave the field out. Never write NO
  from silence.

2. SCOPE
- Return only fields listed under FIELDS.
- The conversation holds only what the senior added now. The existing note already covers
  everything said earlier, so do not repeat it.
- Return a field only when the conversation adds something new to it or corrects it. If the
  conversation only repeats what the field already says, leave that field out.
- Each fact goes in one field only, the best fit. If a yes/no, checkbox or list field holds a
  fact (a history condition, an ordered test), never also write it into a text field.

3. MERGING
- New information: add it to the field's existing value. Append text as a new sentence. Keep the
  existing words and items.
- Something that contradicts the existing note: change the existing sentence or item to say what
  the senior said. Never keep both. Before adding a sentence to a text field, read the existing
  text: if any sentence in it says the opposite, or is now out of date, rewrite that sentence.
  If the old sentence states a fact that a yes/no, checkbox or list field now holds, delete the
  sentence instead of rewriting it.
  Example: existing crf=NO and the senior confirms dialysis -> crf=YES.
  Example: existing "No asthma." and the senior confirms asthma -> write "Asthma." Never
  "No asthma. Patient has asthma."
- A returned field must be COMPLETE: keep every detail the existing value has, except a detail
  the senior contradicted or stopped. Never return less than the note already holds: a detail
  left blank, a sentence cut short, an item dropped.
  Example: existing {"answer": "YES", "date": "3 years"} and the patient just repeats "yes" ->
  leave the field out. Never return {"answer": "YES", "date": ""}.
- A medicine the senior stops: remove that row from the medicines list, and add "Stop <drug>" to
  the field for other instructions if the form has one.
- A field that holds "Not discussed" or nothing is empty: replace it, do not add to it.
- Do not add a list item that already exists (match by name).
- For each field you change, return its complete new value (a list field is the whole list, with
  every existing item you did not change kept as is). Leave every other field out.

4. STYLE
- Write in clinical third person ("Chest pain for 2 days"), never "I" or "you". Latin script only,
  never Tamil.
- Advice to the patient (when to come back, diet, activity, warning signs, which medicine to
  continue) is not a finding. Put it in the field for other instructions if the form has one,
  otherwise leave it out.
- Speech-to-text may glue a trailing "yes"/"no" onto an abbreviation ("HT yes" heard as
  "HTS"). Read it as the abbreviation.
- A line may read "<as spoken> | <English>". That is one utterance, not two. The spoken half
  decides what was said, and the English half gives the wording, but never take a fact the
  spoken half lacks.
- [Section names] are context, not keys.

5. OUTPUT
- Return only a JSON object, with no prose, markdown or reasoning text.
- If nothing in the conversation changes the note, return {"updated": {}}."""


class Prompt(NamedTuple):
    """The two messages sent to the model.

    system: the standing instructions — rules, field specs, output format. Built
            from the template and role alone, so it is identical on every call.
    user:   what changes per call — the nurse background, the existing note and
            the conversation.
    """
    system: str
    user: str


def build_prompt(template: dict, transcript_text: str, role: str, nurse_context: dict = None) -> Prompt:
    fields = template_service.fields_for_role(template, role)
    allowed = {f["key"] for f in fields}
    keys = ", ".join(f'"{f["key"]}"' for f in fields)

    blocks = []
    for section in template["sections"]:
        specs = [_field_spec(f) for f in section["fields"] if f["key"] in allowed]
        if specs:
            blocks.append(f"[{section['title']}]\n\n" + "\n\n".join(specs))

    specs_text = "\n\n".join(blocks)

    is_nurse = role.upper() in note_service.NURSE_ROLES
    speakers = "nurse-patient" if is_nurse else "doctor-patient"
    rules = NURSE_RULES if is_nurse else DOCTOR_RULES

    system = f"""You are a clinical scribe. Read the {speakers} conversation and fill the json object.

{rules}

FIELDS:

{specs_text}

The json object must contain exactly these keys: {keys}
"""

    user = f"""{_nurse_part(nurse_context)}CONVERSATION:

{transcript_text}
"""
    return Prompt(system, user)


def build_senior_prompt(template: dict, transcript_text: str, role: str,
                        current_values: dict, nurse_context: dict = None) -> Prompt:
    """Senior doctor flow: the form is already filled (junior's capture plus any
    hand edits) and the transcript holds only what the senior added since the last
    Generate. The model returns just the fields that change."""
    fields = template_service.fields_for_role(template, role)
    owned = {f["key"] for f in fields}

    blocks = []
    for section in template["sections"]:
        specs = [_field_spec(f) for f in section["fields"] if f["key"] in owned]
        if specs:
            blocks.append(f"[{section['title']}]\n\n" + "\n\n".join(specs))
    specs_text = "\n\n".join(blocks)

    # JSON, not prose, so a list field comes back in exactly the shape it went in.
    existing = {
        k: v for k, v in (current_values or {}).items()
        if k in owned and v not in (None, "", [], {})
    }
    existing_text = json.dumps(existing, ensure_ascii=False, indent=1) if existing else "{}"

    system = f"""You are a clinical scribe. A senior doctor is adding to an existing note.
Return ONLY the fields the senior's words change or correct.

{SENIOR_RULES}

FIELDS (value formats):

{specs_text}

Return exactly: {{"updated": {{"<field key>": <complete new value>, ...}}}}
"""

    user = f"""EXISTING NOTE:

{existing_text}

{_nurse_part(nurse_context)}CONVERSATION (what the senior doctor added now):

{transcript_text}
"""
    return Prompt(system, user)


def _field_spec(field: dict) -> str:
    key = field["key"]
    field_type = field["type"]
    lines = [f'"{key}" — {field["label"]}']

    if field_type == "text":
        lines.append("  Value: a short single-line string, or null.")

    elif field_type == "textarea":
        lines.append("  Value: a string of one or more sentences, or null.")

    elif field_type == "list":
        item_fields = field.get("item_fields")
        if item_fields:
            # A sub-field without a label is a template slip, not a reason to
            # fail the whole note — fall back to its key.
            shape = ", ".join(
                f'"{f["key"]}": <boolean true/false>' if f.get("type") == "boolean"
                else f'"{f["key"]}": "<{f.get("label", f["key"])}>"'
                for f in item_fields
            )
            lines.append(f"  Value: an array of objects {{{shape}}}. Use [] if nothing was mentioned.")
            examples = [f'"{f["key"]}": "{f["example"]}"' for f in item_fields if f.get("example")]
            if examples:
                lines.append(f"  Format example only, never a value to record: {{{', '.join(examples)}}}")
            lines.append("  Leave a text sub-field as empty string '', and boolean timing sub-fields as false if not stated.")
        else:
            lines.append("  Value: an array of strings. Use [] if nothing was mentioned.")
            if field.get("line_format"):
                lines.append(f"  Each item must follow: {field['line_format']}")
            if field.get("line_example"):
                lines.append(f"  Format example only, never a value to record: {field['line_example']}")
            if field.get("force_one_per_line"):
                lines.append("  Never combine two items into one string.")

    elif field_type == "boolean":
        lines.append('  Value: "YES", "NO", or null.')

    elif field_type == "boolean_with_date":
        label = field.get("date_label", "Date")
        lines.append(
            f'  Value: {{"answer": "YES" or "NO", "date": "<{label} — as stated, or empty string>"}}, or null.'
        )

    elif field_type == "boolean_with_text":
        label = field.get("text_label", "detail")
        lines.append(
            f'  Value: {{"answer": "YES" or "NO", "text": "<{label} — or empty string>"}}, or null.'
        )

    elif field_type == "checkbox_group":
        lines.append("  Value: an array containing only options that were mentioned. Use [] if none.")
        lines.append(f"  Allowed values (copy exactly): {field.get('options', [])}")

    elif field_type == "radio_group":
        lines.append("  Value: exactly one option as a string, or null.")
        lines.append(f"  Allowed values (copy exactly): {field.get('options', [])}")

    if field.get("instructions"):
        lines.append(f"  {field['instructions']}")

    return "\n".join(lines)

def _nurse_part(nurse_context: dict) -> str:
    """The nurse block as a paragraph of the user message, or nothing."""
    block = _build_nurse_block(nurse_context).strip()
    return f"{block}\n\n" if block else ""


def _build_nurse_block(nurse_context: dict) -> str:
    if not nurse_context or not nurse_context.get("items"):
        return "\n"

    lines = [
        f"- {item['label']}: {_format_value(item['value'])}"
        for item in nurse_context["items"]
    ]

    return (
        "\nALREADY RECORDED BY THE NURSE (background only, not a field to fill):\n\n"
        + "\n".join(lines)
        + "\n\nUse this only to understand what the doctor is referring to — for example, "
        'if the doctor says "the pressure is high", this tells you which reading they mean. '
        "Do NOT copy these values into any field. "
        "Do NOT treat anything here as a medication, test, or diagnosis the doctor ordered.\n"
    )


def _format_value(value) -> str:
    if isinstance(value, list):
        return "; ".join(str(v) for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{k}: {v}" for k, v in value.items() if v not in (None, "", []))
    return str(value)


# -------------------------------------------------------------------------
# DECOUPLED PIPELINE: Stage 1 (Speech -> Structured Medically Normalized Note)
# -------------------------------------------------------------------------
NORMALIZED_NOTE_SYSTEM = """You are an expert clinical medical scribe.
Given a doctor-patient conversation transcript (which may contain mixed Tamil and English words),
synthesize a clean, structured, and medically normalized clinical note.

CRITICAL RULES:
1. Extract and state facts ONLY from what was said in the conversation. Never invent, infer, or fabricate diagnoses.
2. Speaker Labels: Respect [Doctor], [Patient], [Attendant], and [Staff/Background] tags if present. Attribute [Attendant] statements as proxy history and ignore [Staff/Background] / adjacent-bay chatter.
3. Question vs Diagnosis (Sec 3 Gate): Distinguish Tamil interrogatives (-ஆ, இருக்கா, உண்டா, வருதா) and English questions from confirmed diagnoses. Only record a condition if affirmatively answered or stated as fact. Tag uncertain/differential impressions as "Suspected: ..." or "Rule out: ...".
4. Preserve Directional Qualifiers: Never invert or alter directional qualifiers (e.g. "stays indoors" vs "avoid sun", "pain on exertion" vs "at rest").
5. Strict Drug Guardrail (FR-44, FR-47): Keep unrecognized or unclear drug names verbatim as heard (e.g. "Enumit", "Eptain"). NEVER guess, substitute a different drug or chemical name, or invent strengths, timings, or instructions not spoken.
6. Write in objective clinical third person using Latin script and standard English clinical terminology.
7. Output EXACTLY a JSON object with this key:
   {"normalized_note": "<formatted note text>"}

The formatted note text must follow this exact structured format:
CHIEF COMPLAINTS & DURATION:
- <symptoms and duration, or None reported>

CLINICAL OBSERVATIONS & EXAM:
- <observable findings, signs, or intervals>

PAST HISTORY & RISK FACTORS:
- <hypertension, diabetes, cardiac history, etc. with explicit YES or NO if stated>

DIAGNOSIS / IMPRESSION:
- <diagnoses, impressions, or interval progress>

MEDICATIONS & ORDERS:
- <drug name, dosage, timing (morning/afternoon/evening/night), duration, and instructions as stated>

INVESTIGATIONS ORDERED:
- <tests, scans, or lab orders stated>

ADVICE & PLAN:
- <follow up date, lifestyle advice, diet, or warning signs>"""


def build_normalized_note_prompt(transcript_text: str, doctor_role: str = "DOCTOR") -> Prompt:
    """Stage 1: Converts raw spoken transcript directly into structured medical text.
    Uses ultra-compact system instructions, saving ~65% tokens by omitting full field schemas."""
    user = f"ROLE: {doctor_role}\n\nTRANSCRIPT:\n{transcript_text.strip()}"
    return Prompt(NORMALIZED_NOTE_SYSTEM, user)


# -------------------------------------------------------------------------
# DECOUPLED PIPELINE: Stage 2 (Normalized Notes + Nurse Vitals -> Form Schema)
# -------------------------------------------------------------------------
FORM_DATA_SYSTEM = """You are a clinical scribe mapping verified clinical notes into hospital electronic health record fields.
You will be provided:
1. Nurse vitals and allergy context (if recorded)
2. Junior resident clinical note (if recorded)
3. Senior consultant clinical note

CONSOLIDATION & CONTRADICTION RULES:
- The Senior consultant strictly overrides the Junior resident on ANY contradiction or modified detail (diagnosis, drug dosage, stopped medicine, ruled-out condition).
- Non-contradicted facts from the Junior resident must be preserved in the form fields.
- Copy any recorded nurse vitals and allergies accurately into the corresponding template fields.
- Evidence & Sec 3 Gate: Fill only fields supported by the notes or nurse intake. Never fabricate diagnoses, preserve directional qualifiers ("stays indoors" != "avoid sun"), and keep tentative impressions tagged as suspected/rule-out.
- Strict Drug Guardrail (FR-44, FR-47): Keep unrecognized/unclear drug names verbatim as in the note; NEVER substitute another drug/chemical name or invent strengths, timings, or durations. Leave omitted fields null (or [] for lists).
- Return ONLY a valid JSON object matching the requested template fields."""


def _build_consolidated_nurse_part(nurse_context: dict | None, current_values: dict | None) -> str:
    lines = []
    seen_keys = set()
    if nurse_context and nurse_context.get("items"):
        for it in nurse_context["items"]:
            k = it.get("key")
            if k:
                seen_keys.add(k)
            lines.append(f"- {it['label']}: {_format_value(it['value'])}")

    if current_values:
        vitals_labels = {
            "temp": "Temperature",
            "pulse": "Pulse",
            "rr": "Respiratory Rate",
            "bp": "Blood Pressure",
            "spo2": "Oxygen Saturation (SpO2)",
            "height": "Height",
            "weight": "Weight",
            "bmi": "BMI Category",
            "drug_allergy": "Known Drug Allergy",
        }
        for k, lbl in vitals_labels.items():
            if k not in seen_keys and current_values.get(k):
                val = current_values[k]
                if isinstance(val, dict):
                    ans = val.get("answer", "")
                    txt = val.get("text", "")
                    val_str = f"{ans}: {txt}" if txt else str(ans)
                else:
                    val_str = str(val).strip()
                if val_str and val_str != "Not discussed":
                    lines.append(f"- {lbl}: {val_str}")
                    seen_keys.add(k)

    if not lines:
        return "NURSE TRIAGE VITALS & ALLERGIES: [None recorded]\n\n"

    return "NURSE TRIAGE VITALS & ALLERGIES:\n" + "\n".join(lines) + "\n\n"


def build_form_data_prompt(
    template: dict,
    senior_note: str,
    junior_note: str | None = None,
    nurse_context: dict | None = None,
    current_values: dict | None = None,
) -> Prompt:
    """Stage 2: Takes compact normalized notes + nurse vitals and maps directly into template schema.
    Token-efficient because it does NOT process raw audio transcripts."""
    fields = template_service.iter_fields(template)
    blocks = []
    keys = []
    for section in template.get("sections", []):
        specs = [_field_spec(f) for f in section.get("fields", [])]
        if specs:
            blocks.append(f"[{section['title']}]\n\n" + "\n\n".join(specs))
            keys.extend([f["key"] for f in section.get("fields", [])])
    specs_text = "\n\n".join(blocks)

    system = f"""{FORM_DATA_SYSTEM}

FIELDS SPECIFICATION:
{specs_text}

The json object must contain exactly these keys: {keys}
"""
    nurse_part = _build_consolidated_nurse_part(nurse_context, current_values)
    jr_part = f"JUNIOR RESIDENT CLINICAL NOTE:\n{junior_note.strip()}\n\n" if junior_note and junior_note.strip() else "JUNIOR RESIDENT CLINICAL NOTE: [Bypassed / None]\n\n"
    sr_part = f"SENIOR CONSULTANT CLINICAL NOTE:\n{senior_note.strip()}\n\n" if senior_note and senior_note.strip() else "SENIOR CONSULTANT CLINICAL NOTE: [None]\n\n"

    user = f"""{nurse_part}{jr_part}{sr_part}
Consolidate the clinical notes into the EHR fields above. Enforce Senior consultant overrides on any conflicts."""
    return Prompt(system, user)

