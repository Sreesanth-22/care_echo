from services.prompt_builder import build_prompt, build_senior_prompt

TEMPLATE = {"sections": [
    {"title": "Clinical notes", "fields": [
        {"key": "findings", "label": "Findings", "type": "textarea", "roles": ["JUNIOR_DOCTOR", "SENIOR_DOCTOR"]},
        {"key": "investigations", "label": "Investigations", "type": "checkbox_group",
         "options": ["ECG", "ECHO"], "roles": ["JUNIOR_DOCTOR", "SENIOR_DOCTOR"]},
    ]},
    {"title": "Vitals", "fields": [
        {"key": "temp", "label": "Temp", "type": "text", "roles": ["NURSE"]},
    ]},
]}


def test_senior_prompt_carries_the_existing_note_and_only_the_new_conversation():
    prompt = build_senior_prompt(
        TEMPLATE, "Add an echo please", "SENIOR_DOCTOR",
        current_values={"findings": "Chest clear", "investigations": ["ECG"]},
    )

    assert '"findings": "Chest clear"' in prompt.user
    assert '"investigations": [\n  "ECG"\n ]' in prompt.user
    assert "Add an echo please" in prompt.user
    assert '"updated"' in prompt.system


def test_senior_prompt_leaves_out_empty_values_and_fields_the_role_does_not_own():
    prompt = build_senior_prompt(
        TEMPLATE, "hello", "SENIOR_DOCTOR",
        current_values={"findings": "", "investigations": [], "temp": "99"},
    )

    existing = prompt.user.split("EXISTING NOTE:")[1].split("CONVERSATION")[0]
    assert "{}" in existing
    assert "temp" not in existing
    assert '"temp"' not in prompt.system.split("FIELDS")[1]


def test_senior_prompt_works_with_no_existing_note():
    prompt = build_senior_prompt(TEMPLATE, "hello", "SENIOR_DOCTOR", current_values=None)

    assert "EXISTING NOTE:\n\n{}" in prompt.user


def test_senior_system_message_is_the_same_for_every_call():
    first = build_senior_prompt(TEMPLATE, "zzfirstzz", "SENIOR_DOCTOR", {"findings": "qqfirstqq"})
    second = build_senior_prompt(TEMPLATE, "zzsecondzz", "SENIOR_DOCTOR", {"findings": "qqsecondqq"})

    assert first.system == second.system
    assert "zzfirstzz" not in first.system and "qqfirstqq" not in first.system


def test_junior_prompt_splits_instructions_from_the_conversation():
    nurse = {"items": [{"label": "BP", "value": "135/90"}]}
    prompt = build_prompt(TEMPLATE, "chest pain", "JUNIOR_DOCTOR", nurse_context=nurse)

    assert "RULES:" in prompt.system and '"findings"' in prompt.system
    assert "chest pain" not in prompt.system
    assert "CONVERSATION:" in prompt.user and "chest pain" in prompt.user
    assert "BP: 135/90" in prompt.user


def test_nurse_and_doctor_prompts_carry_their_own_rules():
    nurse = build_prompt(TEMPLATE, "temp 99", "NURSE")
    doctor = build_prompt(TEMPLATE, "chest pain", "JUNIOR_DOCTOR")

    assert "nurse-patient conversation" in nurse.system
    assert "different unit" in nurse.system and "systolic/diastolic" in nurse.system
    assert "doctor-patient conversation" in doctor.system
    assert "different unit" not in doctor.system and "history item" in doctor.system
    assert "history item" not in nurse.system
