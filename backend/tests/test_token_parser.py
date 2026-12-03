from types import SimpleNamespace
from services.token_parser import TokenParser


def token(text, translation=False, is_final=True):
    return SimpleNamespace(text=text, translation_status="translation" if translation else None, is_final=is_final)


def test_end_token_emits_the_accumulated_line():
    parser = TokenParser()
    parser.feed(token("Hello "))
    parser.feed(token("doctor"))

    result = parser.feed(token("<end>"))

    assert result == {"type": "final", "original": "Hello doctor", "translated": "Hello doctor"}


def test_end_flushes_even_when_no_translation_tokens_arrive():
    """Soniox skips the translation channel entirely for already-English audio —
    <end> still carries translation_status=None, not "translation". The line
    must still flush, falling back to the original text."""
    parser = TokenParser()
    parser.feed(token("Hello doctor."))
    result = parser.feed(token("<end>"))

    assert result == {"type": "final", "original": "Hello doctor.", "translated": "Hello doctor."}


def test_end_combines_original_and_translation_when_both_present():
    parser = TokenParser()
    parser.feed(token("Anticoagulant? Yes."))
    parser.feed(token("Anticoagulant? Yes.", translation=True))
    result = parser.feed(token("<end>"))

    assert result == {
        "type": "final",
        "original": "Anticoagulant? Yes.",
        "translated": "Anticoagulant? Yes.",
    }


def test_non_final_token_surfaces_in_pending_without_committing():
    """feed() stays silent on an unconfirmed token — the caller reads the whole
    hypothesis once per event via pending(), rather than once per token."""
    parser = TokenParser()
    result = parser.feed(token("Anticoag", is_final=False))

    assert result is None
    assert parser.pending() == {"original": "Anticoag", "translated": ""}
    assert parser.original_tokens == []          # not committed to the confirmed buffer


def test_final_token_after_partial_clears_the_partial_tail():
    parser = TokenParser()
    parser.feed(token("Anticoag", is_final=False))
    result = parser.feed(token("Anticoagulant?"))   # is_final=True by default

    assert result is None
    assert parser.original_partial == ""
    assert parser.original_tokens == ["Anticoagulant?"]


def test_code_mixed_none_and_translation_tokens_preserve_english_in_translation():
    """In code-mixed speech, already-English tokens arrive with translation_status='none'
    without companion 'translation' tokens. Both original and translated channels must
    keep them alongside translated Tamil segments."""
    parser = TokenParser()
    parser.feed(SimpleNamespace(text="Patient has ", translation_status="none", language="en", is_final=True))
    parser.feed(SimpleNamespace(text="நெஞ்சு வலி.", translation_status="original", language="ta", is_final=True))
    parser.feed(SimpleNamespace(text="chest pain.", translation_status="translation", language="en", is_final=True))
    result = parser.flush()

    assert result == {
        "type": "final",
        "original": "Patient has நெஞ்சு வலி.",
        "translated": "Patient has chest pain.",
    }