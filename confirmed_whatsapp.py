"""Explicitly reviewed WhatsApp sends for confirmed appointments in a report."""
from collections import Counter
from datetime import datetime
import hashlib
import json
import uuid

from flask import Blueprint, abort, jsonify, request

from appointments import RIYADH, normalized, parse_report
from whatsapp_reminders import appointment_details, encoded


class ConfirmedWhatsApp:
    def __init__(self, app, reminders):
        self.app, self.wa = app, reminders
        with self.wa.db() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS confirmed_whatsapp_batches (
                    id TEXT PRIMARY KEY, filename TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS confirmed_whatsapp_rows (
                    id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, snapshot TEXT NOT NULL,
                    reasons TEXT NOT NULL, appointment_key TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS confirmed_whatsapp_batch ON confirmed_whatsapp_rows(batch_id);
            ''')
        self.routes()

    def import_file(self, content, filename):
        report = parse_report(content, filename)
        records = []
        for row in report['rows']:
            reasons = [r for r in row['reasons'] if r != 'not_unconfirmed']
            if normalized(row['status']) not in (normalized('مؤكد'), 'confirmed'):
                reasons.append('not_confirmed')
            key = ''
            if all(row.get(field) for field in ('patient_name', 'doctor', 'date', 'time')):
                key = appointment_details(row, row['phone'])['appointment_id']
            records.append((row, reasons, key))
        counts = Counter(key for _, _, key in records if key)
        identifier = str(uuid.uuid4())
        with self.wa.lock, self.wa.db() as conn:
            conn.execute('INSERT INTO confirmed_whatsapp_batches VALUES(?,?,?)',
                         (identifier, filename[:200], self.wa.now()))
            for row, reasons, key in records:
                if counts[key] > 1 and 'duplicate_appointment' not in reasons:
                    reasons.append('duplicate_appointment')
                conn.execute('INSERT INTO confirmed_whatsapp_rows VALUES(?,?,?,?,?)',
                             (str(uuid.uuid4()), identifier, encoded(row), encoded(reasons), key))
        return identifier

    def view(self, conn, identifier, language):
        batch = conn.execute('SELECT * FROM confirmed_whatsapp_batches WHERE id=?', (identifier,)).fetchone()
        if not batch:
            abort(404)
        if language not in ('ar', 'en'):
            raise ValueError('Choose Arabic or English for the saved template.')
        config = self.wa.config()
        today = datetime.fromtimestamp(self.wa.now(), RIYADH).date().isoformat()
        result, review = [], []
        for row in conn.execute('SELECT * FROM confirmed_whatsapp_rows WHERE batch_id=? ORDER BY rowid', (identifier,)):
            details, reasons = json.loads(row['snapshot']), json.loads(row['reasons'])
            details['language'] = language
            existing = self.wa.for_appointment(conn, row['appointment_key'], purpose='confirmed')
            retryable = bool(existing and existing['dispatch_mode'] == 'immediate' and existing['state'] == 'blocked'
                             and not existing['message_id'] and not existing['suppressed'])
            if existing and not retryable:
                reasons.append('already_registered')
            if details['date'] and details['date'] < today:
                reasons.append('past_appointment')
            preview, key, error = None, '', ''
            if not reasons:
                try:
                    preview = self.wa.preview(details, config)
                    key = self.wa.review_key(details, config)
                except ValueError as exc:
                    reasons.append('template_required')
                    error = str(exc)
            result.append({'id': row['id'], 'appointment': details, 'reasons': reasons,
                           'preview': preview, 'error': error, 'reminder': existing, 'retryable': retryable,
                           'can_edit_message_time': bool(self.app.config.get('WHATSAPP_TIME_EDITING') and not reasons)})
            review.append((row['id'], key, reasons, existing['state'] if existing else None))
        revision = hashlib.sha256(encoded(review).encode()).hexdigest()
        return {**dict(batch), 'rows': result, 'revision': revision, 'language': language,
                'eligible': sum(not row['reasons'] for row in result)}

    def enqueue(self, identifier, payload):
        selected = payload.get('row_ids')
        if (payload.get('reviewed') is not True or not isinstance(selected, list) or not selected
                or len(selected) > 500 or any(not isinstance(key, str) for key in selected)):
            raise ValueError('Review the messages and select up to 500 confirmed appointments.')
        language = payload.get('language', 'ar')
        with self.wa.lock, self.wa.db() as conn:
            batch = self.view(conn, identifier, language)
            rows = {r['id']: r for r in batch['rows']}
            if not set(selected).issubset(rows):
                raise ValueError('Select appointments from this report.')
            # A lost HTTP response or a second click must not enqueue another message.
            if all(rows[key]['reminder'] and not rows[key]['retryable'] for key in selected):
                return {'queued': 0, 'already_registered': len(set(selected))}
            if payload.get('revision') != batch['revision']:
                raise ValueError('The report or message changed. Refresh and review before sending.')
            if any(rows[key]['reasons'] for key in selected):
                raise ValueError('Only eligible confirmed appointments can be sent.')
            operation = self.app.extensions['operators'].pilot()
            registered = sum(bool(row['reminder']) for row in rows.values())
            additional = sum(not rows[key]['reminder'] for key in set(selected))
            if operation['mode'] == 'pilot' and registered + additional > operation['batch_cap']:
                raise ValueError('pilot_batch_limit')
            config = self.wa.config()
            template = config.get('templates', {}).get(language)
            if not self.wa.token or not config.get('endpoint') or not config.get('integration_id'):
                raise ValueError('Complete Karzoun connection settings.')
            if not template or not self.wa.pilot_ready(conn, config, template):
                raise ValueError('Send and verify a staff-number test for this template first.')
            for key in set(selected):
                self.app.extensions['operators'].check_destination(rows[key]['appointment']['phone'])
            now = self.wa.now()
            for key in set(selected):
                details = appointment_details(rows[key]['appointment'], rows[key]['appointment']['phone'])
                if self.app.config.get('WHATSAPP_TIME_EDITING') and rows[key]['appointment'].get('message_time'):
                    details['message_time'] = rows[key]['appointment']['message_time']
                if rows[key]['retryable']:
                    conn.execute('''UPDATE whatsapp_reminders SET state='scheduled',error='',next_attempt=0,
                        snapshot=?,reviewed_fingerprint=?,updated=?,audit_note=? WHERE id=?''',
                        (encoded(details), self.wa.review_key(details, config), now,
                         'Reviewed again: ' + batch['filename'], rows[key]['reminder']['id']))
                    continue
                conn.execute('''INSERT INTO whatsapp_reminders
                    (id,appointment_key,purpose,snapshot,due,created,updated,dispatch_mode,reviewed_fingerprint,audit_note)
                    VALUES(?,?,'confirmed',?,?,?,?,'immediate',?,?)''',
                    (str(uuid.uuid4()), details['appointment_id'], encoded(details), now, now, now,
                     self.wa.review_key(details, config), 'Confirmed report: ' + batch['filename']))
        return {'queued': len(set(selected)), 'already_registered': 0}

    def routes(self):
        routes = Blueprint('confirmed_whatsapp', __name__)

        @routes.before_request
        def validate_request():
            if request.method == 'POST' and not request.path.endswith('/imports'):
                request.max_content_length = 64 * 1024
                if not request.is_json or not isinstance(request.get_json(), dict):
                    raise ValueError('Use a JSON object for this action.')

        @routes.get('/api/confirmed-whatsapp')
        def overview():
            with self.wa.db() as conn:
                batches = [dict(r) for r in conn.execute('SELECT * FROM confirmed_whatsapp_batches ORDER BY created DESC,rowid DESC LIMIT 100')]
            templates = [{'language': lang, 'name': item['name'], 'locale': item['language']}
                         for lang, item in self.wa.config().get('templates', {}).items()]
            return jsonify(batches=batches, templates=templates)

        @routes.post('/api/confirmed-whatsapp/imports')
        def upload():
            item = request.files.get('file')
            if not item:
                raise ValueError('excel_required')
            identifier = self.import_file(item.read(10 * 1024 * 1024 + 1), item.filename or '')
            return jsonify(id=identifier), 201

        @routes.get('/api/confirmed-whatsapp/batches/<identifier>')
        def batch_view(identifier):
            with self.wa.db() as conn:
                return jsonify(batch=self.view(conn, identifier, request.args.get('language', 'ar')))

        @routes.post('/api/confirmed-whatsapp/batches/<identifier>/send')
        def send(identifier):
            return jsonify(self.enqueue(identifier, request.get_json())), 202

        self.app.register_blueprint(routes)
