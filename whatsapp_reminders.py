"""Durable appointment-day WhatsApp outbox, independent of call batches."""
from datetime import date, datetime, time as daytime, timedelta
import hashlib
import json
import os
import re
import threading
import time
import uuid

from flask import Blueprint, abort, jsonify, request

from appointments import RIYADH, assign_reference
from credential_store import crypt
from karzoun import FIELDS, Karzoun, ProviderError, endpoint, fingerprint, verification_fingerprint, parameter_name, parameter_slots, template_params, text_recipe
from reminder_policy import CUTOFF_HOUR, SEND_HOUR, due_at, expired, prior_day_confirmation
from waiting_answer_whatsapp import WaitingAnswerWhatsApp, mapped_template, TEMPLATE_ID


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def appointment_details(payload, phone):
    if not isinstance(payload, dict):
        raise ValueError('Enter appointment details for the WhatsApp reminder.')
    details = {}
    for key in ('patient_name', 'doctor', 'date', 'time'):
        value = payload.get(key, '')
        if not isinstance(value, str) or not value.strip() or len(value) > 200:
            raise ValueError('Enter patient name, doctor, appointment date and start time.')
        details[key] = value.strip()
    try:
        date.fromisoformat(details['date'])
        if not re.fullmatch(r'\d{2}:\d{2}', details['time']):
            raise ValueError()
        daytime.fromisoformat(details['time'])
    except ValueError:
        raise ValueError('Use a valid appointment date and time.')
    details.update(phone=phone, language=payload.get('language', 'ar'), appointment_id='')
    if details['language'] not in ('ar', 'en'):
        raise ValueError('Choose Arabic or English for the reminder.')
    assign_reference(details)
    return details


class WhatsAppReminders:
    def __init__(self, app, db, lock, folder, settings, save_settings, transport=None, clock=None):
        self.app, self.db, self.lock, self.folder = app, db, lock, folder
        self.settings, self.save_settings = settings, save_settings
        self.transport, self.now = transport, clock or time.time
        self.stop_event, self.tick_lock = threading.Event(), threading.Lock()
        self.secret_file = folder / 'karzoun_credentials.bin'
        try:
            self.token = json.loads(crypt(self.secret_file.read_bytes(), decrypt=True))['token']
        except (OSError, ValueError, KeyError):
            self.token = ''
        self.token = os.environ.get('KARZOUN_APP_TOKEN') or self.token
        with self.lock, db() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS manual_appointments (
                    call_id TEXT PRIMARY KEY, snapshot TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS whatsapp_reminders (
                    id TEXT PRIMARY KEY, appointment_key TEXT NOT NULL, purpose TEXT NOT NULL DEFAULT 'reminder',
                    call_id TEXT, snapshot TEXT NOT NULL, due REAL NOT NULL,
                    state TEXT NOT NULL DEFAULT 'scheduled', suppressed INTEGER NOT NULL DEFAULT 0,
                    staff_cancelled INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, updated REAL NOT NULL,
                    template_snapshot TEXT NOT NULL DEFAULT '{}', config_fingerprint TEXT NOT NULL DEFAULT '',
                    provider_endpoint TEXT, integration_id TEXT, message_id TEXT, conversation_id TEXT, external_id TEXT,
                    delivery_status TEXT, error TEXT NOT NULL DEFAULT '', attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt REAL NOT NULL DEFAULT 0, next_check REAL, checks INTEGER NOT NULL DEFAULT 0,
                    tracking_error TEXT NOT NULL DEFAULT '', audit_note TEXT NOT NULL DEFAULT '',
                    UNIQUE(appointment_key,purpose));
                CREATE INDEX IF NOT EXISTS whatsapp_due ON whatsapp_reminders(state,due,next_attempt);
                CREATE INDEX IF NOT EXISTS whatsapp_call_lookup ON whatsapp_reminders(call_id,purpose);
                CREATE TABLE IF NOT EXISTS whatsapp_attempts (
                    id TEXT PRIMARY KEY, reminder_id TEXT NOT NULL, started REAL NOT NULL, ended REAL,
                    outcome TEXT NOT NULL, message_id TEXT, error TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS whatsapp_verifications (
                    fingerprint TEXT NOT NULL, message_id TEXT NOT NULL, verified_at REAL NOT NULL,
                    delivery_status TEXT NOT NULL, PRIMARY KEY(fingerprint,message_id));
            ''')
            columns = {row[1] for row in conn.execute('PRAGMA table_info(whatsapp_reminders)')}
            for name, definition in (('dispatch_mode', "TEXT NOT NULL DEFAULT 'scheduled'"),
                                     ('reviewed_fingerprint', "TEXT NOT NULL DEFAULT ''"),
                                     ('verification_fingerprint', "TEXT NOT NULL DEFAULT ''"),
                                     ('entry_source', "TEXT NOT NULL DEFAULT ''"),
                                     ('staff_confirmation', "TEXT NOT NULL DEFAULT '{}'")):
                if name not in columns:
                    conn.execute(f'ALTER TABLE whatsapp_reminders ADD COLUMN {name} {definition}')
            # Report sends have their own appointment identity within the outbox.
            # Preserve existing jobs/history while freeing the scheduled-reminder slot.
            conn.execute("UPDATE whatsapp_reminders SET purpose='confirmed' WHERE purpose='reminder' AND dispatch_mode='immediate'")
            conn.execute("UPDATE whatsapp_attempts SET outcome='uncertain',ended=?,error='App restarted during submission.' WHERE outcome='submitting'", (self.now(),))
            conn.execute("UPDATE whatsapp_reminders SET state='uncertain',error='App restarted during submission. Check Karzoun before retrying.',updated=? WHERE state='submitting'", (self.now(),))
            config = settings()
            if 'whatsapp_cutover' not in config:
                config['whatsapp_cutover'] = self.now()
                conn.execute('UPDATE settings SET value=? WHERE id=1', (encoded(config),))
            self.migrate_verifications(conn)
            for row in conn.execute("SELECT id FROM calls WHERE mode='appointment' AND result IN ('1','2','3') AND created>=?", (config['whatsapp_cutover'],)).fetchall():
                self.sync_confirmation(conn, row['id'])
            for row in conn.execute("SELECT call_id FROM whatsapp_reminders WHERE purpose='test' AND state='waiting_confirmation' AND call_id IS NOT NULL").fetchall():
                self.sync_confirmation(conn, row['call_id'])
            # Only unsent actionable jobs migrate. Submitted/ambiguous history is preserved.
            for row in conn.execute("SELECT * FROM whatsapp_reminders WHERE purpose='reminder' AND dispatch_mode='scheduled' AND state IN ('scheduled','blocked') AND message_id IS NULL").fetchall():
                details = json.loads(row['snapshot'])
                conn.execute('UPDATE whatsapp_reminders SET due=? WHERE id=?', (due_at(details['date']), row['id']))
                self.sync_confirmation(conn, row['call_id'])
        self.waiting_answer = WaitingAnswerWhatsApp(self)
        self.routes()

    def config(self):
        return self.settings().get('whatsapp', {'enabled': False, 'templates': {}})

    def client(self, config=None):
        selected = config or self.config()
        if not selected.get('endpoint') or not selected.get('integration_id'):
            raise ProviderError('Save your Karzoun account URL and sending integration first.')
        return Karzoun(selected, self.token, self.transport)

    def status(self, record):
        if not record:
            return None
        row = dict(record)
        row['appointment'] = json.loads(row.pop('snapshot'))
        row['template'] = json.loads(row.pop('template_snapshot'))
        row['staff_confirmation'] = json.loads(row['staff_confirmation'])
        # Internal routing is kept out of staff/history responses.
        row.pop('provider_endpoint', None)
        if self.app.config.get('WHATSAPP_TIME_EDITING'):
            row['can_edit_message_time'] = self.can_edit_message_time(row)
        if self.app.config.get('WHATSAPP_SEND_NOW'):
            row['can_send_now'] = self.can_send_now(row)
        return row

    def can_send_now(self, row):
        return bool(self.app.config.get('WHATSAPP_SEND_NOW')
                    and row['purpose'] == 'reminder' and row['dispatch_mode'] == 'scheduled'
                    and row['state'] == 'scheduled' and not row['message_id']
                    and not row['suppressed'] and not row['staff_cancelled']
                    and not self.dispatch_expired(row, self.now()))

    def can_edit_message_time(self, row):
        return bool(self.app.config.get('WHATSAPP_TIME_EDITING')
                    and row['purpose'] in ('reminder', 'saturday_reminder', 'waiting_answer', 'confirmed')
                    and row['state'] in ('scheduled', 'blocked')
                    and not row['message_id'] and not row['suppressed']
                    and not self.dispatch_expired(row, self.now()))

    def for_appointment(self, conn, reference, purpose='reminder'):
        return self.status(conn.execute("SELECT * FROM whatsapp_reminders WHERE appointment_key=? AND purpose=?", (reference, purpose)).fetchone()) if reference else None

    def call_test(self, conn, call_id):
        return self.status(conn.execute("SELECT * FROM whatsapp_reminders WHERE call_id=? AND purpose='test'", (call_id,)).fetchone())

    def prepare_call_test(self, details):
        if not self.token or not self.config().get('endpoint') or not self.config().get('integration_id'):
            raise ValueError('Complete Karzoun connection settings before the call and WhatsApp test.')
        self.preview(details)

    def register_call_test(self, conn, call_id, details):
        conn.execute("""INSERT INTO whatsapp_reminders(id,appointment_key,purpose,call_id,snapshot,due,state,created,updated)
            VALUES(?,?,'test',?,?,?,'waiting_confirmation',?,?)""",
            (str(uuid.uuid4()), 'call-test:' + call_id, call_id, encoded(details), self.now(), self.now(), self.now()))

    def sync_confirmation(self, conn, call_id):
        call = conn.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchone()
        test = conn.execute("SELECT * FROM whatsapp_reminders WHERE call_id=? AND purpose='test'", (call_id,)).fetchone()
        if test:
            if call and test['state'] == 'waiting_confirmation':
                if call['result'] == '1':
                    conn.execute("UPDATE whatsapp_reminders SET state='scheduled',due=?,updated=? WHERE id=?",
                                 (self.now(), self.now(), test['id']))
                elif call['result'] in ('2', '3') or call['status'] in ('terminated', 'rejected'):
                    conn.execute("UPDATE whatsapp_reminders SET state='cancelled',suppressed=1,error='Test ended without confirmation with key 1.',updated=? WHERE id=?",
                                 (self.now(), test['id']))
            return
        if not call or call['mode'] != 'appointment' or not call['appointment_ref'] or call['result'] not in ('1', '2', '3'):
            return
        key = call['appointment_ref']
        decisive = conn.execute('''SELECT c.rowid AS call_sequence,c.*,COALESCE(r.snapshot,m.snapshot) AS appointment_snapshot
            FROM calls c LEFT JOIN appointment_rows r ON r.call_id=c.id
            LEFT JOIN manual_appointments m ON m.call_id=c.id
            WHERE c.mode='appointment' AND c.appointment_ref=? AND c.result IN ('1','2','3')
            ORDER BY c.created DESC,c.rowid DESC LIMIT 1''', (key,)).fetchone()
        existing = conn.execute("SELECT * FROM whatsapp_reminders WHERE appointment_key=? AND purpose='reminder'", (key,)).fetchone()
        if not existing and decisive['appointment_snapshot']:
            canonical = appointment_details(json.loads(decisive['appointment_snapshot']), decisive['phone'])['appointment_id']
            existing = conn.execute("""SELECT * FROM whatsapp_reminders WHERE appointment_key=?
                AND purpose='reminder' AND entry_source='manual'""", (canonical,)).fetchone()
            if existing:
                # A later report may introduce a booking ID for a typed appointment.
                # Attach its existing scheduled message instead of creating another.
                conn.execute('UPDATE whatsapp_reminders SET appointment_key=? WHERE id=?', (key, existing['id']))
        if existing:
            staff = json.loads(existing['staff_confirmation'])
            if staff:
                # A late callback from an old attempt must not undo a later
                # confirmation recorded by reception. A new call still can.
                if decisive['call_sequence'] <= staff['last_call_sequence']:
                    return
                staff['superseded_by'] = decisive['id']
                conn.execute('UPDATE whatsapp_reminders SET staff_confirmation=? WHERE id=?',
                             (encoded(staff), existing['id']))
        if decisive['result'] != '1':
            if existing:
                conn.execute('''UPDATE whatsapp_reminders SET suppressed=1,call_id=?,updated=?,
                    state=CASE WHEN message_id IS NULL AND state NOT IN ('submitting','uncertain') THEN 'cancelled' ELSE state END,
                    error='Cancellation or rescheduling requested on a newer call.' WHERE id=?''',
                    (decisive['id'], self.now(), existing['id']))
            return
        if not decisive['appointment_snapshot']:
            return  # Legacy manual calls have no date; never infer tomorrow.
        snapshot = json.loads(decisive['appointment_snapshot'])
        details = appointment_details(snapshot, decisive['phone'])
        eligibility = conn.execute('SELECT reasons FROM appointment_rows WHERE call_id=?', (decisive['id'],)).fetchone()
        manually_added = existing and existing['entry_source'] == 'manual'
        if (not manually_added and not prior_day_confirmation(decisive, details['date'])) or (eligibility and json.loads(eligibility['reasons'])):
            if existing and not existing['message_id'] and existing['state'] not in ('submitting', 'uncertain'):
                conn.execute("UPDATE whatsapp_reminders SET state='cancelled',suppressed=1,error='Only eligible appointments confirmed before appointment day qualify.',updated=? WHERE id=?", (self.now(), existing['id']))
            return
        due = due_at(details['date'])
        if existing:
            if existing['call_id'] == decisive['id'] or existing['staff_cancelled'] or existing['message_id'] or existing['state'] in ('submitting', 'uncertain'):
                return
            saved_time = json.loads(existing['snapshot']).get('message_time')
            if self.app.config.get('WHATSAPP_TIME_EDITING') and saved_time:
                details['message_time'] = saved_time
            conn.execute("UPDATE whatsapp_reminders SET call_id=?,snapshot=?,due=?,suppressed=0,state='scheduled',error='',updated=? WHERE id=?",
                         (decisive['id'], encoded(details), due, self.now(), existing['id']))
        else:
            conn.execute('''INSERT INTO whatsapp_reminders(id,appointment_key,call_id,snapshot,due,created,updated)
                VALUES(?,?,?,?,?,?,?)''', (str(uuid.uuid4()), key, decisive['id'], encoded(details), due, self.now(), self.now()))

    def values(self, details, language=None):
        profile = self.settings().get('speech_profile', {})
        language = language or details.get('language', 'ar')
        appointment_day = date.fromisoformat(details['date'])
        day = appointment_day.strftime('%d/%m/%Y')
        weekdays = ('الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت', 'الأحد') if language == 'ar' else (
            'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
        message_time = (details.get('message_time') if self.app.config.get('WHATSAPP_TIME_EDITING') else '') or details['time']
        hour, minute = map(int, message_time.split(':'))
        clock = f'{hour % 12 or 12}:{minute:02d} ' + (('ص' if hour < 12 else 'م') if language == 'ar' else ('AM' if hour < 12 else 'PM'))
        weekday = weekdays[appointment_day.weekday()]
        weekday_time = weekday + (' الساعة ' if language == 'ar' else ' at ') + clock
        doctor = details['doctor']
        if language == 'en':
            doctor = profile.get('doctor_english', {}).get(doctor, doctor)
        return {**details, 'first_name': details['patient_name'].split()[0], 'date': day, 'time': clock,
                'doctor': doctor, 'weekday': weekday, 'weekday_time': weekday_time,
                'clinic': profile.get('clinic_' + language, '')}

    def template_for(self, details, config):
        if details.get('message_kind') == 'waiting_answer':
            return config.get('waiting_answer', {}).get('template')
        return config.get('templates', {}).get(details.get('language', 'ar'))

    def preview(self, details, config=None):
        config = config or self.config()
        template = self.template_for(details, config)
        if not template:
            raise ValueError('Select and map an approved template for this appointment language.')
        values = self.values(details, template.get('value_language'))
        params = template_params(template, template['recipe'], values)
        texts = []
        for component in template.get('components', []):
            text = component.get('text', '')
            for slot in parameter_slots(template)[0]:
                if slot['component'] != component.get('type', '').lower():
                    continue
                text = text.replace('{{' + slot['key'] + '}}', params[parameter_name(template, slot)])
            if text:
                texts.append(text)
        return {'template': template['name'], 'locale': template['language'], 'text': '\n'.join(texts), 'params': params,
                'buttons': [button.get('text', '') for component in template.get('components', [])
                            for button in component.get('buttons', [])]}

    def pilot_ready(self, conn, config, template):
        return bool(conn.execute('SELECT 1 FROM whatsapp_verifications WHERE fingerprint=? LIMIT 1',
            (verification_fingerprint(config, template, self.token),)).fetchone())

    def save_verification(self, conn, identifier):
        row = conn.execute("SELECT * FROM whatsapp_reminders WHERE id=? AND purpose='test'", (identifier,)).fetchone()
        if not row or not row['verification_fingerprint'] or not row['message_id']:
            return
        if row['state'] == 'accepted' and row['delivery_status'] in ('sent', 'delivered', 'seen'):
            conn.execute('''INSERT INTO whatsapp_verifications VALUES(?,?,?,?)
                ON CONFLICT(fingerprint,message_id) DO UPDATE SET
                verified_at=excluded.verified_at,delivery_status=excluded.delivery_status''',
                (row['verification_fingerprint'], row['message_id'], row['updated'], row['delivery_status']))
        elif row['delivery_status'] == 'failed':
            conn.execute('DELETE FROM whatsapp_verifications WHERE fingerprint=? AND message_id=?',
                         (row['verification_fingerprint'], row['message_id']))

    def migrate_verifications(self, conn):
        """Carry over proven legacy tests without assuming unknown credentials matched."""
        config = self.config()
        if self.token and config.get('endpoint') and config.get('integration_id'):
            for template in config.get('templates', {}).values():
                conn.execute('''UPDATE whatsapp_reminders SET verification_fingerprint=?
                    WHERE purpose='test' AND verification_fingerprint='' AND config_fingerprint=?
                    AND state='accepted' AND delivery_status IN ('sent','delivered','seen')''',
                    (verification_fingerprint(config, template, self.token), fingerprint(config, template, self.token)))
        for row in conn.execute("SELECT id FROM whatsapp_reminders WHERE purpose='test' AND verification_fingerprint!=''").fetchall():
            self.save_verification(conn, row['id'])

    def review_key(self, details, config=None):
        config = config or self.config()
        template = self.template_for(details, config)
        preview = self.preview(details, config)
        return hashlib.sha256(encoded({'configuration': verification_fingerprint(config, template, self.token),
                                      'preview': preview}).encode()).hexdigest()

    def dispatch_expired(self, row, now):
        details = row['appointment'] if 'appointment' in row.keys() else json.loads(row['snapshot'])
        day = details['date']
        if row['purpose'] == 'waiting_answer':
            call_day = details.get('call_date') or datetime.fromtimestamp(row['due'], RIYADH).date().isoformat()
            today = datetime.fromtimestamp(now, RIYADH).date().isoformat()
            return call_day < today or day <= today
        if row['dispatch_mode'] == 'immediate':
            return day < datetime.fromtimestamp(now, RIYADH).date().isoformat()
        if row['purpose'] == 'saturday_reminder':
            return now >= datetime.combine(date.fromisoformat(day), daytime(CUTOFF_HOUR), RIYADH).timestamp()
        return expired(day, now)

    def saturday_sources(self, conn, key):
        """Link call booking IDs and confirmed-report name IDs to one appointment."""
        anchor = conn.execute("""SELECT snapshot FROM whatsapp_reminders WHERE appointment_key=?
            AND purpose IN ('reminder','confirmed','saturday_reminder') ORDER BY created DESC LIMIT 1""", (key,)).fetchone()
        if not anchor:
            return []
        details = json.loads(anchor['snapshot'])
        canonical = appointment_details(details, details['phone'])['appointment_id']
        return conn.execute("""SELECT * FROM whatsapp_reminders WHERE purpose IN ('reminder','confirmed')
            AND (appointment_key=? OR appointment_key=? OR json_extract(snapshot,'$.appointment_id')=?)
            ORDER BY created DESC,rowid DESC""", (key, canonical, canonical)).fetchall()

    def saturday_call_confirmation(self, conn, source, day):
        """Validate the existing automatic reminder's call or staff confirmation."""
        key = source['appointment_key']
        latest = conn.execute('''SELECT c.rowid AS call_sequence,c.*,
            COALESCE(r.snapshot,m.snapshot) AS appointment_snapshot,r.reasons
            FROM calls c LEFT JOIN appointment_rows r ON r.call_id=c.id
            LEFT JOIN manual_appointments m ON m.call_id=c.id
            WHERE c.mode='appointment' AND c.appointment_ref=? AND c.result IN ('1','2','3')
            ORDER BY c.created DESC,c.rowid DESC LIMIT 1''', (key,)).fetchone()
        self.sync_confirmation(conn, latest['id'] if latest else source['call_id'])
        source = conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (source['id'],)).fetchone()
        if source['suppressed'] or source['staff_cancelled']:
            return None
        receipt = json.loads(source['staff_confirmation'])
        saved = json.loads(source['snapshot'])
        if receipt and not receipt.get('superseded_by'):
            confirmed_at, details, call_id = receipt['at'], saved, source['call_id']
        else:
            if (not latest or latest['result'] != '1' or not latest['appointment_snapshot']
                    or (latest['reasons'] and json.loads(latest['reasons']))):
                return None
            confirmed_at = latest['decision_at'] or latest['created']
            details = appointment_details(json.loads(latest['appointment_snapshot']), latest['phone'])
            call_id = latest['id']
            if self.app.config.get('WHATSAPP_TIME_EDITING') and saved.get('message_time'):
                details['message_time'] = saved['message_time']
        confirmed_day = datetime.fromtimestamp(confirmed_at, RIYADH).date()
        if details['date'] != day.isoformat() or confirmed_day >= day:
            return None
        return confirmed_at, details, call_id

    def saturday_confirmation(self, conn, key, day):
        """Use prior-day confirmations from calls, staff or explicitly approved reports."""
        sources = self.saturday_sources(conn, key)
        # A cancelled source must not return through the other workflow.
        if not sources or any(source['staff_cancelled'] for source in sources):
            return None
        candidates, aliases = [], {source['appointment_key'] for source in sources}
        for source in sources:
            if source['purpose'] == 'reminder':
                candidate = self.saturday_call_confirmation(conn, source, day)
                if candidate:
                    candidates.append(candidate)
                continue
            details = json.loads(source['snapshot'])
            # Upload alone never creates this outbox record: Send selected now does.
            if (source['suppressed'] or details['date'] != day.isoformat()
                    or datetime.fromtimestamp(source['created'], RIYADH).date() >= day):
                continue
            candidates.append((source['created'], details, None))
            # The report keeps the booking ID even though its outbox uses a name ID.
            for row in conn.execute('SELECT snapshot FROM confirmed_whatsapp_rows WHERE appointment_key=?',
                                    (source['appointment_key'],)):
                booking = json.loads(row['snapshot']).get('appointment_id')
                if booking:
                    aliases.add(booking)
        if not candidates:
            return None
        latest = conn.execute(f"""SELECT c.*,COALESCE(r.snapshot,m.snapshot) AS appointment_snapshot
            FROM calls c LEFT JOIN appointment_rows r ON r.call_id=c.id
            LEFT JOIN manual_appointments m ON m.call_id=c.id
            WHERE c.mode='appointment' AND c.appointment_ref IN ({','.join('?' for _ in aliases)})
            AND c.result IN ('1','2','3') ORDER BY c.created DESC,c.rowid DESC LIMIT 1""", tuple(aliases)).fetchone()
        for confirmed_at, details, call_id in sorted(candidates, key=lambda candidate: candidate[0], reverse=True):
            if latest and latest['created'] >= confirmed_at and latest['id'] != call_id:
                if latest['result'] != '1' or not latest['appointment_snapshot']:
                    continue
                current = appointment_details(json.loads(latest['appointment_snapshot']), latest['phone'])
                if any(current.get(field) != details.get(field) for field in ('patient_name', 'phone', 'doctor', 'date', 'time')):
                    continue
            return details, call_id
        return None

    def suppress_saturday_reminder(self, conn, identifier):
        conn.execute('''UPDATE whatsapp_reminders SET suppressed=1,updated=?,
            state=CASE WHEN state IN ('submitting','uncertain') THEN state ELSE 'cancelled' END,
            error='The appointment is no longer eligible for the Saturday reminder.'
            WHERE id=? AND message_id IS NULL AND suppressed=0''', (self.now(), identifier))

    def sync_saturday_reminders(self, conn, now):
        """Collect both approved workflows after Friday's 5 PM call cutoff."""
        local = datetime.fromtimestamp(now, RIYADH)
        if local.weekday() == 4 and local.hour >= CUTOFF_HOUR:
            day = local.date() + timedelta(days=1)
        elif local.weekday() == 5 and local.hour < CUTOFF_HOUR:
            day = local.date()
        else:
            return
        sources = conn.execute("""SELECT appointment_key,snapshot FROM whatsapp_reminders
            WHERE purpose IN ('reminder','confirmed') AND json_extract(snapshot,'$.date')=?
            ORDER BY CASE purpose WHEN 'reminder' THEN 0 ELSE 1 END,created DESC""", (day.isoformat(),)).fetchall()
        seen = set()
        for source in sources:
            key = source['appointment_key']
            saved_source = json.loads(source['snapshot'])
            canonical = appointment_details(saved_source, saved_source['phone'])['appointment_id']
            if canonical in seen:
                continue
            seen.add(canonical)
            existing = conn.execute("""SELECT * FROM whatsapp_reminders WHERE purpose='saturday_reminder'
                AND (appointment_key=? OR appointment_key=? OR json_extract(snapshot,'$.appointment_id')=?)
                ORDER BY created LIMIT 1""", (key, canonical, canonical)).fetchone()
            if existing and (existing['message_id'] or existing['staff_cancelled']):
                continue
            confirmation = self.saturday_confirmation(conn, key, day)
            if not confirmation:
                if existing:
                    self.suppress_saturday_reminder(conn, existing['id'])
                continue
            details, call_id = confirmation
            if existing:
                if existing['state'] in ('submitting', 'uncertain'):
                    continue
                saved = json.loads(existing['snapshot'])
                if self.app.config.get('WHATSAPP_TIME_EDITING'):
                    details.pop('message_time', None)
                    if saved.get('message_time'):
                        details['message_time'] = saved['message_time']
                if existing['call_id'] == call_id and saved == details and not existing['suppressed']:
                    continue
                conn.execute("""UPDATE whatsapp_reminders SET snapshot=?,call_id=?,state='scheduled',
                    suppressed=0,error='',next_attempt=0,updated=? WHERE id=?""",
                    (encoded(details), call_id, now, existing['id']))
            else:
                conn.execute('''INSERT INTO whatsapp_reminders
                    (id,appointment_key,purpose,call_id,snapshot,due,created,updated)
                    VALUES(?,?,'saturday_reminder',?,?,?,?,?)''',
                    (str(uuid.uuid4()), key, call_id, encoded(details),
                     datetime.combine(day, daytime(SEND_HOUR), RIYADH).timestamp(), now, now))

    def recheck_saturday_reminder(self, conn, row):
        details = json.loads(row['snapshot'])
        confirmation = self.saturday_confirmation(conn, row['appointment_key'], date.fromisoformat(details['date']))
        # A changed appointment needs a fresh queue snapshot before any submission.
        if not confirmation or any(details.get(k) != confirmation[0].get(k)
                                   for k in ('patient_name', 'phone', 'doctor', 'date', 'time', 'language')):
            self.suppress_saturday_reminder(conn, row['id'])

    def public_config(self):
        config = self.config()
        with self.db() as conn:
            pilots = {lang: self.pilot_ready(conn, config, item) for lang, item in config.get('templates', {}).items()}
            waiting = config.get('waiting_answer', {})
            waiting_ready = bool(waiting.get('template') and self.pilot_ready(conn, config, waiting['template']))
        return {**config, 'token_ready': bool(self.token), 'pilot_ready': pilots,
                'waiting_answer': {**waiting, 'pilot_ready': waiting_ready}}

    def enrollment_candidates(self, conn):
        rows = conn.execute('''SELECT c.*,COALESCE(r.snapshot,m.snapshot) AS appointment_snapshot
            FROM calls c LEFT JOIN appointment_rows r ON r.call_id=c.id
            LEFT JOIN manual_appointments m ON m.call_id=c.id
            WHERE c.mode='appointment' AND c.appointment_ref!='' AND c.result IN ('1','2','3')
            AND NOT EXISTS(SELECT 1 FROM whatsapp_reminders w WHERE w.call_id=c.id AND w.purpose='test')
            ORDER BY c.created DESC,c.rowid DESC''').fetchall()
        seen, candidates = set(), []
        today = datetime.fromtimestamp(self.now(), RIYADH).date().isoformat()
        for row in rows:
            key = row['appointment_ref']
            if key in seen:
                continue
            seen.add(key)
            if row['result'] != '1' or not row['appointment_snapshot'] or conn.execute(
                    "SELECT 1 FROM whatsapp_reminders WHERE appointment_key=? AND purpose='reminder'", (key,)).fetchone():
                continue
            try:
                details = appointment_details(json.loads(row['appointment_snapshot']), row['phone'])
            except (ValueError, TypeError):
                continue
            eligibility = conn.execute('SELECT reasons FROM appointment_rows WHERE call_id=?', (row['id'],)).fetchone()
            if details['date'] >= today and prior_day_confirmation(row, details['date']) and not expired(details['date'], self.now()) and not (eligibility and json.loads(eligibility['reasons'])):
                candidates.append({'call_id': row['id'], 'appointment': details})
            if len(candidates) >= 500:
                break
        return candidates

    def _dispatch(self, identifier, testing=False):
        attempt_id, now = str(uuid.uuid4()), self.now()
        with self.lock, self.db() as conn:
            row = conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone()
            if not row or row['state'] != 'scheduled' or row['suppressed'] or row['message_id']:
                return
            if not testing:
                if row['purpose'] == 'reminder':
                    self.sync_confirmation(conn, row['call_id'])
                elif row['purpose'] == 'saturday_reminder':
                    self.recheck_saturday_reminder(conn, row)
                elif row['purpose'] == 'waiting_answer' and not self.dispatch_expired(row, now):
                    self.waiting_answer.recheck(conn, row)
                row = conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone()
                if row['state'] != 'scheduled' or row['suppressed']:
                    return
                if row['due'] > now or row['next_attempt'] > now:
                    return
            config, details = self.config(), json.loads(row['snapshot'])
            immediate = row['dispatch_mode'] == 'immediate'
            if not testing and not immediate and not config.get('enabled'):
                return
            if not testing and row['purpose'] == 'waiting_answer' and not config.get('waiting_answer', {}).get('enabled'):
                return
            if not testing and self.dispatch_expired(row, now):
                conn.execute("UPDATE whatsapp_reminders SET state='expired',updated=? WHERE id=?", (now, identifier))
                return
            template = self.template_for(details, config)
            try:
                self.app.extensions['operators'].check_destination(details['phone'])
                if not self.token or not config.get('endpoint') or not config.get('integration_id'):
                    raise ValueError('Complete Karzoun connection settings.')
                if not template:
                    raise ValueError('Select a template for this appointment language.')
                if not testing and not self.pilot_ready(conn, config, template):
                    raise ValueError('Send and verify a staff-number test for this template first.')
                params = self.preview(details, config)['params']
                if immediate and row['reviewed_fingerprint'] != self.review_key(details, config):
                    raise ValueError('The reviewed message changed. Preview and review the message again before sending.')
            except ValueError as exc:
                conn.execute("UPDATE whatsapp_reminders SET state='blocked',error=?,updated=? WHERE id=?", (str(exc), now, identifier))
                return
            claimed = conn.execute('''UPDATE whatsapp_reminders SET state='submitting',attempts=attempts+1,
                template_snapshot=?,config_fingerprint=?,verification_fingerprint=?,provider_endpoint=?,integration_id=?,updated=?,error=''
                WHERE id=? AND state='scheduled' ''', (encoded(template), fingerprint(config, template, self.token),
                verification_fingerprint(config, template, self.token),
                config['endpoint'], config['integration_id'], now, identifier)).rowcount
            if not claimed:
                return
            conn.execute("INSERT INTO whatsapp_attempts(id,reminder_id,started,outcome) VALUES(?,?,?,'submitting')", (attempt_id, identifier, now))
            # Freeze credential/config for this attempt. Never hold SQLite/application locks across HTTP.
            provider = self.client(config)
        message, state, error = None, 'accepted', ''
        preflight = True
        deferred_read = False
        try:
            actual = provider.detail(template['template_id'])
            for field in ('name', 'language', 'components', 'parameter_format'):
                if actual.get(field) != template.get(field):
                    raise ProviderError('Template changed. Reload it, map its variables and repeat the staff test.')
            try:
                template_params(actual, params)
            except ValueError as exc:
                raise ProviderError(str(exc))
            # Recheck cancellations received while template preflight was running.
            with self.lock, self.db() as conn:
                if row['purpose'] == 'saturday_reminder':
                    self.recheck_saturday_reminder(conn, row)
                elif row['purpose'] == 'waiting_answer' and not self.dispatch_expired(row, self.now()):
                    self.waiting_answer.recheck(conn, row)
                current = conn.execute('SELECT suppressed FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone()
                current_config = self.config()
                reason, stop_state = '', None
                if current['suppressed']:
                    stop_state = 'cancelled'
                elif not testing and self.dispatch_expired(row, self.now()):
                    stop_state = 'expired'
                elif not testing and not immediate and not current_config.get('enabled'):
                    stop_state = 'scheduled'
                elif not testing and row['purpose'] == 'waiting_answer' and not current_config.get('waiting_answer', {}).get('enabled'):
                    stop_state = 'scheduled'
                elif config != current_config or self.token != provider.token:
                    stop_state, reason = 'blocked', 'Settings changed during the template check. Repeat the staff test.'
                elif immediate and row['reviewed_fingerprint'] != self.review_key(details, current_config):
                    stop_state, reason = 'blocked', 'The reviewed message changed. Preview and review the message again before sending.'
                else:
                    try:
                        self.app.extensions['operators'].check_destination(details['phone'])
                    except ValueError:
                        stop_state, reason = 'blocked', 'pilot_number_required'
                if stop_state:
                    conn.execute("UPDATE whatsapp_reminders SET state=?,error=?,updated=? WHERE id=?", (stop_state, reason, self.now(), identifier))
                    conn.execute("UPDATE whatsapp_attempts SET outcome=?,ended=?,error=? WHERE id=?", (stop_state, self.now(), reason, attempt_id))
                    return
            preflight = False
            message = provider.send(details['phone'], details['patient_name'], template, params)
        except ProviderError as exc:
            state, error = ('uncertain' if exc.uncertain and not preflight else 'blocked'), exc.code
            deferred_read = preflight and exc.retryable_read and not testing
        except Exception:
            state, error = ('blocked' if preflight else 'uncertain'), 'Unexpected provider failure. Check Karzoun before retrying.'
        with self.lock, self.db() as conn:
            current = conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone()
            if not current:
                return
            delivery = message.get('delivery', {}) if message else {}
            delivery = delivery if isinstance(delivery, dict) else {}
            if delivery.get('status') == 'failed':
                state, error = 'failed', 'Karzoun reports message delivery failed. Review it in Karzoun.'
            if deferred_read and not current['suppressed']:
                state = 'expired' if self.dispatch_expired(current, self.now()) else 'scheduled'
                # A read-only connectivity check made no outbound submission.
                conn.execute('UPDATE whatsapp_reminders SET attempts=max(0,attempts-1) WHERE id=?', (identifier,))
            if not testing and state == 'blocked' and error == 'Karzoun rate limit reached.' and current['attempts'] < 3 and not current['suppressed']:
                state = 'scheduled'
            message_id = message['_id'] if message else None
            conn.execute('''UPDATE whatsapp_reminders SET state=?,error=?,message_id=?,conversation_id=?,external_id=?,
                delivery_status=?,updated=?,next_attempt=?,next_check=? WHERE id=?''',
                (state, error, message_id, message.get('conversationId') if message else None,
                 (message.get('origin') if isinstance(message.get('origin'), dict) else {}).get('externalId') if message else None,
                 delivery.get('status'), self.now(), self.now() + (60 if deferred_read else 60 * 2 ** min(current['attempts'] - 1, 5)),
                 self.now() + 10 if message_id and delivery.get('status') not in ('failed', 'delivered', 'seen') else None, identifier))
            conn.execute("UPDATE whatsapp_attempts SET ended=?,outcome=?,message_id=?,error=? WHERE id=?",
                         (self.now(), 'deferred' if deferred_read else 'rejected' if state in ('blocked', 'scheduled') else state, message_id, error, attempt_id))
            self.save_verification(conn, identifier)

    def check_delivery(self, identifier, force=False):
        with self.lock, self.db() as conn:
            row = conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone()
            if not row or not row['message_id']:
                raise ValueError('This reminder has no provider message ID.')
            if not force and (row['next_check'] is None or row['next_check'] > self.now()):
                return
            provider = self.client({'endpoint': row['provider_endpoint'], 'integration_id': row['integration_id']})
        try:
            result = provider.delivery(row['message_id'])
            delivery = result.get('delivery')
            if not isinstance(delivery, dict):
                raise ProviderError('Karzoun delivery status is unavailable.')
            status = delivery.get('status')
            if status not in ('sending', 'sent', 'delivered', 'seen', 'failed'):
                raise ProviderError('Karzoun delivery status is not recognized.')
            error = 'Karzoun reports message delivery failed. Review it in Karzoun.' if status == 'failed' else ''
        except ProviderError as exc:
            with self.lock, self.db() as conn:
                conn.execute("UPDATE whatsapp_reminders SET tracking_error=?,checks=checks+1,next_check=? WHERE id=?",
                    (exc.code, self.now() + 300 if row['checks'] < 11 else None, identifier))
            return
        with self.lock, self.db() as conn:
            current = conn.execute('SELECT delivery_status FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone()
            rank = {'sending': 0, 'sent': 1, 'delivered': 2, 'seen': 3}
            if current['delivery_status'] in rank and status in rank and rank[status] < rank[current['delivery_status']]:
                status = current['delivery_status']
            terminal = status in ('failed', 'delivered', 'seen') or row['checks'] >= 11
            conn.execute('''UPDATE whatsapp_reminders SET delivery_status=?,state=?,error=?,tracking_error='',
                checks=checks+1,next_check=?,updated=? WHERE id=?''', (status, 'failed' if status == 'failed' else 'accepted', error,
                None if terminal else self.now() + min(300, 15 * 2 ** min(row['checks'], 5)), self.now(), identifier))
            self.save_verification(conn, identifier)

    def tick(self):
        if not self.tick_lock.acquire(False):
            return
        try:
            now = self.now()
            with self.lock, self.db() as conn:
                self.sync_saturday_reminders(conn, now)
                self.waiting_answer.sync(conn, now)
                for pending in conn.execute("SELECT * FROM whatsapp_reminders WHERE purpose IN ('reminder','saturday_reminder','waiting_answer','confirmed','manual') AND state IN ('scheduled','blocked') AND message_id IS NULL").fetchall():
                    if self.dispatch_expired(pending, now):
                        reason = ('The unanswered call day ended.' if pending['purpose'] == 'waiting_answer' else
                                  'The appointment date has passed.' if pending['dispatch_mode'] == 'immediate' else 'The 5 PM Riyadh sending cutoff passed.')
                        conn.execute("UPDATE whatsapp_reminders SET state='expired',error=?,updated=? WHERE id=?", (reason, now, pending['id']))
                waiting_enabled = bool(self.config().get('waiting_answer', {}).get('enabled'))
                jobs = [(r['id'], r['purpose'] == 'test') for r in conn.execute("SELECT id,purpose FROM whatsapp_reminders WHERE state='scheduled' AND due<=? AND next_attempt<=? AND suppressed=0 AND (purpose!='waiting_answer' OR ?) ORDER BY CASE WHEN purpose='test' THEN 0 ELSE 1 END,due,created LIMIT 20", (now, now, waiting_enabled))]
                checks = [r[0] for r in conn.execute("SELECT id FROM whatsapp_reminders WHERE message_id IS NOT NULL AND next_check<=? LIMIT 20", (now,))]
            for identifier, testing in jobs:
                if self.stop_event.is_set():
                    break
                self._dispatch(identifier, testing=testing)
            for identifier in checks:
                if self.stop_event.is_set():
                    break
                self.check_delivery(identifier)
        finally:
            self.tick_lock.release()

    def start_worker(self):
        def run():
            while not self.stop_event.is_set():
                try:
                    self.tick()
                except Exception as exc:
                    self.app.logger.warning('WhatsApp worker failed (%s)', type(exc).__name__)
                self.stop_event.wait(1)
        self.thread = threading.Thread(target=run, name='whatsapp-reminder-worker', daemon=True)
        self.thread.start()

    def routes(self):
        app = Blueprint('whatsapp', __name__)

        @app.before_request
        def validate_request():
            request.max_content_length = 64 * 1024
            if request.method == 'POST':
                if not request.is_json:
                    abort(415)
                if not isinstance(request.get_json(), dict):
                    raise ValueError('Use a JSON object for WhatsApp actions.')

        @app.errorhandler(ProviderError)
        def provider_error(exc):
            return jsonify(error=exc.code), 502

        @app.get('/api/whatsapp')
        def overview():
            try:
                offset = max(0, int(request.args.get('offset', 0)))
                limit = max(1, min(50, int(request.args.get('limit', 50))))
                friday_offset = max(0, int(request.args.get('friday_offset', 0)))
                friday_limit = max(1, min(100, int(request.args.get('friday_limit', 100))))
            except ValueError:
                abort(400)
            where = "purpose IN ('reminder','saturday_reminder','waiting_answer','test')"
            params = []
            search = request.args.get('search', '').strip()
            if search:
                where += " AND instr(lower(COALESCE(json_extract(snapshot,'$.patient_name'),'') || ' ' || COALESCE(json_extract(snapshot,'$.phone'),'') || ' ' || COALESCE(json_extract(snapshot,'$.doctor'),'') || ' ' || COALESCE(json_extract(snapshot,'$.date'),'')), lower(?)) > 0"
                params.append(search)
            with self.db() as conn:
                catalog = self.app.extensions['workflow'].activity.catalog(conn, reports_only=True)
                counts = {row['batch_id']: row['n'] for row in conn.execute('''
                    SELECT r.batch_id,count(DISTINCT w.id) AS n FROM appointment_rows r
                    JOIN whatsapp_reminders w ON w.appointment_key=r.appointment_id
                    WHERE r.retry_kind IS NULL AND w.purpose IN ('reminder','saturday_reminder','waiting_answer') GROUP BY r.batch_id''')}
                reports = [{**{key: item[key] for key in ('id','filename','target','created')},
                            'message_count': counts.get(item['id'], 0)} for item in catalog if item['kind']=='report']
                report_ids = {item['id'] for item in reports}
                # Older API clients can still request the unscoped overview. The UI
                # explicitly requests "latest" on entry and "all" only by choice.
                selected_report = request.args.get('report', 'all')
                report_for = request.args.get('report_for', '')
                if report_for:
                    matches = {row['batch_id'] for row in conn.execute(
                        'SELECT batch_id FROM appointment_rows WHERE appointment_id=? AND retry_kind IS NULL', (report_for,))}
                    selected_report = next((item['id'] for item in reports if item['id'] in matches), 'unassigned')
                    offset = 0
                elif selected_report not in report_ids | {'all', 'unassigned'}:
                    selected_report = reports[0]['id'] if reports else 'unassigned'
                    offset = 0
                if selected_report == 'unassigned':
                    where += " AND NOT EXISTS (SELECT 1 FROM appointment_rows r WHERE r.appointment_id=whatsapp_reminders.appointment_key AND r.retry_kind IS NULL)"
                elif selected_report != 'all':
                    where += " AND purpose IN ('reminder','saturday_reminder','waiting_answer') AND EXISTS (SELECT 1 FROM appointment_rows r WHERE r.appointment_id=whatsapp_reminders.appointment_key AND r.batch_id=? AND r.retry_kind IS NULL)"
                    params.append(selected_report)
                total = conn.execute(f'SELECT count(*) FROM whatsapp_reminders WHERE {where}', params).fetchone()[0]
                offset = min(offset, max(0, ((total - 1) // limit) * limit))
                rows = [self.status(r) for r in conn.execute(f'SELECT * FROM whatsapp_reminders WHERE {where} ORDER BY created DESC,id DESC LIMIT ? OFFSET ?', (*params, limit, offset))]
            saturday = self.app.extensions.get('saturday_calls')
            return jsonify(settings=self.public_config(), reminders=rows, total=total, offset=offset, limit=limit,
                           reports=reports, selected_report=selected_report,
                           saturday_calls=saturday.public_config(friday_offset, friday_limit,
                               request.args.get('friday_search', ''), request.args.get('friday_group', 'all'),
                               request.args.get('friday_date_from', ''), request.args.get('friday_date_to', ''))
                               if saturday else {'enabled': False, 'plans': []})

        @app.post('/api/whatsapp/settings')
        def save_connection():
            payload = request.get_json()
            target = endpoint(payload.get('endpoint', ''))
            integration = payload.get('integration_id', '')
            token = payload.get('token', '')
            if not isinstance(integration, str) or not integration.strip() or len(integration) > 200:
                raise ValueError('Enter the sending WhatsApp integration ID.')
            if not isinstance(token, str) or len(token) > 12000:
                raise ValueError('Enter a valid Karzoun app token.')
            with self.lock:
                config = self.config()
                next_token = (os.environ.get('KARZOUN_APP_TOKEN') or token.strip()) if token.strip() else self.token
                changed = target != config.get('endpoint') or integration.strip() != config.get('integration_id') or next_token != self.token
                if token.strip():
                    if os.name == 'nt':
                        temp = self.folder / 'karzoun_credentials.tmp'
                        temp.write_bytes(crypt(encoded({'token': token.strip()}).encode()))
                        temp.replace(self.secret_file)
                    self.token = os.environ.get('KARZOUN_APP_TOKEN') or token.strip()
                config.update(endpoint=target, integration_id=integration.strip())
                if changed:
                    config.update(enabled=False, token_revision=str(uuid.uuid4()))
                    config['templates'] = {}
                    config.pop('waiting_answer', None)
                all_settings = self.settings()
                all_settings['whatsapp'] = config
                self.save_settings(all_settings)
            return jsonify(settings=self.public_config())

        @app.post('/api/whatsapp/connection-test')
        def connection_test():
            self.client().check()
            return jsonify(ok=True)

        @app.get('/api/whatsapp/templates')
        def templates():
            result = self.client().templates(request.args.get('name', ''))
            return jsonify(templates=[{**t, 'slots': parameter_slots(t)[0], 'advanced_required': parameter_slots(t)[1]} for t in result])

        @app.post('/api/whatsapp/template')
        def select_template():
            payload = request.get_json()
            lang = payload.get('language', 'ar')
            if lang not in ('ar', 'en'):
                raise ValueError('Choose Arabic or English.')
            config = self.config()
            item = self.client(config).detail(str(payload.get('template_id', '')))
            previous = config.get('templates', {}).get(lang)
            # Existing assignments may use Arabic text registered under an English
            # provider locale. Let staff refresh that exact saved assignment.
            existing_assignment = previous and all(previous.get(key) == item.get(key)
                for key in ('template_id', 'language'))
            if item.get('language', '').split('_')[0].split('-')[0] != lang and not existing_assignment:
                raise ValueError('The selected template locale does not match the appointment language.')
            mappings = payload.get('mappings', {})
            if not isinstance(mappings, dict):
                raise ValueError('Choose a field for each template variable.')
            recipe = payload.get('recipe') if payload.get('custom_recipe') is True else text_recipe(item, mappings)
            if len(encoded(recipe)) > 20000:
                raise ValueError('Template parameter recipe is too large.')
            template_params(item, recipe, {field: 'Preview' for field in FIELDS})
            # Preserve explicit custom bindings, but store the provider's keyed format.
            recipe = template_params(item, recipe, {field: '{{' + field + '}}' for field in FIELDS})
            value_language = payload.get('value_language', 'ar' if any(
                re.search(r'[\u0600-\u06ff]', component.get('text', '')) for component in item.get('components', [])) else lang)
            if value_language not in ('ar', 'en'):
                raise ValueError('Choose Arabic or English for the appointment values.')
            item.update(recipe=recipe, mappings=mappings, custom_recipe=payload.get('custom_recipe') is True,
                        value_language=value_language)
            with self.lock:
                if config != self.config():
                    raise ValueError('Connection settings changed. Load the template again.')
                previous = config.get('templates', {}).get(lang)
                changed = not previous or verification_fingerprint(config, previous, self.token) != verification_fingerprint(config, item, self.token)
                selected = config.setdefault('templates', {})
                # Provider content belongs to the template, not the appointment
                # language. Refresh every saved copy, retaining its own bindings.
                provider_fields = ('template_id', 'name', 'language', 'status', 'parameter_format', 'components', 'mapping')
                for other_lang, saved in list(selected.items()):
                    if other_lang == lang or any(saved.get(key) != item.get(key) for key in ('template_id', 'language')):
                        continue
                    refreshed = {key: value for key, value in saved.items() if key not in provider_fields}
                    refreshed.update({key: item[key] for key in provider_fields if key in item})
                    changed |= verification_fingerprint(config, saved, self.token) != verification_fingerprint(config, refreshed, self.token)
                    selected[other_lang] = refreshed
                selected[lang] = item
                if changed:
                    config['enabled'] = False
                all_settings = self.settings()
                all_settings['whatsapp'] = config
                self.save_settings(all_settings)
            return jsonify(settings=self.public_config())

        @app.post('/api/whatsapp/preview')
        def preview():
            payload = request.get_json()
            details = appointment_details(payload.get('appointment'), '+966500000100')
            if payload.get('message_kind') == 'waiting_answer':
                details['message_kind'] = 'waiting_answer'
            return jsonify(self.preview(details))

        @app.post('/api/whatsapp/test')
        def test_message():
            payload = request.get_json()
            number = payload.get('phone', '')
            if not isinstance(number, str) or not re.fullmatch(r'\+[1-9][0-9]{7,14}', number):
                raise ValueError('Enter the staff test number with its country code.')
            request_id = payload.get('request_id', '')
            if not isinstance(request_id, str) or not re.fullmatch(r'[a-f0-9-]{36}', request_id):
                raise ValueError('Refresh the page before testing.')
            details = appointment_details(payload.get('appointment'), number)
            if payload.get('message_kind') == 'waiting_answer':
                details['message_kind'] = 'waiting_answer'
            self.preview(details)
            with self.lock, self.db() as conn:
                old = conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (request_id,)).fetchone()
                if old:
                    if old['purpose'] != 'test' or old['snapshot'] != encoded(details):
                        raise ValueError('This test request was already used with different details.')
                    return jsonify(reminder=self.status(old))
                conn.execute("INSERT INTO whatsapp_reminders(id,appointment_key,purpose,snapshot,due,created,updated) VALUES(?,?,'test',?,?,?,?)",
                    (request_id, request_id, encoded(details), self.now(), self.now(), self.now()))
            self._dispatch(request_id, testing=True)
            with self.db() as conn:
                return jsonify(reminder=self.status(conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (request_id,)).fetchone())), 202

        @app.post('/api/whatsapp/enabled')
        def enable():
            payload = request.get_json()
            if type(payload.get('enabled')) is not bool:
                raise ValueError('Choose whether automatic reminders are enabled.')
            with self.lock, self.db() as conn:
                config = self.config()
                if payload['enabled']:
                    if not self.token or not config.get('templates') or not all(self.pilot_ready(conn, config, t) for t in config['templates'].values()):
                        raise ValueError('Complete a sent staff-number test for each selected template first.')
                    conn.execute("UPDATE whatsapp_reminders SET state='scheduled',error='' WHERE state='blocked' AND purpose IN ('reminder','saturday_reminder','waiting_answer') AND dispatch_mode='scheduled' AND suppressed=0 AND message_id IS NULL")
                config['enabled'] = payload['enabled']
                all_settings = self.settings()
                all_settings['whatsapp'] = config
                conn.execute('UPDATE settings SET value=? WHERE id=1', (encoded(all_settings),))
            return jsonify(settings=self.public_config())

        @app.post('/api/whatsapp/waiting-answer/template')
        def waiting_answer_template():
            config = self.config()
            item = mapped_template(self.client(config).detail(TEMPLATE_ID))
            with self.lock, self.db() as conn:
                if config != self.config():
                    raise ValueError('Connection settings changed. Load the template again.')
                waiting = config.setdefault('waiting_answer', {})
                previous = waiting.get('template')
                if not previous or verification_fingerprint(config, previous, self.token) != verification_fingerprint(config, item, self.token):
                    waiting['enabled'] = False
                waiting.update(template=item)
                waiting.setdefault('start_date', datetime.fromtimestamp(self.now(), RIYADH).date().isoformat())
                settings = self.settings()
                settings['whatsapp'] = config
                conn.execute('UPDATE settings SET value=? WHERE id=1', (encoded(settings),))
            return jsonify(settings=self.public_config())

        @app.post('/api/whatsapp/waiting-answer/enabled')
        def waiting_answer_enabled():
            enabled = request.get_json().get('enabled')
            if type(enabled) is not bool:
                raise ValueError('Choose whether awaiting-response messages are enabled.')
            with self.lock, self.db() as conn:
                config = self.config()
                waiting = config.setdefault('waiting_answer', {})
                if enabled:
                    if not waiting.get('template') or not self.pilot_ready(conn, config, waiting['template']):
                        raise ValueError('Send and verify a staff-number test for the awaiting-response template first.')
                    waiting.setdefault('start_date', datetime.fromtimestamp(self.now(), RIYADH).date().isoformat())
                    conn.execute("UPDATE whatsapp_reminders SET state='scheduled',error='' WHERE purpose='waiting_answer' AND state='blocked' AND suppressed=0 AND message_id IS NULL")
                waiting['enabled'] = enabled
                settings = self.settings()
                settings['whatsapp'] = config
                conn.execute('UPDATE settings SET value=? WHERE id=1', (encoded(settings),))
            return jsonify(settings=self.public_config())

        @app.get('/api/whatsapp/enrollment')
        def enrollment_preview():
            with self.db() as conn:
                return jsonify(appointments=self.enrollment_candidates(conn))

        @app.post('/api/whatsapp/enrollment')
        def enroll_existing():
            identifiers = request.get_json().get('call_ids')
            if (not isinstance(identifiers, list) or not identifiers or len(identifiers) > 500
                    or any(not isinstance(item, str) for item in identifiers)):
                raise ValueError('Select confirmed appointments to schedule.')
            with self.lock, self.db() as conn:
                allowed = {r['call_id'] for r in self.enrollment_candidates(conn)}
                if not set(identifiers).issubset(allowed):
                    raise ValueError('The confirmed appointments changed. Refresh the list before scheduling.')
                for identifier in set(identifiers):
                    self.sync_confirmation(conn, identifier)
            return jsonify(ok=True)

        @app.post('/api/whatsapp/<identifier>/check')
        def check(identifier):
            self.check_delivery(identifier, force=True)
            with self.db() as conn:
                return jsonify(reminder=self.status(conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone()))

        if self.app.config.get('WHATSAPP_SEND_NOW'):
            @app.post('/api/whatsapp/<identifier>/send-now')
            def send_now(identifier):
                payload = request.get_json()
                if payload.get('reviewed') is not True:
                    raise ValueError('Review the saved message before sending now.')
                with self.lock, self.db() as conn:
                    row = conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone()
                    if not row:
                        abort(404)
                    # A repeated click or lost response must never create another message.
                    if row['purpose'] == 'reminder' and (row['message_id'] or row['state'] == 'submitting'
                                                        or row['dispatch_mode'] == 'immediate'):
                        return jsonify(reminder=self.status(row)), 200
                    if not self.can_send_now(row):
                        raise ValueError('Only pending scheduled reminders can be sent now.')
                    details = json.loads(row['snapshot'])
                    saved_time = (details.get('message_time') if self.app.config.get('WHATSAPP_TIME_EDITING') else '') or details['time']
                    if payload.get('time') != saved_time:
                        raise ValueError('The saved message time changed. Refresh and review it before sending.')
                    config = self.config()
                    self.app.extensions['operators'].check_destination(details['phone'])
                    if not self.token or not config.get('endpoint') or not config.get('integration_id'):
                        raise ValueError('Complete Karzoun connection settings.')
                    reviewed = self.review_key(details, config)
                    template = config['templates'][details['language']]
                    if not self.pilot_ready(conn, config, template):
                        raise ValueError('Send and verify a staff-number test for this template first.')
                    now = self.now()
                    conn.execute("""UPDATE whatsapp_reminders SET dispatch_mode='immediate',due=?,next_attempt=0,
                        reviewed_fingerprint=?,updated=?,error='',audit_note='Send now from development app'
                        WHERE id=?""", (now, reviewed, now, identifier))
                self._dispatch(identifier)
                with self.db() as conn:
                    return jsonify(reminder=self.status(conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone())), 202

        @app.post('/api/whatsapp/<identifier>/cancel')
        def cancel(identifier):
            note = request.get_json().get('note', '')
            if not isinstance(note, str) or not note.strip() or len(note) > 1000:
                raise ValueError('cancellation_note_required')
            with self.lock, self.db() as conn:
                row = conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone()
                if not row:
                    abort(404)
                if row['message_id'] or row['state'] in ('submitting', 'uncertain'):
                    raise ValueError('This message may already have been submitted. Review it in Karzoun.')
                conn.execute("UPDATE whatsapp_reminders SET staff_cancelled=1,suppressed=1,state='cancelled',updated=?,audit_note=? WHERE id=?", (self.now(), note.strip(), identifier))
            return jsonify(ok=True)

        @app.post('/api/whatsapp/<identifier>/retry')
        def retry(identifier):
            payload = request.get_json()
            note = payload.get('note', '')
            if not isinstance(note, str) or not note.strip() or len(note) > 1000:
                raise ValueError('Record what you checked in Karzoun before retrying.')
            with self.lock, self.db() as conn:
                row = conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone()
                if not row:
                    abort(404)
                if row['purpose'] not in ('reminder', 'saturday_reminder', 'waiting_answer', 'confirmed', 'manual') or row['state'] not in ('uncertain', 'blocked') or row['message_id'] or row['suppressed']:
                    raise ValueError('This reminder cannot be retried.')
                if row['state'] == 'uncertain' and payload.get('no_message_created') is not True:
                    raise ValueError('Confirm you checked Karzoun and no message was created.')
                if self.dispatch_expired(row, self.now()):
                    conn.execute("UPDATE whatsapp_reminders SET state='expired',updated=? WHERE id=?", (self.now(), identifier))
                    return jsonify(error='reminder_cutoff_passed'), 400
                conn.execute("UPDATE whatsapp_reminders SET state='scheduled',error='',next_attempt=0,audit_note=?,updated=? WHERE id=?", (note, self.now(), identifier))
            return jsonify(ok=True)

        self.app.register_blueprint(app)
