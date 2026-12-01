"""Preview and save a per-message time without changing appointment identity."""
from datetime import time
import hashlib
import json
import re

from flask import abort, jsonify, request

from whatsapp_reminders import encoded


def with_message_time(details, value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{2}:\d{2}', value):
        raise ValueError('Enter a valid time in HH:MM format.')
    try:
        time.fromisoformat(value)
    except ValueError:
        raise ValueError('Enter a valid time in HH:MM format.')
    updated = dict(details)
    if value == details['time']:
        updated.pop('message_time', None)
    else:
        updated['message_time'] = value
    return updated


def register_time_editing(app, wa, confirmed):
    def payload():
        if not request.is_json or not isinstance(request.get_json(), dict):
            raise ValueError('Use a JSON object for this action.')
        return request.get_json()

    def reviewed_revision(changed, revision):
        return hashlib.sha256(encoded([revision, changed, wa.review_key(changed)]).encode()).hexdigest()

    def response(details, changed, revision):
        return {'preview': wa.preview(changed), 'time': changed.get('message_time') or changed['time'],
                'original_time': details['time'], 'revision': reviewed_revision(changed, revision)}

    def require_review(body, revision):
        if body.get('reviewed') is not True or body.get('revision') != revision:
            raise ValueError('The message changed. Preview the time again before saving.')

    def pending(conn, identifier):
        row = conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone()
        if not row:
            abort(404)
        if not wa.can_edit_message_time(row):
            raise ValueError('Only pending messages can be edited. This message may already have been sent.')
        details = json.loads(row['snapshot'])
        revision = hashlib.sha256(encoded([dict(row), wa.review_key(details)]).encode()).hexdigest()
        return row, details, revision

    @app.post('/api/whatsapp/<identifier>/message-time/preview')
    def preview_reminder_time(identifier):
        body = payload()
        with wa.lock, wa.db() as conn:
            _, details, revision = pending(conn, identifier)
            return jsonify(response(details, with_message_time(details, body.get('time')), revision))

    @app.post('/api/whatsapp/<identifier>/message-time')
    def save_reminder_time(identifier):
        body = payload()
        with wa.lock, wa.db() as conn:
            row, details, revision = pending(conn, identifier)
            changed = with_message_time(details, body.get('time'))
            require_review(body, reviewed_revision(changed, revision))
            # Rechecking the preview also validates the currently selected template.
            preview = wa.preview(changed)
            reviewed = wa.review_key(changed) if row['dispatch_mode'] == 'immediate' else row['reviewed_fingerprint']
            conn.execute('UPDATE whatsapp_reminders SET snapshot=?,reviewed_fingerprint=?,updated=? WHERE id=?',
                         (encoded(changed), reviewed, wa.now(), identifier))
            return jsonify(preview=preview, time=changed.get('message_time') or changed['time'])

    def report_row(conn, batch_id, row_id, body):
        batch = confirmed.view(conn, batch_id, body.get('language', 'ar'))
        row = next((r for r in batch['rows'] if r['id'] == row_id), None)
        if row is None:
            abort(404)
        if not row['can_edit_message_time']:
            raise ValueError('Only eligible, unsent report messages can be edited.')
        return batch, row

    @app.post('/api/confirmed-whatsapp/batches/<batch_id>/rows/<row_id>/message-time/preview')
    def preview_report_time(batch_id, row_id):
        body = payload()
        with wa.lock, wa.db() as conn:
            batch, row = report_row(conn, batch_id, row_id, body)
            return jsonify(response(row['appointment'], with_message_time(row['appointment'], body.get('time')), batch['revision']))

    @app.post('/api/confirmed-whatsapp/batches/<batch_id>/rows/<row_id>/message-time')
    def save_report_time(batch_id, row_id):
        body = payload()
        with wa.lock, wa.db() as conn:
            batch, row = report_row(conn, batch_id, row_id, body)
            changed = with_message_time(row['appointment'], body.get('time'))
            require_review(body, reviewed_revision(changed, batch['revision']))
            preview = wa.preview(changed)
            # Keep the imported language and original time/appointment key untouched.
            saved = json.loads(conn.execute('SELECT snapshot FROM confirmed_whatsapp_rows WHERE id=?', (row_id,)).fetchone()[0])
            saved = with_message_time(saved, body['time'])
            conn.execute('UPDATE confirmed_whatsapp_rows SET snapshot=? WHERE id=?', (encoded(saved), row_id))
            return jsonify(preview=preview, time=changed.get('message_time') or changed['time'])
