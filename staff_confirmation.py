"""Explicit reception confirmations feeding the existing WhatsApp scheduler."""
import hashlib
import json
import uuid

from flask import abort, g, jsonify, request

from reminder_policy import due_at, expired
from whatsapp_reminders import appointment_details, encoded


SOURCES = ('staff_call', 'patient_call', 'patient_message')
ACTIVE_CALLS = ('submitting', 'submitted', 'awaiting-connect', 'awaiting-entry', 'closing')


class StaffConfirmation:
    def __init__(self, app, whatsapp):
        self.wa = whatsapp
        self.workflow = app.extensions['workflow']
        self.routes(app)

    def existing(self, conn, key):
        return conn.execute("SELECT * FROM whatsapp_reminders WHERE appointment_key=? AND purpose='reminder'",
                            (key,)).fetchone()

    def active(self, conn, key):
        existing = self.existing(conn, key)
        receipt = json.loads(existing['staff_confirmation']) if existing else {}
        return bool(receipt and not receipt.get('superseded_by'))

    def candidate(self, conn, identifier):
        row = conn.execute('SELECT * FROM appointment_rows WHERE id=?', (identifier,)).fetchone()
        if not row:
            abort(404)
        if not row['call_id'] or json.loads(row['reasons']):
            raise ValueError('staff_whatsapp_ineligible')
        snapshot = json.loads(row['snapshot'])
        details = appointment_details(snapshot, snapshot['phone'])
        details['appointment_id'] = row['appointment_id']
        if expired(details['date'], self.wa.now()):
            raise ValueError('staff_whatsapp_window_closed')
        calls = conn.execute('''SELECT c.rowid AS sequence,c.id,c.status,c.result,c.decision_at,c.phone,
            COALESCE(r.reconciled,0) AS reconciled,COALESCE(r.snapshot,m.snapshot) AS snapshot FROM calls c
            LEFT JOIN appointment_rows r ON r.call_id=c.id
            LEFT JOIN manual_appointments m ON m.call_id=c.id
            WHERE c.appointment_ref=? AND c.mode='appointment' ORDER BY c.rowid DESC''',
            (row['appointment_id'],)).fetchall()
        if not calls or any(c['status'] in ACTIVE_CALLS for c in calls):
            raise ValueError('staff_whatsapp_call_active')
        latest = calls[0]
        if latest['status'] == 'unknown' and not latest['reconciled']:
            raise ValueError('reconcile_required')
        latest_details = json.loads(latest['snapshot'] or '{}')
        if latest['phone'] != details['phone'] or any(latest_details.get(key) != details[key]
                for key in ('patient_name', 'doctor', 'date', 'time', 'language')):
            raise ValueError('staff_whatsapp_details_changed')
        existing = self.existing(conn, row['appointment_id'])
        if existing:
            if existing['message_id'] or existing['state'] in ('submitting', 'uncertain', 'failed') or existing['attempts']:
                raise ValueError('staff_whatsapp_existing')
            if existing['state'] in ('scheduled', 'blocked') and not existing['suppressed']:
                raise ValueError('staff_whatsapp_existing')
            saved_time = json.loads(existing['snapshot']).get('message_time')
            if saved_time:
                details['message_time'] = saved_time
        return row, details, existing, latest

    def options(self, conn, row):
        if not row['call_id'] or json.loads(row['reasons']):
            return None
        try:
            _, details, _, _ = self.candidate(conn, row['id'])
            return {'available': True, 'due': due_at(details['date'])}
        except ValueError as exc:
            return {'available': False, 'reason': str(exc)}

    def preview(self, conn, identifier):
        row, details, existing, latest = self.candidate(conn, identifier)
        self.wa.app.extensions['operators'].check_destination(details['phone'])
        config = self.wa.config()
        preview = self.wa.preview(details, config)
        due = due_at(details['date'])
        revision = hashlib.sha256(encoded([row['id'], details, dict(latest),
            dict(existing) if existing else None, self.wa.review_key(details, config),
            config.get('enabled', False), due]).encode()).hexdigest()
        return {'appointment': details, 'preview': preview, 'due': due,
                'enabled': config.get('enabled', False), 'revision': revision}

    def routes(self, app):
        @app.get('/api/appointments/<identifier>/confirm-whatsapp')
        def preview_confirmation(identifier):
            with self.wa.lock, self.wa.db() as conn:
                return jsonify(self.preview(conn, identifier))

        @app.post('/api/appointments/<identifier>/confirm-whatsapp')
        def confirm_appointment(identifier):
            payload = request.get_json()
            if not isinstance(payload, dict) or payload.get('confirmed') is not True:
                raise ValueError('staff_whatsapp_confirm_required')
            source, note = payload.get('source'), payload.get('note', '')
            if source not in SOURCES or not isinstance(note, str) or len(note) > 1000:
                raise ValueError('staff_whatsapp_details_required')
            with self.wa.lock, self.wa.db() as conn:
                row = conn.execute('SELECT * FROM appointment_rows WHERE id=?', (identifier,)).fetchone()
                if not row:
                    abort(404)
                existing = self.existing(conn, row['appointment_id'])
                receipt = json.loads(existing['staff_confirmation']) if existing else {}
                # Retrying a request whose response was lost cannot enqueue again.
                if receipt and receipt.get('review_revision') == payload.get('revision'):
                    if receipt.get('superseded_by') or existing['suppressed'] or existing['state'] in ('cancelled', 'expired'):
                        raise ValueError('staff_whatsapp_existing')
                    return jsonify(reminder=self.wa.status(existing))
                reviewed = self.preview(conn, identifier)
                if payload.get('revision') != reviewed['revision']:
                    raise ValueError('staff_whatsapp_preview_changed')
                latest_sequence = conn.execute('SELECT max(rowid) FROM calls WHERE appointment_ref=?',
                                               (row['appointment_id'],)).fetchone()[0]
                receipt = {'source': source, 'note': note.strip(), 'at': self.wa.now(),
                           'user_id': g.operator['id'], 'staff_name': g.operator['display_name'],
                           'last_call_sequence': latest_sequence, 'review_revision': reviewed['revision']}
                reminder_id = existing['id'] if existing else str(uuid.uuid4())
                if existing:
                    conn.execute('''UPDATE whatsapp_reminders SET call_id=?,snapshot=?,due=?,state='scheduled',
                        suppressed=0,staff_cancelled=0,error='',next_attempt=0,staff_confirmation=?,updated=? WHERE id=?''',
                        (row['call_id'], encoded(reviewed['appointment']), reviewed['due'], encoded(receipt),
                         self.wa.now(), reminder_id))
                else:
                    conn.execute('''INSERT INTO whatsapp_reminders
                        (id,appointment_key,call_id,snapshot,due,created,updated,staff_confirmation)
                        VALUES(?,?,?,?,?,?,?,?)''',
                        (reminder_id, row['appointment_id'], row['call_id'], encoded(reviewed['appointment']),
                         reviewed['due'], self.wa.now(), self.wa.now(), encoded(receipt)))
                self.workflow.scheduler.cancel(conn, appointment_id=row['appointment_id'])
                conn.execute('UPDATE appointment_rows SET followup_done=1 WHERE appointment_id=? AND call_id IS NOT NULL',
                             (row['appointment_id'],))
                saved = conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (reminder_id,)).fetchone()
                return jsonify(reminder=self.wa.status(saved)), 201
