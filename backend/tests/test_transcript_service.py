from services.transcript_service import lines_from_text


def test_pasted_text_becomes_one_line_per_non_blank_row():
    lines = lines_from_text("Any chest pain?\r\n\r\n  Yes, since morning.  \n")

    assert lines == [
        {"original": "Any chest pain?", "translated": "Any chest pain?"},
        {"original": "Yes, since morning.", "translated": "Yes, since morning."},
    ]


def test_blank_paste_gives_no_lines():
    assert lines_from_text("  \n\n ") == []


def test_needs_translation_flags_tamil_without_english():
    from services.transcript_service import needs_translation, mark_translation
    assert needs_translation("தலை வலி", "") is True
    assert needs_translation("தலை வலி", "தலை வலி") is True
    assert needs_translation("தலை வலி", "headache") is False
    # English speech: nothing to translate
    assert needs_translation("BP 130/80", "") is False
    assert mark_translation({"original": "தலை வலி", "translated": ""})["translation_failed"] is True
    assert "translation_failed" not in mark_translation(
        {"original": "தலை வலி", "translated": "headache", "translation_failed": True})


def test_draft_marks_untranslated_lines_for_the_model():
    from services.continuous_draft_service import _format_indexed_english
    text = _format_indexed_english([
        {"segment_id": "a", "original": "தலை வலி", "translated": "headache"},
        {"segment_id": "b", "original": "வலிப்பு வந்தது", "translated": ""},
    ])
    assert "[seg:a] headache" in text
    assert "[seg:b] (untranslated Tamil) வலிப்பு வந்தது" in text
