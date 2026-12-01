import io
import json
import sqlite3
import uuid
import wave
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest
import requests

from app import api_endpoint, phone_number, public_url
from helpers import create_app


@pytest.fixture
def rig(tmp_path):
    sent = []

    def post(url, **kwargs):
        sent.append((url, kwargs))
        return SimpleNamespace(status_code=200, text="inquiry-test-123")

    app = create_app(tmp_path, transport=post)
    app.config["TESTING"] = True
    client = app.test_client()
    state = client.get("/api/state").json
    headers = {"X-CSRF-Token": state["csrf"]}
    return app, client, headers, sent, tmp_path


def configure(client, headers, **updates):
    payload = dict(base_url="maqsam.com", access_key="test-key", access_secret="test-secret",
                   source="url", audio_url="https://audio.example.com/greeting.mp3", public_url="")
    payload.update(updates)
    return client.post("/api/settings", json=payload, headers=headers)


def make_call(client, headers, **updates):
    payload = dict(phone="+966 50 000 0101", request_id=str(uuid.uuid4()), timeout=30)
    payload.update(updates)
    return client.post("/api/calls", json=payload, headers=headers)


def test_setup_does_not_dial_and_never_exposes_credentials(rig):
    _, client, headers, sent, tmp = rig
    response = configure(client, headers)
    assert response.json["ready"] is True
    assert not sent
    assert b"test-secret" not in response.data
    assert b"test-key" not in client.get("/api/state").data
    assert b"test-secret" not in (tmp / "calls.sqlite3").read_bytes()


def test_submission_form_auth_no_redial_and_idempotency(rig):
    _, client, headers, sent, _ = rig
    configure(client, headers)
    request_id = str(uuid.uuid4())
    first = make_call(client, headers, request_id=request_id)
    second = make_call(client, headers, request_id=request_id)
    assert first.status_code == 202
    assert first.json["call"]["status"] == "submitted"
    assert second.json["call"]["id"] == first.json["call"]["id"]
    assert len(sent) == 1
    endpoint, options = sent[0]
    assert endpoint == "https://api.maqsam.com/v1/inquiries"
    assert options["auth"] == ("test-key", "test-secret")
    assert options["data"]["To"] == "+966500000101"
    assert options["data"]["MaxTrials"] == "0"
    assert "CallbackUrl" not in options["data"]
    assert options["allow_redirects"] is False
    assert make_call(client, headers).status_code == 429


def test_invalid_phone_and_missing_setup_do_not_dial(rig):
    _, client, headers, sent, _ = rig
    assert make_call(client, headers).status_code == 400
    configure(client, headers)
    assert make_call(client, headers, phone="0500000101").status_code == 400
    assert not sent


def test_public_users_and_csrf_cannot_dial_or_read_history(rig):
    _, client, headers, sent, _ = rig
    configure(client, headers)
    assert client.post("/api/calls", json={}).status_code == 403
    assert client.get("/api/state", headers={"Host": "public.example.com"}).status_code == 403
    assert client.get("/api/calls", headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 403
    assert client.get("/", environ_overrides={"REMOTE_ADDR": "8.8.8.8"}).status_code == 403
    assert client.get("/public/health", headers={"Host": "public.example.com"}).status_code == 200
    assert not sent


def test_callbacks_deduplicate_and_preserve_result_after_termination(rig):
    _, client, headers, sent, tmp = rig
    configure(client, headers, public_url="https://calls.example.com")
    make_call(client, headers)
    hook = urlparse(sent[0][1]["data"]["CallbackUrl"]).path
    event = dict(InquiryId="inquiry-test-123", Event="valid-entry", ToState="closing", Result="1")
    assert client.post(hook, data=event).status_code == 204
    assert client.post(hook, data=event).status_code == 204
    assert client.post(hook, data=dict(InquiryId="inquiry-test-123", Event="hangup", ToState="terminated")).status_code == 204
    assert client.post(hook, data=dict(InquiryId="inquiry-test-123", Event="connect", ToState="awaiting-entry")).status_code == 204
    call = client.get("/api/calls").json["calls"][0]
    assert call["result"] == "1"
    assert call["status"] == "terminated"
    with sqlite3.connect(tmp / "calls.sqlite3") as conn:
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 3
    assert client.post(hook + "wrong", data=event).status_code == 404
    assert client.post(hook, data={**event, "InquiryId": "different"}).status_code == 400


def test_termination_without_key_is_not_confirmation(rig):
    _, client, headers, sent, _ = rig
    configure(client, headers, public_url="https://calls.example.com")
    make_call(client, headers)
    hook = urlparse(sent[0][1]["data"]["CallbackUrl"]).path
    client.post(hook, data=dict(InquiryId="inquiry-test-123", Event="hangup", ToState="terminated"))
    call = client.get("/api/calls").json["calls"][0]
    assert call["result"] is None
    assert "without a keypad response" in call["detail"]


def test_callbacks_authenticate_before_parsing_and_limit_payload(rig):
    _, client, headers, sent, tmp = rig
    configure(client, headers, public_url="https://calls.example.com")
    make_call(client, headers)
    hook = urlparse(sent[0][1]["data"]["CallbackUrl"]).path
    fake_hook = hook.rsplit("/", 1)[0] + "/" + "x" * 43
    assert client.post(fake_hook, json={}).status_code == 404
    oversized = dict(InquiryId="inquiry-test-123", ToState="closing", Result="1", padding="x" * 17000)
    response = client.post(hook, data=oversized)
    assert response.status_code == 413
    assert response.json["error"] == "Callback payload is too large."
    with sqlite3.connect(tmp / "calls.sqlite3") as conn:
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
    assert client.get("/api/calls").json["calls"][0]["result"] is None


@pytest.mark.parametrize("code,status", [(401, "rejected"), (400, "rejected"), (500, "unknown"), (302, "rejected")])
def test_provider_errors_are_honest(tmp_path, code, status):
    app = create_app(tmp_path, transport=lambda *_args, **_kwargs: SimpleNamespace(status_code=code, text="secret-detail"))
    client = app.test_client()
    headers = {"X-CSRF-Token": client.get("/api/state").json["csrf"]}
    configure(client, headers)
    response = make_call(client, headers)
    assert response.json["call"]["status"] == status
    assert b"secret-detail" not in response.data


def test_network_timeout_never_automatically_retries(tmp_path):
    attempts = []

    def post(*_args, **_kwargs):
        attempts.append(1)
        raise requests.Timeout()

    app = create_app(tmp_path, transport=post)
    client = app.test_client()
    headers = {"X-CSRF-Token": client.get("/api/state").json["csrf"]}
    configure(client, headers)
    identifier = str(uuid.uuid4())
    assert make_call(client, headers, request_id=identifier).json["call"]["status"] == "unknown"
    make_call(client, headers, request_id=identifier)
    assert len(attempts) == 1


def test_callback_can_arrive_before_submission_response(tmp_path):
    client = None

    def post(_url, **kwargs):
        hook = urlparse(kwargs["data"]["CallbackUrl"]).path
        with app.test_client() as receiver:
            receiver.post(hook, data=dict(InquiryId="inquiry-test-123", Event="connect", ToState="awaiting-entry"))
        return SimpleNamespace(status_code=200, text="inquiry-test-123")

    app = create_app(tmp_path, transport=post)
    client = app.test_client()
    headers = {"X-CSRF-Token": client.get("/api/state").json["csrf"]}
    configure(client, headers, public_url="https://calls.example.com")
    assert make_call(client, headers).json["call"]["status"] == "awaiting-entry"


def test_wav_conversion_and_public_media(rig):
    _, client, headers, sent, _ = rig
    sample = io.BytesIO()
    with wave.open(sample, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b"\0\0" * 8000)
    sample.seek(0)
    uploaded = client.post("/api/audio", data={"audio": (sample, "test.wav")}, headers=headers)
    assert uploaded.status_code == 200
    identifier = uploaded.json["settings"]["media_id"]
    response = client.get(f"/media/{identifier}.mp3", headers={"Host": "public.example.com"})
    assert response.status_code == 200
    assert response.mimetype == "audio/mpeg"
    assert len(response.data) > 100
    assert client.get("/api/audio/preview").status_code == 200
    configure(client, headers, source="upload", public_url="https://calls.example.com")
    make_call(client, headers)
    assert sent[0][1]["data"]["InquiryUrl"] == f"https://calls.example.com/media/{identifier}.mp3"
    assert client.get("/media/unknown.mp3").status_code == 404


def test_invalid_audio_is_rejected(rig):
    _, client, headers, _, _ = rig
    response = client.post("/api/audio", data={"audio": (io.BytesIO(b"not audio"), "fake.mp3")}, headers=headers)
    assert response.status_code == 400


@pytest.mark.parametrize("url", ["http://audio.example.com/a.mp3", "https://127.0.0.1/a.mp3", "https://10.0.0.1", "https://localhost", "https://user:password@example.com/audio"])
def test_private_or_unsafe_media_urls_rejected(url):
    with pytest.raises(ValueError):
        public_url(url)


def test_credentials_only_go_to_maqsam():
    assert api_endpoint("https://api.maqsam.com/v1/inquiries") == "https://api.maqsam.com/v1/inquiries"
    with pytest.raises(ValueError):
        api_endpoint("https://evil.example.com")
    with pytest.raises(ValueError):
        api_endpoint("https://maqsam.com.evil.example.com")
    assert phone_number("00966500000101") == "+966500000101"
