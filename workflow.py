"""Persistent, single-workstation appointment workflow and background worker."""
import hashlib
from datetime import date, datetime, time as daytime, timedelta
import json
from pathlib import Path
import secrets
import subprocess
import threading
import time
import uuid

from flask import abort, g, jsonify, make_response, request, send_file
import imageio_ffmpeg

from collections import Counter
from response_export import build_response_export
from appointments import RIYADH, assign_reference, normalized, parse_report, tomorrow
from call_scripts import DEFAULT_PROFILE, TEMPLATE_VERSION, CLOSINGS, CLOSING_ROLES, script_for, validate_profile
from retry_scheduler import RetryScheduler
from appointment_activity import AppointmentActivity


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def calling_time(value):
    try:
        parsed = daytime.fromisoformat(value)
        if len(value) != 5 or parsed.isoformat(timespec='minutes') != value:
            raise ValueError()
        return parsed
    except (TypeError, ValueError):
        raise ValueError('invalid_start_time') from None


class Workflow:
    def __init__(self, app, db, lock, media, settings, save_settings, credentials, synthesize, submit, get_call, today=None):
        self.app, self.db, self.lock, self.media = app, db, lock, media
        self.settings, self.save_settings, self.credentials = settings, save_settings, credentials
        self.synthesize, self.submit, self.get_call = synthesize, submit, get_call
        self.tomorrow = today or tomorrow
        self.stop_event = threading.Event()
        self.tick_lock = threading.Lock()
        with db() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS batches (
                    id TEXT PRIMARY KEY, filename TEXT NOT NULL, created REAL NOT NULL,
                    target TEXT NOT NULL, report_dates TEXT NOT NULL, state TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1, error TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS appointment_rows (
                    id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, appointment_id TEXT NOT NULL,
                    snapshot TEXT NOT NULL, reasons TEXT NOT NULL, audio TEXT NOT NULL DEFAULT '{}',
                    call_id TEXT, reconciled INTEGER NOT NULL DEFAULT 0,
                    followup_done INTEGER NOT NULL DEFAULT 0, followup_note TEXT NOT NULL DEFAULT '');
                CREATE INDEX IF NOT EXISTS appointment_lookup ON appointment_rows(appointment_id);
                CREATE INDEX IF NOT EXISTS batch_lookup ON appointment_rows(batch_id);
                CREATE UNIQUE INDEX IF NOT EXISTS one_call_per_row ON appointment_rows(call_id) WHERE call_id IS NOT NULL;
                CREATE TABLE IF NOT EXISTS audio_jobs (
                    hash TEXT PRIMARY KEY, id TEXT NOT NULL, payload TEXT NOT NULL,
                    state TEXT NOT NULL, error TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS admin_access (
                    id INTEGER PRIMARY KEY, pin_hash TEXT NOT NULL,
                    failures INTEGER NOT NULL DEFAULT 0, blocked_until REAL NOT NULL DEFAULT 0);
            """)
            columns = {r[1] for r in conn.execute("PRAGMA table_info(appointment_rows)")}
            if "selected" not in columns:
                conn.execute("ALTER TABLE appointment_rows ADD COLUMN selected INTEGER NOT NULL DEFAULT 1")
            for name in ("retry_of", "retry_kind", "retry_reason"):
                if name not in columns:
                    conn.execute(f"ALTER TABLE appointment_rows ADD COLUMN {name} TEXT")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_retry_per_attempt ON appointment_rows(retry_of) WHERE retry_of IS NOT NULL")
            batch_columns = {r[1] for r in conn.execute('PRAGMA table_info(batches)')}
            for name, kind in (('start_after', 'REAL'), ('approved_by', 'TEXT')):
                if name not in batch_columns:
                    conn.execute(f'ALTER TABLE batches ADD COLUMN {name} {kind}')
            conn.execute("UPDATE batches SET state='paused', error='restart_review' WHERE state IN ('running','preparing')")
            conn.execute("UPDATE audio_jobs SET state='queued' WHERE state='generating'")
            self.migrate_name_references(conn)
            self.migrate_report_dates(conn)
            self.migrate_audio_templates(conn)
        self.scheduler = RetryScheduler(self)
        self.activity = AppointmentActivity(self)
        self.routes()

    def is_admin(self):
        return (getattr(g, 'operator', None) or {}).get('role') == 'admin'

    def retry_blocker(self, conn, source, kind, exclude_call_id=""):
        """Recheck the latest attempt, including callbacks arriving after review."""
        if not source or not source["call_id"]:
            return "retry_not_available"
        call = self.get_call(source["call_id"], conn=conn)
        if not call:
            return "reconcile_required"
        if call["status"] not in ("terminated", "rejected", "unknown"):
            return "retry_call_active"
        if call["status"] == "unknown" and not source["reconciled"]:
            return "reconcile_required"
        staff_confirmation = self.app.extensions.get('staff_confirmation')
        if kind != 'admin' and staff_confirmation and staff_confirmation.active(conn, source['appointment_id']):
            return 'staff_whatsapp_already_confirmed'
        latest = conn.execute("SELECT call_id FROM appointment_rows WHERE appointment_id=? AND call_id IS NOT NULL AND call_id!=? ORDER BY rowid DESC LIMIT 1",
                              (source["appointment_id"], exclude_call_id)).fetchone()
        if latest and latest[0] != source["call_id"]:
            return "retry_not_latest"
        if kind in ("no_response", "automatic") and (call["status"] != "terminated" or call["patient_response"] != "NO_RESPONSE"):
            return "retry_response_changed"
        return ""

    def retry_dispatch_blocker(self, conn, row):
        if row['retry_kind'] == 'saturday_reminder':
            return self.app.extensions['saturday_calls'].dispatch_blocker(conn, row)
        scheduled_blocker = self.scheduler.dispatch_blocker(conn, row)
        if scheduled_blocker:
            return scheduled_blocker
        source = conn.execute("SELECT * FROM appointment_rows WHERE call_id=?", (row["retry_of"],)).fetchone()
        return self.retry_blocker(conn, source, row["retry_kind"], row["call_id"] or "")

    def create_retry(self, identifier, payload):
        kind = payload.get("kind", "no_response")
        if kind not in ("no_response", "admin"):
            raise ValueError("retry_not_available")
        if kind == "admin" and not self.is_admin():
            abort(403, description="admin_required")
        reason = payload.get("reason", "")
        if kind == "admin" and (not isinstance(reason, str) or not reason.strip() or len(reason) > 500):
            raise ValueError("retry_reason_required")
        with self.lock, self.db() as conn:
            source = conn.execute("SELECT * FROM appointment_rows WHERE id=?", (identifier,)).fetchone()
            if not source or not source["call_id"] or payload.get("previous_call_id") != source["call_id"]:
                raise ValueError("retry_not_available")
            self.scheduler.cancel(conn, appointment_id=source['appointment_id'])
            # One durable draft per previous attempt makes repeated clicks idempotent.
            existing = conn.execute("SELECT * FROM appointment_rows WHERE retry_of=?", (source["call_id"],)).fetchone()
            if existing:
                if existing['retry_kind'] == 'automatic' and not existing['call_id']:
                    conn.execute("UPDATE appointment_rows SET retry_kind='no_response' WHERE id=?", (existing['id'],))
                if kind == "admin" and existing["retry_kind"] != "admin" and not existing["call_id"]:
                    blocker = self.retry_blocker(conn, source, kind)
                    if blocker:
                        raise ValueError(blocker)
                    conn.execute("UPDATE appointment_rows SET retry_kind='admin',retry_reason=? WHERE id=?", (reason.strip(), existing["id"]))
                    conn.execute("UPDATE batches SET state='review',revision=revision+1,error='' WHERE id=?", (existing["batch_id"],))
                conn.execute("UPDATE batches SET state='review',revision=revision+1,error='' WHERE id=? AND state='archived' AND EXISTS (SELECT 1 FROM appointment_rows WHERE batch_id=? AND call_id IS NULL)",
                             (existing["batch_id"], existing["batch_id"]))
                return existing["batch_id"]
            blocker = self.retry_blocker(conn, source, kind)
            if blocker:
                raise ValueError(blocker)
            snapshot = json.loads(source["snapshot"])
            snapshot.pop('call_reference_date', None)  # A staff callback uses its own calling day.
            batch_id, row_id = str(uuid.uuid4()), str(uuid.uuid4())
            profile = self.profile()
            previous_audio = json.loads(source["audio"])
            audio = '{}'
            try:
                texts = [self.script(snapshot, profile), *CLOSINGS[snapshot["language"]]]
                keys = [digest({"text": text, "voice": profile["voice_" + snapshot["language"]],
                                "rate": profile["rate"], "version": TEMPLATE_VERSION}) for text in texts]
                if (previous_audio == {"main": keys[0], "closings": keys[1:]}
                        and self.audio_state(conn, previous_audio)[0] == "ready"):
                    audio = source["audio"]
            except ValueError:
                pass  # The draft displays missing clinic/pronunciation settings for review.
            conn.execute("INSERT INTO batches (id,filename,created,target,report_dates,state) VALUES (?,?,?,?,?,'review')",
                         (batch_id, "Callback · " + snapshot["patient_name"], time.time(), snapshot["date"], encoded([snapshot["date"]])))
            conn.execute("""INSERT INTO appointment_rows
                (id,batch_id,appointment_id,snapshot,reasons,audio,selected,retry_of,retry_kind,retry_reason)
                VALUES (?,?,?,?,'[]',?,1,?,?,?)""",
                         (row_id, batch_id, source["appointment_id"], encoded(snapshot), audio, source["call_id"],
                          kind, reason.strip() if kind == "admin" else "No response callback"))
            return batch_id

    def migrate_audio_templates(self, conn):
        """Require renewed preparation/review for unsent recordings from older templates."""
        changed = set()
        for row in conn.execute("SELECT id,batch_id,audio FROM appointment_rows WHERE call_id IS NULL").fetchall():
            audio = json.loads(row["audio"])
            if not audio:
                continue
            job = conn.execute("SELECT payload FROM audio_jobs WHERE hash=?", (audio.get("main"),)).fetchone()
            if (not job or json.loads(job[0]).get("version") != TEMPLATE_VERSION
                    or len(audio.get("closings", [])) != len(CLOSING_ROLES)):
                conn.execute("UPDATE appointment_rows SET audio='{}' WHERE id=?", (row["id"],))
                changed.add(row["batch_id"])
        for identifier in changed:
            conn.execute("UPDATE batches SET revision=revision+1,state=CASE WHEN state='archived' THEN state ELSE 'review' END,error='audio_updated' WHERE id=?",
                         (identifier,))

    def migrate_report_dates(self, conn):
        """Remove the old tomorrow-only exclusions from already uploaded reports."""
        changed = set()
        for row in conn.execute("SELECT id,batch_id,reasons FROM appointment_rows WHERE call_id IS NULL").fetchall():
            reasons = json.loads(row["reasons"])
            if "wrong_date" not in reasons:
                continue
            reasons.remove("wrong_date")
            conn.execute("UPDATE appointment_rows SET reasons=?,selected=?,audio='{}' WHERE id=?",
                         (encoded(reasons), int(not reasons), row["id"]))
            changed.add(row["batch_id"])
        for batch in conn.execute("SELECT id,target,report_dates,error FROM batches").fetchall():
            dates = json.loads(batch["report_dates"])
            target = dates[0] if dates else ""
            if target != batch["target"]:
                conn.execute("UPDATE batches SET target=? WHERE id=?", (target, batch["id"]))
            if batch["error"] == "stale_batch":
                changed.add(batch["id"])
        for identifier in changed:
            conn.execute("UPDATE batches SET revision=revision+1,state=CASE WHEN state='archived' THEN state ELSE 'review' END,error='' WHERE id=?",
                         (identifier,))

    def submission_reason(self, conn, row):
        if conn.execute("SELECT 1 FROM appointment_rows WHERE appointment_id=? AND call_id IS NOT NULL",
                        (row["appointment_id"],)).fetchone() or conn.execute(
                "SELECT 1 FROM calls WHERE appointment_ref=? AND mode='appointment'", (row["appointment_id"],)).fetchone():
            return "already_submitted"
        if row.get("reference_source") == "name":
            # A changed time/doctor after a prior call cannot safely be inferred to
            # be a new booking. Keep it visible for staff to reconcile manually.
            for previous in conn.execute("SELECT snapshot FROM appointment_rows WHERE call_id IS NOT NULL"):
                snapshot = json.loads(previous[0])
                if (normalized(snapshot["patient_name"]) == normalized(row["patient_name"])
                        and snapshot["date"] == row["date"]):
                    return "changed_named_appointment"
        return None

    def migrate_name_references(self, conn):
        """Upgrade existing previews once, without reuploading or starting work."""
        changed_batches = set()
        for existing in conn.execute("SELECT * FROM appointment_rows WHERE call_id IS NULL").fetchall():
            snapshot = json.loads(existing["snapshot"])
            reasons = json.loads(existing["reasons"])
            if "missing_appointment_id" not in reasons:
                continue
            reasons.remove("missing_appointment_id")
            assign_reference(snapshot)
            if snapshot["appointment_id"]:
                reason = self.submission_reason(conn, snapshot)
                if reason and reason not in reasons:
                    reasons.append(reason)
            conn.execute("UPDATE appointment_rows SET appointment_id=?,snapshot=?,reasons=?,audio='{}',selected=? WHERE id=?",
                         (snapshot["appointment_id"], encoded(snapshot), encoded(reasons), int(not reasons), existing["id"]))
            changed_batches.add(existing["batch_id"])
        for identifier in changed_batches:
            records = conn.execute("SELECT id,appointment_id,reasons FROM appointment_rows WHERE batch_id=?", (identifier,)).fetchall()
            counts = Counter(r["appointment_id"] for r in records if r["appointment_id"])
            for row in records:
                reasons = json.loads(row["reasons"])
                if counts[row["appointment_id"]] > 1 and "duplicate_appointment" not in reasons:
                    conn.execute("UPDATE appointment_rows SET reasons=?,selected=0 WHERE id=?",
                                 (encoded([*reasons, "duplicate_appointment"]), row["id"]))
            conn.execute("UPDATE batches SET revision=revision+1,state=CASE WHEN state='archived' THEN state ELSE 'review' END,error='' WHERE id=?",
                         (identifier,))

    def profile(self):
        return {**DEFAULT_PROFILE, **self.settings().get("speech_profile", {})}

    def batch(self, conn, identifier):
        batch = conn.execute("SELECT * FROM batches WHERE id=?", (identifier,)).fetchone()
        if not batch:
            abort(404)
        return dict(batch)

    def mutable(self, batch):
        if batch["state"] == "archived":
            raise ValueError("archived_batch")

    def check_revision(self, batch, payload):
        if payload.get("revision") != batch["revision"]:
            raise ValueError("review_changed")

    def ready_connection(self):
        config = self.settings()
        return bool(config.get("endpoint") and config.get("public_url") and
                    self.credentials["key"] and self.credentials["secret"])

    def calling_limit(self):
        # Zero deliberately means all selected appointments, not a provider limit.
        return self.settings().get("max_active_calls", 1)

    def active_calls(self, conn):
        return conn.execute("""SELECT id,phone FROM calls
            WHERE status IN ('submitting','submitted','awaiting-connect','awaiting-entry','closing')
            AND (created>? OR id IN (SELECT call_id FROM appointment_rows WHERE call_id IS NOT NULL))""",
                            (time.time() - 300,)).fetchall()

    def import_file(self, content, filename):
        report = parse_report(content, filename)
        identifier = str(uuid.uuid4())
        with self.lock, self.db() as conn:
            self.scheduler.cancel(conn)
            conn.execute("UPDATE batches SET state='archived' WHERE state!='archived' AND NOT EXISTS "
                         "(SELECT 1 FROM appointment_rows r WHERE r.batch_id=batches.id AND r.retry_kind='saturday_reminder')")
            conn.execute("INSERT INTO batches (id,filename,created,target,report_dates,state) VALUES (?,?,?,?,?,'review')",
                         (identifier, Path(filename).name, time.time(), report["target_date"], encoded(report["report_dates"])))
            for row in report["rows"]:
                reasons = list(row.pop("reasons"))
                if row["appointment_id"]:
                    previous = conn.execute("SELECT snapshot FROM appointment_rows WHERE appointment_id=? ORDER BY rowid DESC LIMIT 1",
                                            (row["appointment_id"],)).fetchone()
                    if previous:
                        row["language"] = json.loads(previous[0])["language"]
                    reason = self.submission_reason(conn, row)
                    if reason:
                        reasons.append(reason)
                conn.execute("INSERT INTO appointment_rows (id,batch_id,appointment_id,snapshot,reasons) VALUES (?,?,?,?,?)",
                             (str(uuid.uuid4()), identifier, row["appointment_id"], encoded(row), encoded(reasons)))
        return identifier

    def script(self, snapshot, profile):
        today = (date.fromisoformat(snapshot['call_reference_date']) if snapshot.get('call_reference_date')
                 else date.fromisoformat(self.tomorrow()) - timedelta(days=1))
        return script_for(snapshot, profile, reference_date=today)

    def job(self, conn, text, language, profile):
        payload = {"text": text, "voice": profile["voice_" + language], "rate": profile["rate"], "version": TEMPLATE_VERSION}
        key = digest(payload)
        old = conn.execute("SELECT * FROM audio_jobs WHERE hash=?", (key,)).fetchone()
        if old and old["state"] == "ready" and not (self.media / (old["id"] + ".mp3")).is_file():
            conn.execute("UPDATE audio_jobs SET state='queued' WHERE hash=?", (key,))
        conn.execute("INSERT OR IGNORE INTO audio_jobs (hash,id,payload,state) VALUES (?,?,?,'queued')",
                     (key, secrets.token_urlsafe(24), encoded(payload)))
        conn.execute("UPDATE audio_jobs SET state='queued',error='' WHERE hash=? AND state='failed'", (key,))
        return key

    def prepare(self, identifier, payload):
        with self.lock, self.db() as conn:
            batch = self.batch(conn, identifier)
            self.mutable(batch)
            self.check_revision(batch, payload)
            if payload.get("approved") is not True:
                raise ValueError("approve_list")
            profile = self.profile()
            rows = conn.execute("SELECT * FROM appointment_rows WHERE batch_id=? AND call_id IS NULL", (identifier,)).fetchall()
            eligible = [r for r in rows if r["selected"] and not json.loads(r["reasons"])]
            if not eligible:
                raise ValueError("no_eligible")
            # Validate all scripts before scheduling any work.
            scripts = {r["id"]: self.script(json.loads(r["snapshot"]), profile) for r in eligible}
            closings = {lang: [self.job(conn, t, lang, profile) for t in CLOSINGS[lang]] for lang in ("ar", "en")}
            for row in eligible:
                snapshot = json.loads(row["snapshot"])
                lang = snapshot["language"]
                audio = {"main": self.job(conn, scripts[row["id"]], lang, profile), "closings": closings[lang]}
                conn.execute("UPDATE appointment_rows SET audio=? WHERE id=?", (encoded(audio), row["id"]))
            conn.execute("UPDATE batches SET state='preparing',error='' WHERE id=?", (identifier,))

    def audio_state(self, conn, audio, snapshot=None):
        if not audio:
            return "not_prepared", []
        if len(audio.get("closings", [])) != len(CLOSING_ROLES):
            return "not_prepared", []
        keys = [audio["main"], *audio["closings"]]
        jobs = [conn.execute("SELECT * FROM audio_jobs WHERE hash=?", (k,)).fetchone() for k in keys]
        if any(j and json.loads(j["payload"]).get("version") != TEMPLATE_VERSION for j in jobs):
            return "not_prepared", []
        if snapshot is not None and jobs[0]:
            try:
                current_text = self.script(snapshot, self.profile())
            except ValueError:
                return "not_prepared", []
            if json.loads(jobs[0]["payload"])["text"] != current_text:
                return "not_prepared", []
        if any(not j or j["state"] == "failed" for j in jobs):
            return "failed", jobs
        if any(j["state"] != "ready" for j in jobs):
            return "preparing", jobs
        if any(not (self.media / (j["id"] + ".mp3")).is_file() for j in jobs):
            return "failed", jobs
        return "ready", jobs

    def view(self, identifier):
        with self.lock, self.db() as conn:
            batch = self.batch(conn, identifier)
            self.activity.describe(conn, batch)
            batch["report_dates"] = json.loads(batch["report_dates"])
            batch['waiting_for_start'] = bool(batch['state'] == 'running' and batch['start_after'] and batch['start_after'] > time.time())
            result = []
            for record in conn.execute("SELECT * FROM appointment_rows WHERE batch_id=? ORDER BY rowid", (identifier,)).fetchall():
                row = dict(record)
                snapshot = json.loads(row.pop("snapshot"))
                row.update(snapshot)
                row["reasons"] = json.loads(row["reasons"])
                row["audio_state"], jobs = self.audio_state(
                    conn, json.loads(row.pop("audio")), snapshot if not row["call_id"] else None)
                row["preview_url"] = "/api/workflow/audio/" + jobs[0]["id"] if jobs and jobs[0] and jobs[0]["state"] == "ready" else None
                row["closing_urls"] = ["/api/workflow/audio/" + j["id"] for j in jobs[1:] if j and j["state"] == "ready"]
                row["response_recordings"] = [
                    {"role": role, "script": json.loads(job["payload"])["text"],
                     "url": "/api/workflow/audio/" + job["id"] if job["state"] == "ready" else None}
                    for role, job in zip(CLOSING_ROLES, jobs[1:]) if job]
                row["call"] = self.get_call(row["call_id"], conn=conn) if row["call_id"] else None
                if row["call_id"] and not row["call"]:
                    row["call"] = {"status": "unknown", "patient_response": "UNKNOWN", "detail": "restart_review", "inquiry_id": None}
                row["attempts"] = []
                for attempt in conn.execute("SELECT id,batch_id,call_id,retry_kind,retry_reason,followup_done,followup_note,reconciled FROM appointment_rows WHERE appointment_id=? AND call_id IS NOT NULL ORDER BY rowid", (row["appointment_id"],)):
                    row["attempts"].append({**dict(attempt), "call": self.get_call(attempt["call_id"], conn=conn)})
                retry = conn.execute("SELECT batch_id,retry_kind,call_id FROM appointment_rows WHERE retry_of=?", (row["call_id"],)).fetchone()
                row["retry_batch_id"] = retry["batch_id"] if retry else None
                row["can_callback"] = bool(row["call_id"] and not retry and not self.retry_blocker(conn, record, "no_response"))
                row["can_admin_retry"] = bool(row["call_id"] and (not retry or (not retry["call_id"] and retry["retry_kind"] != "admin")) and not self.retry_blocker(conn, record, "admin"))
                row["script_error"] = ""
                row["script"] = ""
                if not row["reasons"]:
                    try:
                        row["script"] = (json.loads(jobs[0]["payload"])["text"] if row["call_id"] and jobs and jobs[0]
                                         else self.script(snapshot, self.profile()))
                    except ValueError as exc:
                        row["script_error"] = str(exc)
                row["needs_followup"] = bool(row["call"] and row["call"]["patient_response"] in (
                    "CANCELLATION_REQUESTED", "RESCHEDULE_REQUESTED", "NO_RESPONSE", "UNKNOWN"))
                confirmations = self.app.extensions.get('staff_confirmation')
                row['staff_confirmation_action'] = confirmations.options(conn, record) if confirmations else None
                row['activity'] = self.activity.summary(conn, row['appointment_id'])
                result.append(row)
            batch["rows"] = result
            available = [r for r in result if not r["reasons"] and not r["call_id"]]
            eligible = [r for r in available if r["selected"]]
            batch["counts"] = {"patients": sum(bool(r["patient_name"]) for r in result),
                               "eligible": len(eligible), "available": len(available),
                               "excluded": sum(bool(r["reasons"]) or not r["selected"] for r in result),
                               "audio_ready": sum(r["audio_state"] == "ready" for r in eligible),
                               "called": sum(bool(r["call_id"]) for r in result),
                               "active": sum(bool(r["call"] and r["call"]["status"] in (
                                   "submitting", "submitted", "awaiting-connect", "awaiting-entry", "closing")) for r in result),
                               "followup": sum(bool(r['activity'] and r['activity']['needs_followup']) for r in result)}
            batch["can_start"] = bool(eligible and all(r["audio_state"] == "ready" and not r["script_error"] for r in eligible)
                                      and self.ready_connection()
                                      and batch["state"] not in ("archived", "running"))
        return batch

    def call_history(self, batch_id="", offset=0, limit=50, attention=False, grouped=False, appointment_id="", doctor="", search=""):
        """Read durable call attempts independently of the currently open report."""
        with self.lock, self.db() as conn:
            conditions, params = [], []
            if batch_id:
                conditions.append("(r.batch_id=? OR (c.mode='appointment' AND c.appointment_ref IN "
                    "(SELECT appointment_id FROM appointment_rows WHERE batch_id=? AND appointment_id!='')))")
                params.extend((batch_id,batch_id))
            if appointment_id:
                conditions.append("c.mode='appointment' AND c.appointment_ref=?")
                params.append(appointment_id)
            if grouped:
                conditions.append("(c.mode!='appointment' OR c.appointment_ref='' OR NOT EXISTS "
                    "(SELECT 1 FROM calls newer WHERE newer.mode='appointment' AND newer.appointment_ref=c.appointment_ref AND newer.rowid>c.rowid))")
            where = 'WHERE ' + ' AND '.join(conditions) if conditions else ''
            if attention:
                where += (' AND ' if where else 'WHERE ') + "r.id IS NOT NULL AND r.followup_done=0 AND (c.result IN ('2','3') OR (c.status='unknown' AND r.reconciled=0) OR (c.status IN ('terminated','rejected') AND COALESCE(c.result,'') NOT IN ('1','2','3')))"
            joined = ("FROM calls c LEFT JOIN appointment_rows r ON r.call_id=c.id "
                      "LEFT JOIN batches b ON b.id=r.batch_id "
                      "LEFT JOIN manual_appointments m ON m.call_id=c.id AND c.mode='appointment' ")
            doctor_field = "json_extract(COALESCE(r.snapshot,m.snapshot,'{}'), '$.doctor')"
            # Offer doctors from the entire scope, independently of the selected doctor/page.
            doctors = [row[0] for row in conn.execute(
                "SELECT DISTINCT " + doctor_field + " AS doctor " + joined + where +
                (" AND " if where else "WHERE ") + doctor_field + " IS NOT NULL AND " + doctor_field + "!='' ORDER BY doctor", params)]
            if doctor:
                where += (" AND " if where else "WHERE ") + doctor_field + "=?"
                params.append(doctor)
            if search.strip():
                # Literal name fragments, including Arabic and punctuation; filter before paging.
                where += (" AND " if where else "WHERE ") + "instr(lower(json_extract(COALESCE(r.snapshot,m.snapshot,'{}'), '$.patient_name')),lower(?))>0"
                params.append(search.strip())
            total = conn.execute("SELECT count(*) " + joined + where, params).fetchone()[0]
            records = conn.execute(
                "SELECT c.id AS history_call_id,r.*,b.filename " + joined + where +
                " ORDER BY c.created DESC,c.rowid DESC LIMIT ? OFFSET ?", (*params, limit, offset)).fetchall()
            rows = []
            for record in records:
                row = dict(record)
                call = self.get_call(row.pop("history_call_id"), conn=conn)
                snapshot = json.loads(row.pop("snapshot") or "{}")
                row.pop("audio", None)
                row.update(snapshot)
                row.update(call=call, call_id=call["id"], phone=call["phone"],
                           reasons=[], attempts=[], can_callback=False, can_admin_retry=False,
                           retry_batch_id=None, needs_followup=False)
                if row["id"]:
                    for attempt in conn.execute("SELECT id,batch_id,call_id,retry_kind,retry_reason,followup_done,followup_note,reconciled FROM appointment_rows WHERE appointment_id=? AND call_id IS NOT NULL ORDER BY rowid", (row["appointment_id"],)):
                        row["attempts"].append({**dict(attempt), "call": self.get_call(attempt["call_id"], conn=conn)})
                    retry = conn.execute("SELECT batch_id,call_id,retry_kind FROM appointment_rows WHERE retry_of=?", (call["id"],)).fetchone()
                    row["retry_batch_id"] = retry["batch_id"] if retry else None
                    row["can_callback"] = bool(not retry and not self.retry_blocker(conn, record, "no_response"))
                    row["can_admin_retry"] = bool((not retry or (not retry["call_id"] and retry["retry_kind"] != "admin")) and not self.retry_blocker(conn, record, "admin"))
                    row["needs_followup"] = call["patient_response"] in ("CANCELLATION_REQUESTED", "RESCHEDULE_REQUESTED", "NO_RESPONSE", "UNKNOWN")
                    confirmations = self.app.extensions.get('staff_confirmation')
                    row['staff_confirmation_action'] = confirmations.options(conn, record) if confirmations else None
                else:
                    manual = call.get('appointment', {})
                    row.update(patient_name=manual.get('patient_name', ''), doctor=manual.get('doctor', ''),
                               date=manual.get('date', ''), time=manual.get('time', ''),
                               appointment_id=call.get('appointment_ref', ''), followup_note="", followup_done=0)
                rows.append(row)
                row['activity'] = self.activity.summary(conn, row['appointment_id']) if grouped else None
            return {"rows": rows, "total": total, "offset": offset, "limit": limit, "doctors": doctors}

    def set_profile(self, payload):
        profile = validate_profile(payload)
        with self.lock, self.db() as conn:
            config = self.settings()
            if profile != self.profile():
                config["speech_profile"] = profile
                self.save_settings(config)
                conn.execute("UPDATE appointment_rows SET audio='{}' WHERE call_id IS NULL")
                conn.execute("UPDATE batches SET state='review',revision=revision+1,error='' WHERE state!='archived'")

    def staff_call_time(self):
        return self.settings().get('staff_call_time', '13:00')

    def call_start_time(self, payload):
        start_mode = payload.get('start_mode', 'scheduled')
        if start_mode not in ('scheduled', 'afternoon', 'now'):
            raise ValueError('invalid_start_time')
        now_stamp = time.time()
        now = datetime.fromtimestamp(now_stamp, RIYADH)
        if start_mode == 'now' and not self.is_admin():
            abort(make_response(jsonify(error='admin_required'), 403))
        calling_date = payload.get('calling_date', now.date().isoformat())
        try:
            scheduled_day = date.fromisoformat(calling_date)
            if scheduled_day.isoformat() != calling_date or scheduled_day < now.date() or (start_mode == 'now' and scheduled_day != now.date()):
                raise ValueError()
        except (TypeError, ValueError):
            raise ValueError('invalid_start_time')
        default_time = self.staff_call_time()
        selected_time = payload.get('calling_time', default_time)
        clock = calling_time(selected_time)
        if not self.is_admin() and selected_time != default_time:
            raise ValueError('staff_call_time_changed')
        return now_stamp if start_mode == 'now' else max(now_stamp, datetime.combine(scheduled_day, clock, RIYADH).timestamp())

    def start_batch(self, identifier, payload):
        max_retries = payload.get('max_retries', 0)
        if type(max_retries) is not int or max_retries not in (0, 1, 2, 3):
            raise ValueError('invalid_retry_rule')
        if not self.scheduler.enabled:
            max_retries = 0
        with self.lock, self.db() as conn:
            start_after = self.call_start_time(payload)
            batch = self.batch(conn, identifier)
            self.mutable(batch)
            self.check_revision(batch, payload)
            if batch["state"] == "running":
                return
            if payload.get("reviewed") is not True:
                raise ValueError("review_audio")
            if not self.ready_connection():
                raise ValueError("connection_required")
            rows = conn.execute("SELECT * FROM appointment_rows WHERE batch_id=? AND call_id IS NULL", (identifier,)).fetchall()
            eligible = [r for r in rows if r["selected"] and not json.loads(r["reasons"])]
            if not eligible:
                raise ValueError("no_eligible")
            operation = self.app.extensions['operators'].pilot()
            if operation['mode'] == 'pilot' and len(eligible) > operation['batch_cap']:
                raise ValueError('pilot_batch_limit')
            for row in eligible:
                self.app.extensions['operators'].check_destination(json.loads(row['snapshot'])['phone'])
            self.scheduler.resume(conn, identifier)
            for row in eligible:
                if self.audio_state(conn, json.loads(row["audio"]), json.loads(row["snapshot"]))[0] != "ready":
                    raise ValueError("audio_not_ready")
                if row["retry_of"] or row['retry_kind'] == 'saturday_reminder':
                    blocker = self.retry_dispatch_blocker(conn, row)
                    if blocker:
                        raise ValueError(blocker)
            if self.unresolved(conn):
                raise ValueError("reconcile_required")
            for row in eligible:
                self.scheduler.enroll(conn, row, max_retries)
            conn.execute("UPDATE batches SET state='running',error='',start_after=?,approved_by=? WHERE id=?",
                         (start_after, g.operator['id'], identifier))

    def unresolved(self, conn):
        return conn.execute("""SELECT r.id FROM appointment_rows r LEFT JOIN calls c ON c.id=r.call_id
            WHERE r.call_id IS NOT NULL AND r.reconciled=0 AND (c.id IS NULL OR c.status='unknown') LIMIT 1""").fetchone()

    def tick(self):
        if not self.tick_lock.acquire(blocking=False):
            return
        try:
            self.expire_calls()
            self.scheduler.tick()
            if self.app.extensions.get('saturday_calls'):
                self.app.extensions['saturday_calls'].tick()
            if not self.generate_one():
                # Maqsam accepts inquiries asynchronously. Submit the next selected
                # appointment immediately after acceptance, not after its callback.
                while not self.stop_event.is_set() and self.dispatch_one():
                    pass
        finally:
            self.tick_lock.release()

    def expire_calls(self):
        with self.lock, self.db() as conn:
            conn.execute("""UPDATE calls SET status='unknown',detail='No completion callback within five minutes. Check Maqsam outbound logs.'
                WHERE created<? AND status IN ('submitted','awaiting-connect','awaiting-entry','closing')
                AND id IN (SELECT call_id FROM appointment_rows WHERE call_id IS NOT NULL)""", (time.time() - 300,))
            if self.unresolved(conn):
                conn.execute("UPDATE batches SET state='paused',error='reconcile_required' WHERE state='running'")

    def generate_one(self):
        with self.lock, self.db() as conn:
            job = conn.execute("SELECT * FROM audio_jobs WHERE state='queued' ORDER BY rowid LIMIT 1").fetchone()
            if not job:
                for batch in conn.execute("SELECT id FROM batches WHERE state='preparing'").fetchall():
                    rows = conn.execute("SELECT audio,reasons FROM appointment_rows WHERE batch_id=? AND call_id IS NULL AND selected=1", (batch[0],)).fetchall()
                    failed = any(self.audio_state(conn, json.loads(r["audio"]))[0] != "ready"
                                 for r in rows if not json.loads(r["reasons"]))
                    conn.execute("UPDATE batches SET state=?,error=? WHERE id=?",
                                 ("paused" if failed else "ready", "audio_failed" if failed else "", batch[0]))
                return False
            conn.execute("UPDATE audio_jobs SET state='generating' WHERE hash=?", (job["hash"],))
        temporary = self.media / (job["id"] + ".part")
        output = self.media / (job["id"] + ".mp3")
        state, error = "ready", ""
        try:
            payload = json.loads(job["payload"])
            self.synthesize(payload["text"], payload["voice"], payload["rate"], temporary)
            if not temporary.is_file() or not 100 <= temporary.stat().st_size <= 25 * 1024 * 1024:
                raise ValueError("invalid_audio")
            checked = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error",
                                      "-protocol_whitelist", "file,pipe", "-f", "mp3", "-i", str(temporary), "-f", "null", "-"],
                                     capture_output=True, timeout=25, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if checked.returncode:
                raise ValueError("invalid_audio")
            temporary.replace(output)
        except Exception as exc:
            self.app.logger.warning("Appointment audio failed (%s): %s", type(exc).__name__, exc)
            state, error = "failed", "audio_failed"
            output.unlink(missing_ok=True)
        finally:
            temporary.unlink(missing_ok=True)
        with self.lock, self.db() as conn:
            conn.execute("UPDATE audio_jobs SET state=?,error=? WHERE hash=?", (state, error, job["hash"]))
        return True

    def dispatch_one(self):
        with self.lock, self.db() as conn:
            batch = conn.execute("""SELECT * FROM batches b WHERE state='running'
                AND (start_after IS NULL OR start_after<=?)
                ORDER BY EXISTS(SELECT 1 FROM appointment_rows r WHERE r.batch_id=b.id
                    AND r.call_id IS NULL AND r.selected=1 AND r.reasons='[]') DESC,created LIMIT 1""", (time.time(),)).fetchone()
            if not batch:
                return
            if batch['start_after'] and batch['start_after'] > time.time():
                return False
            if not self.ready_connection():
                conn.execute("UPDATE batches SET state='paused',error='connection_required' WHERE id=?", (batch["id"],))
                return
            if self.unresolved(conn):
                conn.execute("UPDATE batches SET state='paused',error='reconcile_required' WHERE id=?", (batch["id"],))
                return
            active = self.active_calls(conn)
            limit = self.calling_limit()
            if limit and len(active) >= limit:
                return False
            records = conn.execute("SELECT * FROM appointment_rows WHERE batch_id=? AND call_id IS NULL ORDER BY rowid", (batch["id"],)).fetchall()
            pending = [r for r in records if r["selected"] and not json.loads(r["reasons"])]
            operation = self.app.extensions['operators'].pilot()
            submitted_count = conn.execute('SELECT count(*) FROM appointment_rows WHERE batch_id=? AND call_id IS NOT NULL', (batch['id'],)).fetchone()[0]
            if operation['mode'] == 'pilot' and len(pending) + submitted_count > operation['batch_cap']:
                conn.execute("UPDATE batches SET state='paused',error='pilot_batch_limit' WHERE id=?", (batch['id'],))
                return False
            if not pending:
                own_calls = {r[0] for r in conn.execute("SELECT call_id FROM appointment_rows WHERE batch_id=? AND call_id IS NOT NULL", (batch["id"],))}
                if not any(call["id"] in own_calls for call in active):
                    conn.execute("UPDATE batches SET state='complete' WHERE id=?", (batch["id"],))
                return False
            active_phones = {r["phone"] for r in active}
            row = None
            for candidate in pending:
                snapshot = json.loads(candidate["snapshot"])
                # Recheck every reservation, even when multiple submissions happen
                # within one worker turn. Busy family numbers must not block others.
                if candidate["retry_of"] or candidate['retry_kind'] == 'saturday_reminder':
                    blocker = self.retry_dispatch_blocker(conn, candidate)
                    if blocker:
                        conn.execute("UPDATE batches SET state='paused',error=? WHERE id=?", (blocker, batch["id"]))
                        return False
                elif conn.execute("SELECT 1 FROM appointment_rows WHERE appointment_id=? AND call_id IS NOT NULL", (candidate["appointment_id"],)).fetchone() or conn.execute(
                    "SELECT 1 FROM calls WHERE appointment_ref=? AND mode='appointment'", (candidate["appointment_id"],)).fetchone():
                    conn.execute("UPDATE appointment_rows SET reasons=? WHERE id=?", (encoded(["already_submitted"]), candidate["id"]))
                    continue
                if snapshot["phone"] in active_phones or conn.execute(
                    "SELECT 1 FROM calls WHERE phone=? AND created>?", (snapshot["phone"], time.time() - 20)).fetchone():
                    continue
                row = candidate
                break
            if row is None:
                return False
            audio_state, jobs = self.audio_state(conn, json.loads(row["audio"]), snapshot)
            if audio_state != "ready":
                conn.execute("UPDATE batches SET state='paused',error='audio_not_ready' WHERE id=?", (batch["id"],))
                return
            config = self.settings()
            config.update(source="upload", media_id=jobs[0]["id"], use_closing=True,
                          approved_by=batch['approved_by'],
                          response_media={role: {"id": job["id"]} for role, job in zip(CLOSING_ROLES, jobs[1:])})
            call_id = str(uuid.uuid4())
            if row['retry_kind'] == 'saturday_reminder':
                # The Friday follow-up replaces any still-pending hourly retries.
                self.scheduler.cancel(conn, appointment_id=row['appointment_id'])
            conn.execute("UPDATE appointment_rows SET call_id=? WHERE id=?", (call_id, row["id"]))
            payload = {"phone": snapshot["phone"], "request_id": call_id, "mode": "appointment",
                       "appointment_ref": row["appointment_id"], "menu_reviewed": True, "timeout": 60}
        # Reservation is durable before network I/O. Pause affects subsequent reservations.
        try:
            with self.app.app_context():
                self.submit(payload, config)
        except ValueError as exc:
            if not self.get_call(call_id):
                with self.lock, self.db() as conn:
                    conn.execute("UPDATE appointment_rows SET call_id=NULL WHERE id=? AND call_id=?", (row["id"], call_id))
                    conn.execute("UPDATE batches SET state='paused',error=? WHERE id=?", (str(exc), batch["id"]))
                return False
        except Exception as exc:
            self.app.logger.warning("Appointment submission interrupted (%s)", type(exc).__name__)
        call = self.get_call(call_id)
        if call and call["status"] == "rejected":
            with self.lock, self.db() as conn:
                conn.execute("UPDATE batches SET state='paused',error=? WHERE id=? AND state='running'",
                             ("rate_limited" if call.get("provider_http_status") == 429 else "call_rejected", batch["id"]))
        self.expire_calls()
        return bool(call and call["status"] not in ("unknown", "rejected"))

    def run(self):
        while not self.stop_event.is_set():
            try:
                self.tick()
            except Exception as exc:
                self.app.logger.warning("Workflow worker failed (%s)", type(exc).__name__)
                with self.lock, self.db() as conn:
                    conn.execute("UPDATE batches SET state='paused',error='worker_error' WHERE state='running'")
            self.stop_event.wait(1)

    def start_worker(self):
        self.thread = threading.Thread(target=self.run, name="appointment-worker", daemon=True)
        self.thread.start()

    def routes(self):
        app = self.app

        @app.get("/api/workflow")
        def overview():
            with self.db() as conn:
                batches = self.activity.catalog(conn, reports_only=request.args.get('catalog') == 'reports')
                unresolved = [dict(r) for r in conn.execute("""SELECT r.id,r.batch_id,r.appointment_id FROM appointment_rows r
                    LEFT JOIN calls c ON c.id=r.call_id WHERE r.call_id IS NOT NULL AND r.reconciled=0
                    AND (c.id IS NULL OR c.status='unknown')""")]
            return jsonify(tomorrow=self.tomorrow(), batches=batches, reports=[b for b in batches if b['kind']=='report'], profile=self.profile(),
                           automatic_retries_enabled=self.scheduler.enabled,
                           staff_call_time=self.staff_call_time(), calling_today=datetime.fromtimestamp(time.time(), RIYADH).date().isoformat(),
                           retry_limit=self.settings().get('retry_limit', 3) if self.scheduler.enabled else 0,
                           retry_plans=self.scheduler.view(),
                           connection_ready=self.ready_connection(), unresolved=unresolved,
                           max_active_calls=self.calling_limit(),
                           user=g.operator, operation=self.app.extensions['operators'].pilot(),
                           admin_configured=True, admin_unlocked=self.is_admin())

        @app.post("/api/workflow/admin")
        def admin_access():
            return jsonify(error='use_administrator_account'), 409

        @app.post("/api/appointments/<identifier>/retry")
        def retry_appointment(identifier):
            payload = request.get_json()
            if payload.get("kind") == "admin" and not self.is_admin():
                return jsonify(error="admin_required"), 403
            batch_id = self.create_retry(identifier, payload)
            return jsonify(batch=self.view(batch_id)), 201

        @app.post("/api/workflow/calling")
        def calling_settings():
            limit = request.get_json().get("max_active_calls")
            if type(limit) is not int or limit not in (0, 1, 5, 10, 20, 50):
                raise ValueError("invalid_call_limit")
            with self.lock:
                config = self.settings()
                config["max_active_calls"] = limit
                self.save_settings(config)
            return jsonify(max_active_calls=limit)

        @app.post('/api/workflow/call-schedule')
        def call_schedule():
            if not self.is_admin():
                return jsonify(error='admin_required'), 403
            payload = request.get_json()
            if not isinstance(payload, dict):
                raise ValueError('json_object_required')
            value = payload.get('staff_call_time')
            calling_time(value)
            with self.lock:
                config = self.settings()
                config['staff_call_time'] = value
                self.save_settings(config)
            return jsonify(staff_call_time=value)

        @app.post('/api/workflow/retry-rule')
        def retry_rule():
            limit = request.get_json().get('max_retries')
            if type(limit) is not int or limit not in (0, 1, 2, 3):
                raise ValueError('invalid_retry_rule')
            if not self.scheduler.enabled:
                limit = 0
            with self.lock:
                config = self.settings()
                config['retry_limit'] = limit
                self.save_settings(config)
            return jsonify(max_retries=limit)

        @app.post('/api/workflow/retries/cancel')
        def cancel_scheduled_retries():
            root_id = request.get_json().get('root_id')
            if root_id is not None and not isinstance(root_id, str):
                raise ValueError('invalid_retry_rule')
            with self.lock, self.db() as conn:
                self.scheduler.cancel(conn, root_id=root_id)
            return jsonify(ok=True)

        @app.post("/api/workflow/profile")
        def profile():
            self.set_profile(request.get_json())
            return jsonify(ok=True)

        @app.post("/api/imports")
        def upload():
            item = request.files.get("file")
            if not item:
                raise ValueError("excel_required")
            identifier = self.import_file(item.read(10 * 1024 * 1024 + 1), item.filename or "")
            return jsonify(batch=self.view(identifier)), 201

        @app.get("/api/batches/<identifier>")
        def batch_view(identifier):
            return jsonify(batch=self.view(identifier))

        @app.get("/api/workflow/history")
        def history():
            try:
                offset = max(0, int(request.args.get("offset", 0)))
                limit = max(1, min(50, int(request.args.get("limit", 50))))
            except ValueError:
                abort(400)
            return jsonify(self.call_history(request.args.get("batch_id", ""), offset, limit=limit, attention=request.args.get('attention') == '1',
                grouped=request.args.get('view') == 'appointments', appointment_id=request.args.get('appointment_id',''),
                doctor=request.args.get('doctor', ''), search=request.args.get('search', '')))

        @app.get("/api/workflow/history/export")
        def history_export():
            history = self.call_history(request.args.get("batch_id", ""), limit=-1, attention=request.args.get('attention') == '1',
                                        appointment_id=request.args.get('appointment_id',''), doctor=request.args.get('doctor', ''),
                                        search=request.args.get('search', ''))
            for row in history["rows"]:
                # Each history row represents this attempt, including older retries.
                row["attempts"] = []
                row["patient_name"] = row.get("patient_name") or row["phone"]
            history["all_calls"] = True
            output = build_response_export(history, self.profile()["clinic_ar"])
            return send_file(output, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             as_attachment=True, download_name="سجل-جميع-المكالمات.xlsx")

        @app.post("/api/batches/<identifier>/prepare")
        def prepare(identifier):
            self.prepare(identifier, request.get_json())
            return jsonify(batch=self.view(identifier)), 202

        @app.post("/api/batches/<identifier>/start")
        def start(identifier):
            self.start_batch(identifier, request.get_json())
            return jsonify(batch=self.view(identifier)), 202

        @app.post("/api/batches/<identifier>/pause")
        def pause(identifier):
            with self.lock, self.db() as conn:
                self.batch(conn, identifier)
                self.scheduler.cancel(conn, batch_id=identifier)
                if self.app.extensions.get('saturday_calls'):
                    self.app.extensions['saturday_calls'].cancel_batch(conn, identifier)
                conn.execute("UPDATE batches SET state='paused' WHERE id=? AND state='running'", (identifier,))
            return jsonify(batch=self.view(identifier))

        @app.post("/api/appointments/<identifier>/language")
        def language(identifier):
            lang = request.get_json().get("language")
            if lang not in ("ar", "en"):
                raise ValueError("invalid_language")
            with self.lock, self.db() as conn:
                row = conn.execute("SELECT * FROM appointment_rows WHERE id=?", (identifier,)).fetchone()
                if not row:
                    abort(404)
                self.mutable(self.batch(conn, row["batch_id"]))
                if row["call_id"]:
                    raise ValueError("already_submitted")
                snapshot = json.loads(row["snapshot"])
                snapshot["language"] = lang
                conn.execute("UPDATE appointment_rows SET snapshot=?,audio='{}' WHERE id=?", (encoded(snapshot), identifier))
                conn.execute("UPDATE batches SET state='review',revision=revision+1,error='' WHERE id=?", (row["batch_id"],))
            return jsonify(ok=True)

        @app.post("/api/batches/<identifier>/selection")
        def select_appointments(identifier):
            payload = request.get_json()
            with self.lock, self.db() as conn:
                batch = self.batch(conn, identifier)
                self.mutable(batch)
                self.check_revision(batch, payload)
                if batch["state"] == "running":
                    raise ValueError("pause_before_selection")
                rows = conn.execute("SELECT * FROM appointment_rows WHERE batch_id=? AND call_id IS NULL", (identifier,)).fetchall()
                mode = payload.get("mode")
                if mode not in ("automatic", "filtered", "none", "row"):
                    raise ValueError("invalid_selection")
                if mode == "filtered":
                    row_ids = payload.get("row_ids")
                    if not isinstance(row_ids, list) or not all(isinstance(value, str) for value in row_ids):
                        raise ValueError("invalid_selection")
                    selected_ids = set(row_ids)
                    available_rows = {row["id"]: row for row in rows}
                    if not selected_ids.issubset(available_rows):
                        raise ValueError("invalid_selection")
                    if any(json.loads(available_rows[row_id]["reasons"]) for row_id in selected_ids):
                        raise ValueError("ineligible_selection")
                if mode == "row":
                    rows = [r for r in rows if r["id"] == payload.get("row_id")]
                    if not rows or type(payload.get("selected")) is not bool:
                        raise ValueError("invalid_selection")
                    if payload["selected"] and json.loads(rows[0]["reasons"]):
                        raise ValueError("ineligible_selection")
                for row in rows:
                    if mode == "row":
                        selected = payload["selected"]
                    elif mode == "filtered":
                        selected = row["id"] in selected_ids
                    else:
                        selected = mode == "automatic" and not json.loads(row["reasons"])
                    conn.execute("UPDATE appointment_rows SET selected=? WHERE id=?", (int(selected), row["id"]))
                conn.execute("UPDATE batches SET state='review',revision=revision+1,error='' WHERE id=?", (identifier,))
            return jsonify(batch=self.view(identifier))

        @app.post("/api/appointments/<identifier>/followup")
        def followup(identifier):
            payload = request.get_json()
            note = payload.get("note", "")
            if not isinstance(note, str) or len(note) > 1000:
                raise ValueError("invalid_note")
            with self.lock, self.db() as conn:
                row = conn.execute("SELECT * FROM appointment_rows WHERE id=?", (identifier,)).fetchone()
                if not row or not row["call_id"]:
                    abort(404)
                if payload.get("reconciled") is True and not note.strip():
                    raise ValueError("reconciliation_note")
                conn.execute("UPDATE appointment_rows SET followup_done=?,followup_note=?,reconciled=MAX(reconciled,?) WHERE id=?",
                             (int(payload.get("done") is True), note, int(payload.get("reconciled") is True), identifier))
                if payload.get('done') is True:
                    self.scheduler.cancel(conn, appointment_id=row['appointment_id'])
            return jsonify(ok=True)

        @app.get("/api/workflow/audio/<identifier>")
        def workflow_preview(identifier):
            with self.db() as conn:
                job = conn.execute("SELECT id FROM audio_jobs WHERE id=? AND state='ready'", (identifier,)).fetchone()
            if not job:
                abort(404)
            return send_file(self.media / (identifier + ".mp3"), mimetype="audio/mpeg", conditional=True)

        @app.get("/api/batches/<identifier>/export")
        def export(identifier):
            batch = self.view(identifier)
            output = build_response_export(batch, self.profile()["clinic_ar"])
            return send_file(output, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             as_attachment=True, download_name=f"نتائج-المواعيد-{batch['target']}.xlsx")
