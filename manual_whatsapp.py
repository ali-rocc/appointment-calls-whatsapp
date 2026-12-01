"""Add individual appointments to the shared WhatsApp scheduler."""
from datetime import date, datetime
import hashlib
import json
import uuid

from flask import Blueprint, jsonify, request

from appointments import RIYADH, normalize_phone, normalized
from reminder_policy import due_at, expired
from whatsapp_reminders import appointment_details, encoded


class ManualWhatsApp:
    def __init__(self, app, reminders):
        self.app, self.wa = app, reminders
        self.routes()

    def doctors(self, conn):
        names = {}
        for table in ('appointment_rows', 'confirmed_whatsapp_rows'):
            for row in conn.execute(f"SELECT DISTINCT json_extract(snapshot,'$.doctor') FROM {table}"):
                name = row[0]
                if isinstance(name, str) and normalized(name):
                    names.setdefault(normalized(name), name.strip())
        for name in self.wa.settings().get('speech_profile', {}).get('doctor_english', {}):
            if normalized(name):
                names.setdefault(normalized(name), name.strip())
        return sorted(names.values(), key=str.casefold)

    def details(self, conn, payload):
        raw_phone = payload.get('phone')
        phone = normalize_phone(raw_phone) if isinstance(raw_phone, str) and len(raw_phone) <= 40 else ''
        if not phone:
            raise ValueError('manual_phone_required')
        details = appointment_details(payload, phone)
        details['date'] = date.fromisoformat(details['date']).isoformat()
        # Rebuild the canonical identity after date normalization.
        details = appointment_details(details, phone)
        if details['doctor'] not in self.doctors(conn):
            raise ValueError('manual_doctor_required')
        if details['date'] < datetime.fromtimestamp(self.wa.now(), RIYADH).date().isoformat():
            raise ValueError('manual_past_appointment')
        if expired(details['date'], self.wa.now()):
            raise ValueError('manual_window_closed')
        # Reuse the imported booking identity so this appears in its report and
        # cannot duplicate a reminder already created by a call confirmation.
        keys = set()
        for row in conn.execute("""SELECT appointment_id,snapshot FROM appointment_rows
                WHERE json_extract(snapshot,'$.date')=? AND json_extract(snapshot,'$.time')=?""",
                (details['date'], details['time'])):
            original = json.loads(row['snapshot'])
            if (normalized(original.get('patient_name')) == normalized(details['patient_name'])
                    and normalized(original.get('doctor')) == normalized(details['doctor'])):
                keys.add(row['appointment_id'])
        if len(keys) > 1:
            raise ValueError('manual_ambiguous_appointment')
        if keys:
            details['appointment_id'] = keys.pop()
        return details

    def review(self, conn, payload):
        details = self.details(conn, payload)
        config = self.wa.config()
        template = config.get('templates', {}).get(details['language'], {})
        if template.get('name') != 'maqsam':
            raise ValueError('manual_template_required')
        preview = self.wa.preview(details, config)
        existing = self.wa.for_appointment(conn, details['appointment_id'])
        if not existing:
            canonical = appointment_details(details, details['phone'])['appointment_id']
            candidate = self.wa.for_appointment(conn, canonical)
            if candidate and candidate['entry_source'] == 'manual':
                existing = candidate
        retryable = bool(existing and existing['entry_source'] == 'manual' and existing['state'] == 'blocked' and not existing['message_id']
                         and not existing['suppressed'])
        due = due_at(details['date'])
        revision = hashlib.sha256(encoded({
            'details': details, 'message': self.wa.review_key(details, config),
            'due': due, 'enabled': config.get('enabled', False),
            'existing': [existing[k] for k in ('id', 'state', 'updated', 'attempts')] if existing else None,
        }).encode()).hexdigest()
        return {'appointment': details, 'preview': preview, 'revision': revision,
                'reminder': existing, 'retryable': retryable, 'due': due,
                'enabled': config.get('enabled', False), 'catch_up': due <= self.wa.now()}

    def enqueue(self, payload):
        if payload.get('reviewed') is not True:
            raise ValueError('manual_review_required')
        with self.wa.lock, self.wa.db() as conn:
            review = self.review(conn, payload)
            details, existing = review['appointment'], review['reminder']
            # Repeated clicks, refreshes and lost responses reuse this appointment's message.
            if existing and not review['retryable']:
                if any(existing['appointment'].get(key) != details[key]
                       for key in ('patient_name', 'phone', 'doctor', 'date', 'time', 'language')):
                    raise ValueError('manual_already_registered')
                if existing['entry_source'] == 'manual' and existing['appointment_key'] != details['appointment_id']:
                    conn.execute('UPDATE whatsapp_reminders SET appointment_key=? WHERE id=?',
                                 (details['appointment_id'], existing['id']))
                    existing = self.wa.for_appointment(conn, details['appointment_id'])
                return {'queued': False, 'reminder': existing}
            if payload.get('revision') != review['revision']:
                raise ValueError('manual_preview_changed')
            config = self.wa.config()
            if not self.wa.token or not config.get('endpoint') or not config.get('integration_id'):
                raise ValueError('Complete Karzoun connection settings.')
            if not self.wa.pilot_ready(conn, config, config['templates'][details['language']]):
                raise ValueError('Send and verify a staff-number test for this template first.')
            self.app.extensions['operators'].check_destination(details['phone'])
            now = self.wa.now()
            identifier = existing['id'] if existing else str(uuid.uuid4())
            if existing:
                conn.execute("""UPDATE whatsapp_reminders SET appointment_key=?,snapshot=?,state='scheduled',error='',
                    reviewed_fingerprint=?,due=?,next_attempt=0,updated=? WHERE id=?""",
                    (details['appointment_id'], encoded(details), self.wa.review_key(details, config), review['due'], now, identifier))
            else:
                conn.execute("""INSERT INTO whatsapp_reminders
                    (id,appointment_key,purpose,snapshot,due,created,updated,dispatch_mode,reviewed_fingerprint,audit_note,entry_source)
                    VALUES(?,?,'reminder',?,?,?,?,'scheduled',?,'Added to scheduler by staff','manual')""",
                    (identifier, details['appointment_id'], encoded(details), review['due'], now, now,
                     self.wa.review_key(details, config)))
            return {'queued': True, 'reminder': self.wa.for_appointment(conn, details['appointment_id'])}

    def routes(self):
        routes = Blueprint('manual_whatsapp', __name__)

        @routes.before_request
        def validate_request():
            if request.method == 'POST':
                request.max_content_length = 16 * 1024
                if not request.is_json or not isinstance(request.get_json(), dict):
                    raise ValueError('Use a JSON object for this action.')

        @routes.get('/api/manual-whatsapp')
        def overview():
            try:
                offset = max(0, int(request.args.get('offset', '0')))
            except ValueError:
                raise ValueError('Use a valid page offset.')
            with self.wa.db() as conn:
                total = conn.execute("SELECT count(*) FROM whatsapp_reminders WHERE entry_source='manual' OR purpose='manual'").fetchone()[0]
                offset = min(offset, max(0, (total - 1) // 5 * 5))
                rows = conn.execute("""SELECT * FROM whatsapp_reminders WHERE entry_source='manual' OR purpose='manual'
                    ORDER BY created DESC,rowid DESC LIMIT 5 OFFSET ?""", (offset,)).fetchall()
                doctors = self.doctors(conn)
            templates = [{'language': language, 'name': template['name'], 'locale': template['language']}
                         for language, template in self.wa.config().get('templates', {}).items()
                         if template['name'] == 'maqsam']
            return jsonify(doctors=doctors, templates=templates, total=total, offset=offset,
                           today=datetime.fromtimestamp(self.wa.now(), RIYADH).date().isoformat(),
                           reminders=[self.wa.status(row) for row in rows])

        @routes.post('/api/manual-whatsapp/preview')
        def preview():
            with self.wa.lock, self.wa.db() as conn:
                return jsonify(self.review(conn, request.get_json()))

        @routes.post('/api/manual-whatsapp/schedule')
        def schedule():
            return jsonify(self.enqueue(request.get_json())), 202

        @routes.post('/api/manual-whatsapp/send')
        def retired_send():
            # An older open browser tab must not submit an immediate message.
            raise ValueError('manual_schedule_required')

        self.app.register_blueprint(routes)
