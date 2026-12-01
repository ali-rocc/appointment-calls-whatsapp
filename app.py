"""Clinic appointment server. Only media and per-call callbacks are public."""
import hashlib
from contextlib import contextmanager
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import threading
import time
from urllib.parse import urlparse

from flask import Flask, abort, g, has_request_context, jsonify, render_template, request, send_file, session
import imageio_ffmpeg
import requests
from speech import VOICES, generate_speech
from call_scripts import CHOICES, MENU_VERSION, choice_for
from credential_store import load_credentials, save_credentials
from workflow import Workflow
from whatsapp_reminders import WhatsAppReminders, appointment_details
from operator_access import OperatorAccess
from confirmed_whatsapp import ConfirmedWhatsApp

ROOT = Path(__file__).resolve().parent
AUDIO_ROLES = ("main", "confirm", "reschedule", "cancel", "invalid", "timeout")


def public_url(value):
    value = value.strip().rstrip("/")
    parsed = urlparse(value)
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or not host or parsed.username or parsed.password
            or parsed.fragment or host == "localhost" or host.endswith((".local", ".localhost"))
            or "." not in host):
        raise ValueError("Use a public HTTPS URL that Maqsam can reach.")
    try:
        if not ipaddress.ip_address(host).is_global:
            raise ValueError("A local or private IP address cannot be reached by Maqsam.")
    except ValueError as exc:
        if re.fullmatch(r"[\d.]+", host) or ":" in host:
            raise ValueError("Use a public HTTPS address.") from exc
    return value


def api_endpoint(value):
    value = value.strip().rstrip("/")
    parsed = urlparse(value if "://" in value else "https://" + value)
    host = parsed.hostname or ""
    if (parsed.scheme != "https" or parsed.username or parsed.password
            or parsed.port not in (None, 443) or parsed.query or parsed.fragment
            or parsed.path not in ("", "/v1/inquiries")
            or not (host == "maqsam.com" or host.endswith(".maqsam.com"))):
        raise ValueError("Enter your Maqsam base API URL from Account Settings (a maqsam.com address).")
    if not host.startswith("api."):
        host = "api." + host
    return "https://" + host + "/v1/inquiries"


def phone_number(value):
    value = re.sub(r"[\s()\-]", "", value.strip())
    if value.startswith("00"):
        value = "+" + value[2:]
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", value):
        raise ValueError("Include the country code, for example +966500000101.")
    return value


def operator_lan(folder):
    """Opt in to one private LAN without exposing operator routes to the tunnel."""
    path = folder / 'network.json'
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
        if value.get('lan') is None:
            return None
        interface = ipaddress.IPv4Interface(value['lan'])
        private_ranges = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')
        if any(interface.network.subnet_of(ipaddress.IPv4Network(block)) for block in private_ranges):
            return interface
    except (ValueError, TypeError, AttributeError):
        pass
    raise ValueError('data/network.json must contain a private LAN address and prefix, such as {"lan": "192.168.1.10/24"}.')


def workstation_server(app, port):
    from waitress import create_server
    # Preserve forwarded headers for the operator guard; never trust them to
    # rewrite the originating address or host.
    bind_host = '0.0.0.0' if app.config['OPERATOR_LAN'] else '127.0.0.1'
    return create_server(app, host=bind_host, port=port, threads=8,
                         clear_untrusted_proxy_headers=False,
                         max_request_body_size=25 * 1024 * 1024)


def create_app(data_dir=None, transport=None, speech_generator=None, start_worker=False, tomorrow_provider=None,
               whatsapp_transport=None, whatsapp_clock=None, whatsapp_time_editing=False, whatsapp_send_now=False):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=secrets.token_hex(32), MAX_CONTENT_LENGTH=25 * 1024 * 1024,
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
                      WHATSAPP_TIME_EDITING=whatsapp_time_editing, WHATSAPP_SEND_NOW=whatsapp_send_now)
    folder = Path(data_dir or ROOT / "data")
    app.config['OPERATOR_LAN'] = operator_lan(folder)
    folder.mkdir(parents=True, exist_ok=True)
    media = folder / "media"
    media.mkdir(exist_ok=True)
    database = folder / "calls.sqlite3"
    credentials = load_credentials(folder)
    if os.environ.get("MAQSAM_ACCESS_KEY") and os.environ.get("MAQSAM_ACCESS_SECRET"):
        credentials.update(key=os.environ["MAQSAM_ACCESS_KEY"], secret=os.environ["MAQSAM_ACCESS_SECRET"])
    lock = threading.RLock()
    post = transport or requests.post
    synthesize = speech_generator or generate_speech
    speech_slots = threading.BoundedSemaphore(2)
    whatsapp = None

    @contextmanager
    def db():
        conn = sqlite3.connect(database, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    with db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, value TEXT NOT NULL);
            INSERT OR IGNORE INTO settings VALUES (1, '{}');
            CREATE TABLE IF NOT EXISTS calls (
                id TEXT PRIMARY KEY, phone TEXT NOT NULL, created REAL NOT NULL,
                inquiry_id TEXT, status TEXT NOT NULL, result TEXT, detail TEXT,
                token_hash TEXT NOT NULL, callbacks INTEGER NOT NULL, last_event TEXT);
            CREATE TABLE IF NOT EXISTS events (
                call_id TEXT NOT NULL, digest TEXT NOT NULL, payload TEXT NOT NULL,
                UNIQUE(call_id, digest));
            CREATE TABLE IF NOT EXISTS generated_audio (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, voice TEXT NOT NULL,
                rate INTEGER NOT NULL, created REAL NOT NULL);
        """)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(calls)")}
        if "menu_version" not in columns:
            conn.execute(f"ALTER TABLE calls ADD COLUMN menu_version INTEGER NOT NULL DEFAULT {MENU_VERSION}")
            # Preserve the meaning of completed calls and late callbacks from the old menu.
            conn.execute("UPDATE calls SET menu_version=1")
        for name, definition in (("mode", "TEXT NOT NULL DEFAULT 'test'"),
                                 ("appointment_ref", "TEXT NOT NULL DEFAULT ''"),
                                 ("provider_http_status", "INTEGER"), ("ended_at", "REAL"),
                                 ("decision_at", "REAL"), ("approved_by", "TEXT")):
            if name not in columns:
                conn.execute(f"ALTER TABLE calls ADD COLUMN {name} {definition}")
        conn.execute("CREATE INDEX IF NOT EXISTS calls_appointment_lookup ON calls(mode,appointment_ref)")
        conn.execute("UPDATE calls SET status='unknown', detail=? WHERE status='submitting'", (
            "The app restarted before the request finished. Check Maqsam → Inquiries before retrying.",))

    def settings():
        with db() as conn:
            return json.loads(conn.execute("SELECT value FROM settings WHERE id=1").fetchone()[0])

    def save_settings(value):
        with db() as conn:
            conn.execute("UPDATE settings SET value=? WHERE id=1", (json.dumps(value),))

    operators = OperatorAccess(app, db, lock, settings, save_settings)

    def audio_url(config):
        if config.get("source", "upload") == "url":
            return config.get("audio_url", "")
        if config.get("public_url") and config.get("media_id"):
            return config["public_url"] + "/media/" + config["media_id"] + ".mp3"
        return ""

    def state():
        config = settings()
        has_credentials = bool(credentials["key"] and credentials["secret"])
        return {"settings": config, "credentials_ready": has_credentials,
                "audio_ready": bool(audio_url(config)),
                "ready": bool(has_credentials and config.get("endpoint") and audio_url(config)),
                "callbacks_ready": bool(config.get("public_url")), "csrf": session.get("csrf"),
                "user": getattr(g, 'operator', None), "operation": operators.pilot()}

    @app.before_request
    def protect():
        if request.path.startswith(("/media/", "/hooks/")) or request.path == "/public/health":
            return
        # Use the actual peer and an exact Host allowlist, never proxy headers.
        # Public tunnels can reach provider routes above, but cannot sign in.
        if any(h in request.headers for h in (
                "Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "CF-Connecting-IP")):
            abort(403)
        try:
            peer = ipaddress.ip_address(request.remote_addr or '')
            host = urlparse('http://' + request.host).hostname
        except ValueError:
            abort(403)
        g.operator_local = peer.is_loopback and host in ('localhost', '127.0.0.1', '::1')
        lan = app.config['OPERATOR_LAN']
        direct_lan = (lan is not None and host == str(lan.ip)
                      and (peer.is_loopback or peer in lan.network))
        if not (g.operator_local or direct_lan):
            abort(403)
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if not secrets.compare_digest(request.headers.get("X-CSRF-Token", ""), session["csrf"]):
                abort(403)
        return operators.protect()

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; media-src 'self' https:; connect-src 'self'; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'")
        if not request.path.startswith("/media/"):
            response.headers["Cache-Control"] = "no-store"
        return operators.after_request(response)

    @app.errorhandler(ValueError)
    def invalid(exc):
        return jsonify(error=str(exc)), 400

    @app.errorhandler(413)
    def too_large(_exc):
        if request.path.startswith('/api/whatsapp'):
            return jsonify(error='WhatsApp request is too large. Keep it under 64 KB.'), 413
        if request.path.startswith("/hooks/"):
            return jsonify(error="Callback payload is too large."), 413
        return jsonify(error="Choose a file smaller than 25 MB (Excel: up to 10 MB)."), 413

    @app.get("/")
    def index():
        return render_template("workflow.html")

    @app.get("/setup")
    def setup():
        return render_template("call_setup.html")

    @app.get("/api/state")
    def get_state():
        return jsonify(state())

    @app.post("/api/operator/shutdown")
    def shutdown_app():
        """Request a clean shutdown of the local workstation server."""
        server = app.extensions.get("workstation_server")
        if server is None:
            return jsonify(error="server_shutdown_unavailable"), 503
        threading.Timer(0.1, server.close).start()
        return jsonify(ok=True, message="The appointment app is shutting down."), 202

    @app.post("/api/settings")
    def update_settings():
        payload = request.get_json()
        with lock:
            config = settings()
            endpoint = api_endpoint(str(payload.get("base_url", "")))
            source = payload.get("source", "upload")
            if source not in ("url", "upload"):
                raise ValueError("Choose an audio source.")
            public = str(payload.get("public_url", "")).strip()
            external = str(payload.get("audio_url", "")).strip()
            if public:
                public = public_url(public)
                if urlparse(public).query or urlparse(public).path not in ("", "/"):
                    raise ValueError("Public app URL should contain only the HTTPS hostname.")
            if external:
                external = public_url(external)
            config.update(endpoint=endpoint, base_url=payload.get("base_url", ""), source=source,
                          public_url=public, audio_url=external,
                          use_closing=payload.get("use_closing", False) is True)
            key = str(payload.get("access_key", "")).strip()
            secret = str(payload.get("access_secret", "")).strip()
            if bool(key) != bool(secret):
                raise ValueError("Enter both the access key and secret together.")
            if key:
                save_credentials(folder, {"key": key, "secret": secret})
                credentials.update(key=key, secret=secret)
            save_settings(config)
        return jsonify(state())

    @app.post("/api/audio")
    def upload_audio():
        role = request.form.get("role", "main")
        if role not in AUDIO_ROLES:
            raise ValueError("Choose a supported recording role.")
        upload = request.files.get("audio")
        if not upload or Path(upload.filename or "").suffix.lower() not in (".mp3", ".wav"):
            raise ValueError("Choose a WAV or MP3 recording.")
        identifier = secrets.token_urlsafe(24)
        original = media / (identifier + ".input")
        output = media / (identifier + ".mp3")
        upload.save(original)
        try:
            # Re-encode both types so a renamed non-audio file cannot become a public asset.
            result = subprocess.run([
                imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error",
                "-protocol_whitelist", "file,pipe", "-f", Path(upload.filename).suffix.lower()[1:],
                "-i", str(original), "-map", "0:a:0",
                "-vn", "-t", "300", "-ac", "1", "-ar", "44100", "-b:a", "96k", str(output)
            ], capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode != 0 or not output.exists() or output.stat().st_size < 100:
                raise ValueError("Could not read that recording. Please use a valid WAV or MP3 file.")
        except (subprocess.TimeoutExpired, OSError) as exc:
            output.unlink(missing_ok=True)
            raise ValueError("Audio conversion failed. Try a shorter recording or check the FFmpeg installation.") from exc
        except ValueError:
            output.unlink(missing_ok=True)
            raise
        finally:
            original.unlink(missing_ok=True)
        with lock:
            config = settings()
            if role == "main":
                config.update(media_id=identifier, media_name=Path(upload.filename).name)
            else:
                config.setdefault("response_media", {})[role] = {
                    "id": identifier, "name": Path(upload.filename).name}
            save_settings(config)
        return jsonify(state())

    @app.get("/api/audio/preview")
    def preview():
        config = settings()
        role = request.args.get("role", "main")
        identifier = config.get("media_id") if role == "main" else config.get("response_media", {}).get(role, {}).get("id")
        if not identifier:
            abort(404)
        return send_file(media / (identifier + ".mp3"), mimetype="audio/mpeg", conditional=True)

    @app.get("/api/speech/voices")
    def speech_voices():
        return jsonify(voices=[{"id": key, **value} for key, value in VOICES.items()])

    @app.post('/api/audio/check')
    def check_public_audio():
        target = audio_url(settings())
        if not target:
            raise ValueError('Create or select a recording and save your public app URL first.')
        try:
            with requests.get(target, headers={'Range': 'bytes=0-1023'}, stream=True,
                              timeout=(5, 12), allow_redirects=False) as response:
                if response.status_code not in (200, 206):
                    return jsonify(error=f'Public audio URL returned HTTP {response.status_code}. Restart your tunnel and make port 8787 public, then save its current HTTPS URL.'), 502
                if response.headers.get('Content-Type', '').split(';')[0].strip().lower() != 'audio/mpeg':
                    return jsonify(error='Public audio URL does not serve an MP3. Make the tunnel public without a sign-in or browser confirmation page.'), 502
        except requests.RequestException:
            return jsonify(error='Public audio URL is unreachable or timed out. Keep your tunnel running, make port 8787 public, and save its current HTTPS URL.'), 502
        return jsonify(ok=True)

    @app.post("/api/speech")
    def speech_generate():
        payload = request.get_json()
        text = payload.get("text", "")
        voice = payload.get("voice", "ar-SA-ZariyahNeural")
        rate = payload.get("rate", 0)
        if not isinstance(text, str) or not text.strip() or len(text) > 3000:
            raise ValueError("Enter between 1 and 3,000 characters of text.")
        if not isinstance(voice, str) or voice not in VOICES:
            raise ValueError("Choose one of the available Arabic or English voices.")
        if type(rate) is not int or rate not in (-20, -10, 0, 10, 20):
            raise ValueError("Choose a supported speech speed.")
        if not speech_slots.acquire(blocking=False):
            return jsonify(error="Two recordings are already being generated. Please wait and try again."), 429
        identifier = secrets.token_urlsafe(24)
        temporary = media / (identifier + ".part")
        output = media / (identifier + ".mp3")
        try:
            synthesize(text.strip(), voice, rate, temporary)
            if not temporary.is_file() or not 100 <= temporary.stat().st_size <= 25 * 1024 * 1024:
                raise RuntimeError("Empty or oversized speech output")
            decoded = subprocess.run([
                imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error",
                "-protocol_whitelist", "file,pipe", "-f", "mp3", "-i", str(temporary),
                "-map", "0:a:0", "-f", "null", "-"
            ], capture_output=True, timeout=25, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if decoded.returncode:
                raise RuntimeError("Invalid speech output")
            temporary.replace(output)
            name = f"{voice.split('Neural')[0]}-{time.strftime('%Y%m%d-%H%M%S')}.mp3"
            with db() as conn:
                conn.execute("INSERT INTO generated_audio VALUES (?,?,?,?,?)", (identifier, name, voice, rate, time.time()))
            return jsonify(audio={"id": identifier, "name": name,
                                  "preview_url": "/api/speech/" + identifier,
                                  "download_url": "/api/speech/" + identifier + "?download=1"})
        except Exception as exc:
            # Do not log the submitted text or provider response, which may contain it.
            app.logger.warning("Speech generation failed (%s)", type(exc).__name__)
            output.unlink(missing_ok=True)
            return jsonify(error="Audio generation failed. Check your internet connection and try again. The speech service may be temporarily unavailable; your existing recordings were kept."), 502
        finally:
            temporary.unlink(missing_ok=True)
            speech_slots.release()

    @app.get("/api/speech/<identifier>")
    def generated_preview(identifier):
        with db() as conn:
            row = conn.execute("SELECT name FROM generated_audio WHERE id=?", (identifier,)).fetchone()
        if not row:
            abort(404)
        return send_file(media / (identifier + ".mp3"), mimetype="audio/mpeg",
                         as_attachment=request.args.get("download") == "1", download_name=row["name"], conditional=True)

    @app.post("/api/audio/use-generated")
    def use_generated():
        payload = request.get_json()
        role = payload.get("role", "main")
        identifier = payload.get("id", "")
        if role not in AUDIO_ROLES or not isinstance(identifier, str):
            raise ValueError("Choose a recording and where to use it.")
        with lock, db() as conn:
            row = conn.execute("SELECT name FROM generated_audio WHERE id=?", (identifier,)).fetchone()
            if not row or not (media / (identifier + ".mp3")).is_file():
                raise ValueError("That recording is no longer available. Generate it again.")
            config = settings()
            if role == "main":
                config.update(media_id=identifier, media_name=row["name"], source="upload")
            else:
                config.setdefault("response_media", {})[role] = {"id": identifier, "name": row["name"]}
            save_settings(config)
        return jsonify(state())

    @app.get("/media/<identifier>.mp3")
    def public_media(identifier):
        if not re.fullmatch(r"[A-Za-z0-9_-]{32}", identifier):
            abort(404)
        path = media / (identifier + ".mp3")
        if not path.is_file():
            abort(404)
        return send_file(path, mimetype="audio/mpeg", conditional=True)

    @app.get("/public/health")
    def health():
        return jsonify(service="maqsam-call-lab", ok=True)

    def get_call(identifier, conn=None):
        # Report/history builders already own a connection. Reuse it for nested
        # lookups instead of reopening the database for every call and reminder.
        if conn is None:
            with db() as reader:
                return get_call(identifier, conn=reader)
        row = conn.execute("SELECT * FROM calls WHERE id=?", (identifier,)).fetchone()
        if not row:
            return None
        call = {key: row[key] for key in row.keys() if key != "token_hash"}
        if row["mode"] == "appointment":
            choice = choice_for(row["result"], row["menu_version"])
            fallback = "NO_RESPONSE" if row["status"] in ("terminated", "rejected") else "UNKNOWN" if row["status"] == "unknown" else "PENDING"
            call.update(patient_response=choice[0] if choice else fallback,
                        response_label=choice[1] if choice else {"NO_RESPONSE": "No response", "UNKNOWN": "Unknown", "PENDING": "Awaiting response"}[fallback],
                        booking_update="NOT_ATTEMPTED")
            if whatsapp is not None:
                call['whatsapp'] = whatsapp.call_test(conn, identifier) or whatsapp.for_appointment(conn, row['appointment_ref'])
                call['whatsapp_confirmation_test'] = bool(call['whatsapp'] and call['whatsapp']['purpose'] == 'test')
                manual = conn.execute('SELECT snapshot FROM manual_appointments WHERE call_id=?', (identifier,)).fetchone()
                if manual:
                    call['appointment'] = json.loads(manual['snapshot'])
        else:
            call.update(patient_response=None, response_label="Greeting test", booking_update=None)
        return call

    @app.get("/api/calls")
    def call_history():
        with db() as conn:
            rows = conn.execute("SELECT id FROM calls ORDER BY created DESC LIMIT 30").fetchall()
        return jsonify(calls=[get_call(row[0]) for row in rows])

    @app.post("/api/calls")
    def start_call():
        return submit_call(request.get_json())

    def submit_call(payload, prepared_config=None):
        number = phone_number(str(payload.get("phone", "")))
        identifier = str(payload.get("request_id", ""))
        if not re.fullmatch(r"[a-f0-9-]{36}", identifier):
            raise ValueError("Refresh the page and try again; the request identifier is missing.")
        timeout = payload.get("timeout", 60)
        if not isinstance(timeout, int) or not 10 <= timeout <= 120:
            raise ValueError("Choose a call timeout from 10 to 120 seconds.")
        mode = payload.get("mode", "test")
        if mode not in ("test", "appointment"):
            raise ValueError("Choose a valid call type.")
        confirmation_test = payload.get('whatsapp_confirmation_test', False)
        if type(confirmation_test) is not bool or confirmation_test and (mode != 'appointment' or prepared_config is not None):
            raise ValueError('Use the appointment menu for the call and WhatsApp test.')
        appointment_ref = str(payload.get("appointment_ref", "")).strip()
        if len(appointment_ref) > 100:
            raise ValueError("Appointment reference must be 100 characters or fewer.")
        manual_details = None
        if mode == 'appointment' and payload.get('appointment') is not None and prepared_config is None:
            manual_details = appointment_details(payload['appointment'], number)
            appointment_ref = appointment_ref or manual_details['appointment_id']
        if confirmation_test:
            if not manual_details:
                raise ValueError('Enter sample appointment details for the call and WhatsApp test.')
            appointment_ref = 'whatsapp-test:' + identifier
        with lock:
            old = get_call(identifier)
            if old:
                if old["phone"] != number:
                    raise ValueError("This request was already used for another phone number.")
                if confirmation_test != old.get('whatsapp_confirmation_test', False) or confirmation_test and old.get('appointment') != manual_details:
                    raise ValueError('This request was already used for a different test. Refresh before starting another.')
                return jsonify(call=old)
            operators.check_destination(number)
            config = prepared_config if prepared_config is not None else settings()
            if not (credentials["key"] and credentials["secret"] and config.get("endpoint") and audio_url(config)):
                raise ValueError("Finish connection and audio setup before placing a call.")
            if confirmation_test:
                whatsapp.prepare_call_test(manual_details)
            extras = {}
            if mode == "appointment":
                if not config.get("public_url"):
                    raise ValueError("Add your public app URL so appointment responses can be received and saved.")
                if payload.get("menu_reviewed") is not True:
                    raise ValueError("Preview your recording and confirm that it explains the 1 / 2 / 3 options.")
                recordings = config.get("response_media", {})
                def recording_url(role):
                    item = recordings.get(role)
                    return config["public_url"] + "/media/" + item["id"] + ".mp3" if item else None
                if config.get("use_closing"):
                    endings = [recording_url(role) for role in ("confirm", "reschedule", "cancel")]
                    if not all(endings):
                        raise ValueError("Upload all three closing messages, or turn off closing messages and save setup.")
                    extras["ValidEntriesUrls"] = ",".join(endings)
                for role, field in (("invalid", "InvalidEntryUrl"), ("timeout", "TimeoutUrl")):
                    if recording_url(role):
                        extras[field] = recording_url(role)
            with db() as conn:
                if mode == "appointment" and appointment_ref and conn.execute(
                        "SELECT 1 FROM calls WHERE appointment_ref=? AND mode='appointment'", (appointment_ref,)).fetchone():
                    retry_row = conn.execute("SELECT * FROM appointment_rows WHERE call_id=? AND appointment_id=? AND (retry_of IS NOT NULL OR retry_kind='saturday_reminder')",
                                             (identifier, appointment_ref)).fetchone()
                    if prepared_config is None or not retry_row:
                        raise ValueError("This appointment has already been submitted. Check its existing result.")
                    blocker = workflow.retry_dispatch_blocker(conn, retry_row)
                    if blocker:
                        raise ValueError(blocker)
                recent = conn.execute("SELECT id FROM calls WHERE phone=? AND created>?",
                                      (number, time.time() - 20)).fetchone()
                if recent:
                    return jsonify(error="Wait 20 seconds before calling the same number again."), 429
                token = secrets.token_urlsafe(32)
                conn.execute("INSERT INTO calls (id,phone,created,status,token_hash,callbacks,mode,appointment_ref) VALUES (?,?,?,?,?,?,?,?)",
                             (identifier, number, time.time(), "submitting", hashlib.sha256(token.encode()).hexdigest(),
                              int(bool(config.get("public_url"))), mode, appointment_ref))
                actor = getattr(g, 'operator', None) if has_request_context() else None
                conn.execute('UPDATE calls SET approved_by=? WHERE id=?',
                             (actor['id'] if actor else config.get('approved_by'), identifier))
                if manual_details:
                    conn.execute('INSERT INTO manual_appointments(call_id,snapshot) VALUES(?,?)',
                                 (identifier, json.dumps(manual_details, ensure_ascii=False)))
                if confirmation_test:
                    whatsapp.register_call_test(conn, identifier, manual_details)
            auth = (credentials["key"], credentials["secret"])
        form = {"To": number, "InquiryUrl": audio_url(config), "MaxTrials": "0",
                "TimeoutPeriod": str(timeout), "ValidEntries": "1,2,3" if mode == "appointment" else "0,1,2,3,4,5,6,7,8,9,*,#"}
        form.update(extras)
        if config.get("public_url"):
            form["CallbackUrl"] = config["public_url"] + "/hooks/" + identifier + "/" + token
        status, detail, inquiry_id = "unknown", "", None
        provider_http_status = None
        try:
            response = post(config["endpoint"], data=form, auth=auth, timeout=(10, 35), allow_redirects=False)
            provider_http_status = response.status_code
            if response.status_code == 200:
                inquiry_id = response.text.strip()
                if not inquiry_id or len(inquiry_id.encode()) > 255 or "<" in inquiry_id:
                    detail = "Maqsam returned an unexpected response. Check the Inquiries page before trying again."
                    inquiry_id = None
                else:
                    status = "submitted"
                    detail = "Accepted by Maqsam. Waiting for call updates." if config.get("public_url") else (
                        "Accepted by Maqsam. View the outcome in Maqsam → Inquiries; live updates are not configured.")
            elif response.status_code in (400, 401, 403, 404, 422, 429) or 300 <= response.status_code < 400:
                status = "rejected"
                detail = {400: "Maqsam rejected the request. Check that the audio URL is reachable and serves audio/mpeg.",
                          401: "Maqsam rejected the credentials. Check the access key and secret.",
                          403: "Maqsam denied access. Confirm Inquiries is enabled on your account.",
                          404: "Endpoint not found. Check your account’s base API URL.",
                          429: "Maqsam rate limit reached. Wait before trying again."}.get(
                              response.status_code, "Maqsam rejected this request. Check your account configuration.")
            else:
                detail = "Maqsam returned a server error. The call may have been accepted; check Inquiries before retrying."
        except requests.RequestException:
            detail = "The connection ended without a confirmed response. Check Maqsam → Inquiries before retrying."
        with db() as conn:
            # Callbacks may arrive before the HTTP response; preserve their more advanced state.
            conn.execute("UPDATE calls SET inquiry_id=COALESCE(inquiry_id,?), "
                         "status=CASE WHEN status='submitting' THEN ? ELSE status END, "
                         "detail=CASE WHEN status='submitting' THEN ? ELSE detail END, provider_http_status=? WHERE id=?",
                         (inquiry_id, status, detail, provider_http_status, identifier))
            if confirmation_test:
                whatsapp.sync_confirmation(conn, identifier)
        return jsonify(call=get_call(identifier)), 202

    @app.post("/hooks/<identifier>/<token>")
    def callback(identifier, token):
        request.max_content_length = 16 * 1024
        if not re.fullmatch(r"[a-f0-9-]{36}", identifier) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            abort(404)
        # Authenticate before parsing public input or taking the write lock.
        with db() as conn:
            row = conn.execute("SELECT token_hash, callbacks FROM calls WHERE id=?", (identifier,)).fetchone()
        if not row or not row["callbacks"] or not secrets.compare_digest(
                row["token_hash"], hashlib.sha256(token.encode()).hexdigest()):
            abort(404)
        if request.mimetype != "application/x-www-form-urlencoded":
            abort(415)
        allowed = ("InquiryId", "Event", "FromState", "ToState", "Trials", "Result", "Entries", "UnreachableReason", "Length")
        event = {key: request.form[key][:300] for key in allowed if key in request.form}
        inquiry = event.get("InquiryId", "")
        if not inquiry or not event.get("ToState"):
            abort(400)
        encoded = json.dumps(event, sort_keys=True)
        with lock, db() as conn:
            row = conn.execute("SELECT * FROM calls WHERE id=?", (identifier,)).fetchone()
            if not row or not row["callbacks"] or not secrets.compare_digest(
                    row["token_hash"], hashlib.sha256(token.encode()).hexdigest()):
                abort(404)
            if row["inquiry_id"] and row["inquiry_id"] != inquiry:
                abort(400)
            inserted = conn.execute("INSERT OR IGNORE INTO events VALUES (?,?,?)", (
                identifier, hashlib.sha256(encoded.encode()).hexdigest(), encoded)).rowcount
            if not inserted:
                return "", 204
            incoming = event.get("Result")
            if row["mode"] == "appointment" and incoming not in CHOICES:
                incoming = None
            result = row["result"] or incoming
            status = row["status"]
            rank = {"submitting": 0, "unknown": 0, "submitted": 1, "awaiting-connect": 2,
                    "awaiting-entry": 3, "closing": 4, "terminated": 5}
            candidate = event["ToState"]
            if candidate in rank and rank[candidate] >= rank.get(status, 0):
                status = candidate
            detail = row["detail"]
            if result:
                detail = (choice_for(result, row["menu_version"])[1] + " (pressed " + result + "). Booking system not updated."
                          if row["mode"] == "appointment" else "Recipient pressed " + result + ".")
            elif event.get("UnreachableReason"):
                detail = "Not reached: " + event["UnreachableReason"]
            elif event.get("Event") == "timeout":
                detail = "No keypad response before the timeout."
            elif status == "terminated" and not detail:
                detail = "Call ended without a keypad response."
            elif status == "awaiting-entry":
                detail = "Connected. Playing your recording."
            elif status == "awaiting-connect":
                detail = "Maqsam is calling the recipient."
            if status == "terminated" and detail and detail.startswith(("Accepted by", "Connected.", "Maqsam is")):
                detail = "Call ended without a keypad response."
            conn.execute("UPDATE calls SET inquiry_id=?, status=?, result=?, detail=?, last_event=? WHERE id=?",
                         (inquiry, status, result, detail, event.get("Event"), identifier))
            if result and not row['result']:
                conn.execute('UPDATE calls SET decision_at=? WHERE id=?', (time.time(), identifier))
            if status == "terminated":
                conn.execute("UPDATE calls SET ended_at=COALESCE(ended_at,?) WHERE id=?", (time.time(), identifier))
            if whatsapp is not None:
                whatsapp.sync_confirmation(conn, identifier)
        return "", 204

    workflow = Workflow(app, db, lock, media, settings, save_settings, credentials, synthesize, submit_call, get_call, tomorrow_provider)
    app.extensions["workflow"] = workflow
    whatsapp = WhatsAppReminders(app, db, lock, folder, settings, save_settings,
                                transport=whatsapp_transport, clock=whatsapp_clock)
    app.extensions['whatsapp'] = whatsapp
    from staff_confirmation import StaffConfirmation
    app.extensions['staff_confirmation'] = StaffConfirmation(app, whatsapp)
    from saturday_calls import SaturdayCalls
    app.extensions['saturday_calls'] = SaturdayCalls(app, whatsapp)
    app.extensions['confirmed_whatsapp'] = ConfirmedWhatsApp(app, whatsapp)
    from manual_whatsapp import ManualWhatsApp
    app.extensions['manual_whatsapp'] = ManualWhatsApp(app, whatsapp)
    if whatsapp_time_editing:
        from whatsapp_message_time import register_time_editing
        register_time_editing(app, whatsapp, app.extensions['confirmed_whatsapp'])
    if start_worker:
        workflow.start_worker()
        whatsapp.start_worker()
    return app


if __name__ == "__main__":
    import logging
    import socket
    port = int(os.environ.get("PORT", "8787"))
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            raise SystemExit(f"Port {port} is already in use. Stop the existing Call Lab server before starting another.")
    # Avoid writing public media/callback tokens into request logs.
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    app = create_app(start_worker=True, whatsapp_time_editing=True, whatsapp_send_now=False)
    server = workstation_server(app, port)
    app.extensions["workstation_server"] = server
    print(f'On this PC: http://127.0.0.1:{port}', flush=True)
    if app.config['OPERATOR_LAN']:
        print(f'On the local network: http://{app.config["OPERATOR_LAN"].ip}:{port}', flush=True)
    server.run()
