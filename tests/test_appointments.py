import io
import sqlite3
import wave
from urllib.parse import urlparse

import pytest

from test_app import rig, configure, make_call


def prepare(rig):
    _, client, headers, sent, _ = rig
    configure(client, headers, public_url="https://calls.example.com")
    response = make_call(client, headers, mode="appointment", menu_reviewed=True, appointment_ref="APT-123")
    assert response.status_code == 202
    return client, headers, sent, urlparse(sent[0][1]["data"]["CallbackUrl"]).path


@pytest.mark.parametrize("key,expected", [("1", "CONFIRMED"), ("2", "RESCHEDULE_REQUESTED"), ("3", "CANCELLATION_REQUESTED")])
def test_choice_mapping_and_late_events(rig, key, expected):
    client, _, sent, hook = prepare(rig)
    assert sent[0][1]["data"]["ValidEntries"] == "1,2,3"
    assert "ValidEntriesUrls" not in sent[0][1]["data"]
    client.post(hook, data=dict(InquiryId="inquiry-test-123", Event="valid-entry", ToState="closing", Result=key))
    client.post(hook, data=dict(InquiryId="inquiry-test-123", Event="hangup", ToState="terminated"))
    client.post(hook, data=dict(InquiryId="inquiry-test-123", Event="connect", ToState="awaiting-entry"))
    call = client.get("/api/calls").json["calls"][0]
    assert call["patient_response"] == expected
    assert call["menu_version"] == 2
    assert call["result"] == key
    assert call["appointment_ref"] == "APT-123"
    assert call["booking_update"] == "NOT_ATTEMPTED"
    assert call["status"] == "terminated"


def test_invalid_key_and_timeout_do_not_become_confirmation(rig):
    client, _, _, hook = prepare(rig)
    client.post(hook, data=dict(InquiryId="inquiry-test-123", Event="invalid-entry", ToState="awaiting-entry", Result="9", Entries="9"))
    assert client.get("/api/calls").json["calls"][0]["patient_response"] == "PENDING"
    client.post(hook, data=dict(InquiryId="inquiry-test-123", Event="timeout", ToState="closing"))
    client.post(hook, data=dict(InquiryId="inquiry-test-123", Event="hangup", ToState="terminated"))
    call = client.get("/api/calls").json["calls"][0]
    assert call["patient_response"] == "NO_RESPONSE"
    assert call["result"] is None
    assert "timeout" in call["detail"]


def test_old_test_calls_not_reclassified(rig):
    _, client, headers, sent, _ = rig
    configure(client, headers, public_url="https://calls.example.com")
    make_call(client, headers)
    hook = urlparse(sent[0][1]["data"]["CallbackUrl"]).path
    client.post(hook, data=dict(InquiryId="inquiry-test-123", ToState="closing", Result="1"))
    call = client.get("/api/calls").json["calls"][0]
    assert call["patient_response"] is None
    assert call["response_label"] == "Greeting test"


def test_missing_callback_and_unreviewed_menu_block_before_dial(rig):
    _, client, headers, sent, _ = rig
    configure(client, headers)
    assert make_call(client, headers, mode="appointment", menu_reviewed=True).status_code == 400
    configure(client, headers, public_url="https://calls.example.com")
    assert make_call(client, headers, mode="appointment").status_code == 400
    assert not sent


def upload(client, headers, role):
    audio = io.BytesIO()
    with wave.open(audio, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b"\0\0" * 8000)
    audio.seek(0)
    response = client.post("/api/audio", data={"audio": (audio, role + ".wav"), "role": role}, headers=headers)
    assert response.status_code == 200
    assert client.get("/api/audio/preview?role=" + role).status_code == 200
    return response.json["settings"]["response_media"][role]["id"]


def test_closing_audio_order_and_invalid_timeout_audio(rig):
    _, client, headers, sent, _ = rig
    configure(client, headers, public_url="https://calls.example.com", use_closing=True)
    assert make_call(client, headers, mode="appointment", menu_reviewed=True).status_code == 400
    assert not sent
    ids = {role: upload(client, headers, role) for role in ("confirm", "reschedule", "cancel", "invalid", "timeout")}
    assert make_call(client, headers, mode="appointment", menu_reviewed=True).status_code == 202
    fields = sent[0][1]["data"]
    assert fields["ValidEntriesUrls"].split(",") == ["https://calls.example.com/media/" + ids[role] + ".mp3" for role in ("confirm", "reschedule", "cancel")]
    assert fields["InvalidEntryUrl"].endswith(ids["invalid"] + ".mp3")
    assert fields["TimeoutUrl"].endswith(ids["timeout"] + ".mp3")


def test_existing_database_migrates_without_reinterpreting_calls(tmp_path):
    from helpers import create_app
    with sqlite3.connect(tmp_path / "calls.sqlite3") as conn:
        conn.execute("CREATE TABLE calls (id TEXT PRIMARY KEY,phone TEXT,created REAL,inquiry_id TEXT,status TEXT,result TEXT,detail TEXT,token_hash TEXT,callbacks INTEGER,last_event TEXT)")
        conn.execute("INSERT INTO calls VALUES ('old','+966500000101',0,'provider-id','terminated','1','Recipient pressed 1.','hash',1,'hangup')")
    app = create_app(tmp_path)
    call = app.test_client().get("/api/calls").json["calls"][0]
    assert call["mode"] == "test"
    assert call["patient_response"] is None


@pytest.mark.parametrize("key,expected,label", [
    ("2", "CANCELLATION_REQUESTED", "Cancellation requested"),
    ("3", "RESCHEDULE_REQUESTED", "Rescheduling requested"),
])
@pytest.mark.parametrize("late_callback", [False, True])
def test_old_menu_results_survive_migration_and_late_callbacks(rig, key, expected, label, late_callback):
    from helpers import create_app
    client, _, _, hook = prepare(rig)
    callback = dict(InquiryId="inquiry-test-123", Event="valid-entry", ToState="closing", Result=key)
    if not late_callback:
        client.post(hook, data=callback)
    with sqlite3.connect(rig[4] / "calls.sqlite3") as conn:
        conn.execute("ALTER TABLE calls DROP COLUMN menu_version")
    restarted = create_app(rig[4]).test_client()
    if late_callback:
        assert restarted.post(hook, data=callback).status_code == 204
    call = restarted.get("/api/calls").json["calls"][0]
    assert call["menu_version"] == 1
    assert call["patient_response"] == expected
    assert call["response_label"] == label
    if late_callback:
        assert label in call["detail"]
    again = create_app(rig[4]).test_client().get("/api/calls").json["calls"][0]
    assert again["menu_version"] == 1 and again["patient_response"] == expected
