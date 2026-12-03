from services.transcript_service import lines_from_text


def test_pasted_text_becomes_one_line_per_non_blank_row():
    lines = lines_from_text("Any chest pain?\r\n\r\n  Yes, since morning.  \n")

    assert lines == [
        {"original": "Any chest pain?", "translated": "Any chest pain?"},
        {"original": "Yes, since morning.", "translated": "Yes, since morning."},
    ]


def test_blank_paste_gives_no_lines():
    assert lines_from_text("  \n\n ") == []
