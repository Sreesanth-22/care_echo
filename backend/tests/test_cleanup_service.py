from services import cleanup_service


def test_removes_a_filler_word():
    assert cleanup_service.clean_transcript("the patient has chest pain") == "the patient has chest pain"

def test_does_not_strip_filler_letters_inside_real_words():
    assert cleanup_service.clean_transcript("Serum albumin is low") == "Serum albumin is low"

def test_does_not_strip_filler_letters_inside_real_words2():
    assert cleanup_service.clean_transcript("okay so, the patient has fever") == "the patient has fever"


def test_corrects_merged_abbreviation_yes():
    assert cleanup_service.clean_transcript("DMS, HDS, DLPS.") == "DM Yes, HT Yes, DLP Yes."


def test_corrects_tamil_transliterated_yes_before_question_mark():
    assert cleanup_service.clean_transcript("ப்ரீவியஸ் எம்ஐ எஸ்?") == "ப்ரீவியஸ் எம்ஐ Yes?"


def test_corrects_multiple_tamil_transliterated_yes_in_one_line():
    assert (
        cleanup_service.clean_transcript("ப்ரீவியஸ் ஸ்டென்ட் எஸ்? வேல்வுலர் ஸ்டென்ட் எஸ்?")
        == "ப்ரீவியஸ் ஸ்டென்ட் Yes? வேல்வுலர் ஸ்டென்ட் Yes?"
    )