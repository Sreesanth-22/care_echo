import logging
import re
from rapidfuzz import fuzz, process
import jellyfish
from sqlalchemy.orm import Session as DBSession
from services import template_service, drug_service

logger = logging.getLogger(__name__)

DRUG_DOMAIN = "medication"

# Every drug gets one of these back, so a doctor can tell "left alone because it
# is already correct" from "left alone because nothing matched".
EXACT_MATCH = "EXACT_MATCH"
NO_MATCH = "NO_MATCH"
AMBIGUOUS_MATCH = "AMBIGUOUS_MATCH"
THRESHOLD = 85
MARGIN = 9

# Scoring every one of ~9k names in Python costs ~18ms per drug row. Instead,
# shortlist cheaply and score only the survivors.
SHORTLIST = 25
# A soundex hit is worth +30, so anything below this on edit distance alone can
# never reach THRESHOLD. Deriving the floor rather than guessing it makes the
# shortlist lossless for the edit-distance path.
RATIO_FLOOR = THRESHOLD - 30


def correct(field_values: dict, template: dict, role: str,
            db: DBSession, doctor_name: str) -> tuple[dict, list, list]:
    vocab = build_vocabulary(
        drug_service.get_doctor_drugs(db, doctor_name) + drug_service.get_formulary_drugs(db)
    )
    if not vocab:
        return field_values, [], []

    phonetics = build_phonetic_index(vocab)

    result, changes, flags = dict(field_values), [], []
    for field in template_service.fields_for_role(template, role):
        sub_key = _drug_sub_key(field)
        if sub_key is None and field.get("vocab_domain") != DRUG_DOMAIN:
            continue

        key = field["key"]
        value = result.get(key)
        sub_key = _drug_sub_key(field)
        if isinstance(value, list):
            result[key] = [_fix_entry(i, vocab, key, sub_key, changes, flags, phonetics)
                           for i in value]
        elif isinstance(value, str):
            result[key] = _fix_entry(value, vocab, key, sub_key, changes, flags, phonetics)

    # A drug the doctor named once often appears again in free text ("use
    # Sorbit Rate whenever the pain comes"). Correcting it only in the
    # medication row would leave the note contradicting itself.
    result, sweep_changes = propagate(result, changes, template, role)
    changes.extend(sweep_changes)
    flags.extend(propagate_flags(result, list(flags), template, role, changes))

    if changes:
        logger.info("Vocab corrections: %s", changes)
    return result, changes, flags


# Fields opt in to the free-text drug sweep with "drug_check": true. Prose is
# not a drug field, so nothing is scanned unless the template says so.
DRUG_CHECK = "drug_check"

# Strength and pack size as the formulary and the LLM write them: "SORBITRATE_10MG",
# "Amlodipine 5 mg", "NS 0.9% 500ML". Once a strength starts, the rest is packaging.
STRENGTH_RE = re.compile(
    r"[\s_\-(]*\d+(?:\.\d+)?\s*(?:%|mg|mcg|gm|g|ml|iu|units?).*$", re.I
)


def _bare_name(text: str) -> str:
    """Drug name with the strength removed, for searching prose.

    A prescription cell reads "Sorbit Rate 10mg", but the instruction line says
    just "continue Sorbit Rate" — the strength belongs to the prescription, not
    to the sentence. Matching on the name is the only way the two meet.
    """
    return re.sub(r"\s+", " ", STRENGTH_RE.sub("", text or "")).strip(" ,-_(")


def _span_pattern(span: str) -> re.Pattern:
    """Word-boundary pattern tolerant of whitespace differences, so a span the
    LLM wrote as "Sorbit Rate" still matches "sorbit  rate" elsewhere.
    """
    body = r"\s+".join(re.escape(p) for p in span.split())
    return re.compile(r"(?<!\w)" + body + r"(?!\w)", re.IGNORECASE)


def _sweepable(field: dict, source_keys: set) -> bool:
    """Only fields the template marks with "drug_check": true are searched, and
    never the field the correction came from. `options` is belt and braces: a
    checkbox_group value has to stay exactly equal to one of its options.
    """
    return (
        field.get(DRUG_CHECK) is True
        and field["key"] not in source_keys
        and not field.get("options")
    )


def propagate(field_values: dict, changes: list, template: dict, role: str) -> tuple[dict, list]:
    """Apply each correction to the same span wherever else it appears.

    Safe because `from` is never an arbitrary string: it only reaches `changes`
    after scoring >= THRESHOLD against a real drug name, so it is drug-like by
    construction, not a word that might mean something else in prose.
    """
    result, extra = dict(field_values), []
    source_keys = {c["field"] for c in changes}

    for change in changes:
        frm, to = _bare_name(change["from"]), _bare_name(change["to"])
        if not frm or frm.lower() == to.lower():
            continue

        pattern = _span_pattern(frm)
        for field in template_service.fields_for_role(template, role):
            if not _sweepable(field, source_keys):
                continue

            key = field["key"]
            value = result.get(key)
            if isinstance(value, str) and pattern.search(value):
                result[key] = pattern.sub(to, value)
                extra.append({"field": key, "from": frm, "to": to})
            elif isinstance(value, list) and all(isinstance(i, str) for i in value):
                swept = [pattern.sub(to, i) for i in value]
                if swept != value:
                    result[key] = swept
                    extra.append({"field": key, "from": frm, "to": to})

    return result, extra


def propagate_flags(field_values: dict, flags: list, template: dict, role: str,
                    changes: list = None) -> list:
    """Same span, unresolved: copy the flag onto every field that carries it, so
    the doctor gets the candidate picker wherever the bad term landed.

    `changes` is what the sweep already settled. Two medication rows can name the
    same drug — one resolved, one ambiguous — and on a bare name they look
    identical, so without this the picker would appear over text the sweep has
    already corrected on the other row's behalf.
    """
    settled = {(c["field"], _bare_name(c["to"]).lower()) for c in changes or []}
    extra = []
    for flag in flags:
        # EXACT_MATCH and NO_MATCH describe the prescription row itself; only an
        # unresolved choice needs repeating wherever the term also appears.
        if flag.get("type") != AMBIGUOUS_MATCH:
            continue
        span = _bare_name(flag.get("span"))
        if not span:
            continue

        pattern = _span_pattern(span)
        for field in template_service.fields_for_role(template, role):
            if not _sweepable(field, {flag["field"]}):
                continue

            key = field["key"]
            if (key, span.lower()) in settled:
                continue
            value = field_values.get(key)
            found = (
                (isinstance(value, str) and pattern.search(value))
                or (isinstance(value, list)
                    and any(isinstance(i, str) and pattern.search(i) for i in value))
            )
            if found:
                extra.append({**flag, "field": key})
    return extra


def build_vocabulary(rows: list) -> dict:
    """drugs table rows -> {lowercased: canonical}, brands + chemical names in
    one pool. Names are stored exactly as the formulary holds them, strength
    included ("SORBITRATE_5MG"), so a corrected drug carries the DB identifier.
    """
    vocab = {}
    for row in rows or []:
        for raw in (row.get("drug_name"), row.get("chemical_name")):
            if raw:
                vocab.setdefault(raw.lower(), raw)
    return vocab


def build_phonetic_index(vocab: dict) -> dict:
    """{soundex/metaphone key -> [vocab keys]}, built once per note.

    Without this, a shortlist taken on edit distance alone would drop the names
    the phonetic bonus exists to rescue — a name can sound identical while
    scoring poorly on characters. O(1) lookup, so nothing is scanned.
    """
    index = {"soundex": {}, "metaphone": {}}
    for low in vocab:
        for name, fn in (("soundex", jellyfish.soundex), ("metaphone", jellyfish.metaphone)):
            try:
                index[name].setdefault(fn(low), []).append(low)
            except Exception:      # jellyfish rejects some non-latin input
                continue
    return index


def _score(candidate: str, canonical: str) -> int:
    ratio = fuzz.ratio(candidate, canonical)
    if jellyfish.soundex(candidate) == jellyfish.soundex(canonical):
        return ratio + 30
    if jellyfish.metaphone(candidate) == jellyfish.metaphone(canonical):
        return ratio + 25
    return ratio

def _drug_sub_key(field: dict) -> str | None:
    """Which sub-field carries the drug name, for item_fields lists."""
    for sub in field.get("item_fields") or []:
        if sub.get("vocab_domain") == DRUG_DOMAIN:
            return sub["key"]
    return None

def _fix_entry(item, vocab: dict, key: str, sub_key: str | None,
               changes: list, flags: list, phonetics: dict = None):
    if sub_key:
        if not isinstance(item, dict):
            return item

        matched = _match(item.get(sub_key), vocab, key, flags, phonetics)
        if matched is None:
            return item

        logger.info(f"[med-correct] {item[sub_key]!r} -> {matched!r}")
        changes.append({"field": key, "from": item[sub_key], "to": matched})
        return {**item, sub_key: matched}

    # legacy string rows: "Drug 10mg, Frequency"
    if not isinstance(item, str) or not item.strip():
        return item

    parts = [p.strip() for p in item.strip().split(",")]
    matched = _match(parts[0], vocab, key, flags, phonetics)
    if matched is None:
        return item

    parts[0] = matched
    fixed = ", ".join(parts)
    logger.info(f"[med-correct] {item!r} -> {fixed!r}")
    changes.append({"field": key, "from": item, "to": fixed})
    return fixed


def _shortlist(low: str, vocab: dict, phonetics: dict = None) -> set:
    """The names worth scoring properly, from two cheap sources.

    process.extract runs the edit-distance pass in C++ over the whole vocabulary
    instead of 9k Python calls; the phonetic index then adds back names that
    sound alike but score badly on characters, which the ratio cut would lose.
    `processor=str.lower` matters: choices are canonical-cased, and without it
    every score shifts a few points against THRESHOLD.
    """
    picked = {
        low_key for _, _, low_key in process.extract(
            low, vocab, scorer=fuzz.ratio, processor=str.lower,
            limit=SHORTLIST, score_cutoff=RATIO_FLOOR,
        )
    }
    if phonetics:
        for name, fn in (("soundex", jellyfish.soundex), ("metaphone", jellyfish.metaphone)):
            try:
                picked.update(phonetics[name].get(fn(low), ()))
            except Exception:
                continue
    return picked


def _match(head: str, vocab: dict, key: str, flags: list, phonetics: dict = None) -> str | None:
    """Canonical name for `head`, or None when there is nothing to change.

    Every outcome is recorded in `flags`, not just the ambiguous one. Silence is
    what made this hard to read: an exact hit and a total miss both left the
    field untouched, so the screen could not tell the doctor which had happened.
    """
    head = (head or "").strip()
    if not head:
        return None

    low = head.lower()
    if low in vocab:
        logger.info(f"[med-correct] {head!r} exact match")
        flags.append({"type": EXACT_MATCH, "field": key, "span": head,
                      "canonical": vocab[low]})
        return None

    scored = sorted(
        ((vocab[c], _score(low, c)) for c in _shortlist(low, vocab, phonetics)),
        key=lambda pair: -pair[1],
    )
    best = scored[0] if scored else None

    if not best or best[1] < THRESHOLD:
        detail = f"best={best[0]!r} score={best[1]:.0f}" if best else "nothing shortlisted"
        logger.info(f"[med-correct] {head!r} no match ({detail})")
        flags.append({"type": NO_MATCH, "field": key, "span": head})
        return None

    close = [c for c, sc in scored if best[1] - sc <= MARGIN][:3]
    if len(close) > 1:
        logger.info(f"[med-correct] {head!r} ambiguous: {close}")
        flags.append({"type": AMBIGUOUS_MATCH, "field": key,
                      "span": head, "candidates": close})
        return None

    return close[0]