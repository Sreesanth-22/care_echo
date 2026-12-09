"""Re-sign (UAT): a signed note can be reopened with the PIN and a reason,
changed, and signed again. Every signed copy is kept. Real PostgreSQL only,
like test_phase1_db (TEST_DATABASE_URL)."""
from tests.test_phase1_db import (  # noqa: F401  (fixture + helpers)
    TEMPLATE, TEST_DB, client, pytestmark, _draft, _session, _sign, _sql)


def _reopen(client, sid, reason="BP corrected", pin=None):
    from config import APPROVAL_PIN
    return client.post("/api/notes/reopen", json={
        "session_id": sid, "pin": APPROVAL_PIN if pin is None else pin, "reason": reason})


def _versions(client, note_id):
    return _sql(client, "SELECT version_no, reason, field_values FROM note_versions "
                        "WHERE note_id = :i ORDER BY version_no", i=note_id)


def test_reopen_edit_and_resign_keeps_every_signed_copy(client):
    sid = _session(client, role="SENIOR_DOCTOR")
    note_id = _draft(client, sid, field_values={"findings": "Normal"}).json()["note_id"]
    assert _sign(client, sid, findings="Normal tone").status_code == 200

    res = _reopen(client, sid)
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "amended"

    # Open for changes again, and the live draft writes to it again.
    assert _draft(client, sid, field_values={"findings": "Mild weakness"}).status_code == 200
    cur = client.get("/api/notes/current", params={"uhid": "P1", "template_id": TEMPLATE, "session_id": sid}).json()
    assert cur["status"] == "amended" and cur["signed_versions"] == 1

    # While reopened, the PDF still prints what was signed.
    from routers import note_router
    printed = {}
    orig = note_router.pdf_service.build_note_pdf
    note_router.pdf_service.build_note_pdf = lambda t, n, **kw: printed.update(values=n.field_values, **kw) or b"%PDF"
    try:
        pdf = client.get("/api/notes/pdf", params={"uhid": "P1", "template_id": TEMPLATE, "session_id": sid})
        assert pdf.status_code == 200
        assert printed["values"]["findings"] == "Normal tone" and printed["amended_on"] is None

        signed = _sign(client, sid, findings="Mild weakness")
        assert signed.status_code == 200, signed.text
        assert signed.json()["status"] == "signed" and signed.json()["signed_versions"] == 2

        client.get("/api/notes/pdf", params={"uhid": "P1", "template_id": TEMPLATE, "session_id": sid})
        assert printed["values"]["findings"] == "Mild weakness" and printed["amended_on"]
    finally:
        note_router.pdf_service.build_note_pdf = orig

    versions = _versions(client, note_id)
    assert [v[1] for v in versions] == ["signed", "reopened: BP corrected", "re-signed: BP corrected"]
    assert versions[0][2]["findings"] == "Normal tone"          # first signature untouched
    assert versions[2][2]["findings"] == "Mild weakness"
    # Signed again: frozen again.
    assert _draft(client, sid, field_values={"findings": "x"}).status_code == 409


def test_reopen_needs_pin_reason_and_a_signed_note(client):
    sid = _session(client, role="SENIOR_DOCTOR")
    _draft(client, sid, field_values={"findings": "Normal"})
    assert _reopen(client, sid).status_code == 409             # not signed yet
    assert _sign(client, sid, findings="Normal").status_code == 200
    assert _reopen(client, sid, pin="0000").status_code == 403
    assert _reopen(client, sid, reason="   ").status_code == 409
    rows = _sql(client, "SELECT status FROM notes")
    assert rows[0][0] == "signed"


def test_reopen_refused_when_another_open_note_holds_the_day(client):
    first = _session(client, role="SENIOR_DOCTOR")
    _draft(client, first, field_values={"findings": "a"})
    assert _sign(client, first, findings="a").status_code == 200
    second = _session(client, role="SENIOR_DOCTOR")       # same patient, after sign-off
    assert _draft(client, second, field_values={"findings": "b"}).status_code == 200
    res = _reopen(client, first)
    assert res.status_code == 409 and "another open note" in res.json()["detail"]
