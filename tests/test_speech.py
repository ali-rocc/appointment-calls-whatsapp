import subprocess
from contextlib import contextmanager
from types import SimpleNamespace

import imageio_ffmpeg
import pytest
import requests

from helpers import create_app


@pytest.fixture
def speech_rig(tmp_path):
    sample = tmp_path / "sample.mp3"
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "0.2", str(sample)], check=True)
    received = []
    calls = []

    def synthesize(text, voice, rate, destination):
        received.append((text, voice, rate))
        destination.write_bytes(sample.read_bytes())

    app = create_app(tmp_path / "app", transport=lambda *args, **kwargs: calls.append(args), speech_generator=synthesize)
    app.config["TESTING"] = True
    client = app.test_client()
    headers = {"X-CSRF-Token": client.get("/api/state").json["csrf"]}
    return client, headers, received, calls, tmp_path


def generate(client, headers, **changes):
    payload = dict(text="مرحباً، لتأكيد الحضور اضغط واحد.", voice="ar-SA-ZariyahNeural", rate=0)
    payload.update(changes)
    return client.post("/api/speech", json=payload, headers=headers)


def test_generation_preview_download_and_assignment(speech_rig):
    client, headers, received, calls, _ = speech_rig
    generated = generate(client, headers)
    assert generated.status_code == 200
    audio = generated.json["audio"]
    assert received[0][1] == "ar-SA-ZariyahNeural"
    assert client.get(audio["preview_url"]).mimetype == "audio/mpeg"
    download = client.get(audio["download_url"])
    assert "attachment" in download.headers["Content-Disposition"]
    # Generation alone must not replace the main recording.
    assert "media_id" not in client.get("/api/state").json["settings"]
    used = client.post("/api/audio/use-generated", json={"id": audio["id"], "role": "main"}, headers=headers)
    assert used.status_code == 200
    assert used.json["settings"]["media_id"] == audio["id"]
    assert used.json["settings"]["source"] == "upload"
    assert client.get("/api/audio/preview").mimetype == "audio/mpeg"
    assert not calls


def test_closing_assignment_preserves_main(speech_rig):
    client, headers, _, _, _ = speech_rig
    first = generate(client, headers).json["audio"]["id"]
    client.post("/api/audio/use-generated", json={"id": first, "role": "main"}, headers=headers)
    second = generate(client, headers, text="Thank you.", voice="en-US-JennyNeural", rate=-10).json["audio"]["id"]
    result = client.post("/api/audio/use-generated", json={"id": second, "role": "confirm"}, headers=headers)
    assert result.json["settings"]["media_id"] == first
    assert result.json["settings"]["response_media"]["confirm"]["id"] == second


@pytest.mark.parametrize("change", [{"text": " "}, {"text": "x" * 3001}, {"text": 123},
                                   {"voice": "unknown"}, {"rate": 99}, {"rate": True}])
def test_bad_generation_inputs_do_not_contact_provider(speech_rig, change):
    client, headers, received, _, _ = speech_rig
    assert generate(client, headers, **change).status_code == 400
    assert not received


def test_generation_routes_are_local_and_csrf_protected(speech_rig):
    client, headers, received, _, _ = speech_rig
    assert generate(client, {}).status_code == 403
    assert generate(client, {**headers, "Host": "public.example.com"}).status_code == 403
    assert client.get("/api/speech/voices", headers={"Host": "public.example.com"}).status_code == 403
    assert not received
    assert client.post("/api/audio/use-generated", json={"id": "../settings", "role": "main"}, headers=headers).status_code == 400


def test_provider_failure_leaves_existing_recording_and_no_partial_file(tmp_path):
    def fail(text, voice, rate, destination):
        destination.write_bytes(b"partial")
        raise RuntimeError("Provider error with potentially sensitive text")

    client = create_app(tmp_path, speech_generator=fail).test_client()
    headers = {"X-CSRF-Token": client.get("/api/state").json["csrf"]}
    before = client.get("/api/state").json["settings"]
    response = generate(client, headers)
    assert response.status_code == 502
    assert b"potentially sensitive" not in response.data
    assert client.get("/api/state").json["settings"] == before
    assert not list((tmp_path / "media").glob("*"))


@pytest.mark.parametrize('status, content_type, expected', [(200, 'audio/mpeg', 200),
    (206, 'audio/mpeg; charset=binary', 200), (200, 'text/html', 502), (302, 'audio/mpeg', 502), (401, 'text/html', 502)])
def test_public_audio_check_requires_accessible_mp3_without_redirects(tmp_path, monkeypatch, status, content_type, expected):
    client = create_app(tmp_path).test_client()
    headers = {'X-CSRF-Token': client.get('/api/state').json['csrf']}
    client.post('/api/settings', json={'base_url': 'maqsam.com', 'source': 'url',
        'audio_url': 'https://audio.example.com/menu.mp3'}, headers=headers)
    probes = []
    @contextmanager
    def get(url, **kwargs):
        probes.append((url, kwargs))
        yield SimpleNamespace(status_code=status, headers={'Content-Type': content_type})
    monkeypatch.setattr('app.requests.get', get)
    response = client.post('/api/audio/check', json={}, headers=headers)
    assert response.status_code == expected
    assert probes[0][0] == 'https://audio.example.com/menu.mp3'
    assert probes[0][1]['allow_redirects'] is False
    assert probes[0][1]['stream'] is True
    assert client.post('/api/audio/check', json={}).status_code == 403
    assert len(probes) == 1


def test_public_audio_check_missing_setup_and_timeout_are_safe(tmp_path, monkeypatch):
    client = create_app(tmp_path).test_client()
    headers = {'X-CSRF-Token': client.get('/api/state').json['csrf']}
    assert client.post('/api/audio/check', json={}, headers=headers).status_code == 400
    client.post('/api/settings', json={'base_url': 'maqsam.com', 'source': 'url',
        'audio_url': 'https://audio.example.com/menu.mp3'}, headers=headers)
    def fail(*args, **kwargs):
        raise requests.Timeout('Private request URL and provider details')
    monkeypatch.setattr('app.requests.get', fail)
    result = client.post('/api/audio/check', json={}, headers=headers)
    assert result.status_code == 502
    assert 'tunnel' in result.json['error']
    assert b'Private request' not in result.data
