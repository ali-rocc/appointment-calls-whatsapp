"""Immediate confirmation requests after the final unanswered call attempt."""
from datetime import datetime
import json
import uuid

from appointments import RIYADH, normalize_phone, normalized
from karzoun import FIELDS, parameter_slots, template_params


KIND = 'waiting_answer'
TEMPLATE_ID = '1737105291277955'
TEMPLATE_NAME = 'appt_waiting_answer_maqsam'


def mapped_template(item):
    """Bind the approved template's four text variables and quick replies."""
    if item.get('template_id') != TEMPLATE_ID or item.get('name') != TEMPLATE_NAME:
        raise ValueError('Karzoun returned a different awaiting-response template.')
    slots, _ = parameter_slots(item)
    if slots != [{'component': 'body', 'key': str(n)} for n in range(1, 5)]:
        raise ValueError('The awaiting-response template variables changed. Review its mappings.')
    recipe = {'BODY_{{1}}': '{{patient_name}}', 'BODY_{{2}}': '{{weekday_time}}',
              'BODY_{{3}}': '{{date}}', 'BODY_{{4}}': '{{doctor}}'}
    buttons = [button for component in item.get('components', [])
               if component.get('type') == 'BUTTONS' for button in component.get('buttons', [])]
    if len(buttons) != 2 or any(button.get('type') != 'QUICK_REPLY' for button in buttons):
        raise ValueError('The awaiting-response template buttons changed. Review the template.')
    recipe.update({f'BUTTON_{index}': button['text'] for index, button in enumerate(buttons, 1)})
    if {entry['name'] for entry in item.get('mapping', [])} != set(recipe):
        raise ValueError('The awaiting-response template parameters changed. Review the template.')
    template_params(item, recipe, {field: 'Preview' for field in FIELDS})
    return {**item, 'recipe': recipe, 'value_language': 'ar'}


class WaitingAnswerWhatsApp:
    def __init__(self, reminders):
        self.wa = reminders

    def config(self):
        return self.wa.config().get(KIND, {})

    def candidate(self, conn, key):
        from whatsapp_reminders import appointment_details

        source = conn.execute('''SELECT c.*,COALESCE(r.snapshot,m.snapshot) AS snapshot,r.reasons,r.followup_done
            FROM calls c LEFT JOIN appointment_rows r ON r.call_id=c.id
            LEFT JOIN manual_appointments m ON m.call_id=c.id
            WHERE c.mode='appointment' AND c.appointment_ref=? ORDER BY c.rowid DESC LIMIT 1''', (key,)).fetchone()
        # Only appointments that were actually called and still need follow-up.
        if (not source or source['status'] not in ('terminated', 'rejected') or not source['snapshot']
                or source['followup_done'] or (source['reasons'] and json.loads(source['reasons']))):
            return None
        if conn.execute("SELECT 1 FROM whatsapp_reminders WHERE call_id=? AND purpose='test'", (source['id'],)).fetchone():
            return None
        try:
            saved = json.loads(source['snapshot'])
            details = appointment_details(saved, source['phone'])
            if normalize_phone(details['phone']) != details['phone']:
                return None
        except (ValueError, TypeError, KeyError):
            return None
        today = datetime.fromtimestamp(self.wa.now(), RIYADH).date().isoformat()
        call_day = datetime.fromtimestamp(source['ended_at'] or source['created'], RIYADH).date().isoformat()
        # This is a same-call-day confirmation request for an upcoming booking.
        # Never catch up old unanswered calls on the appointment day.
        if (call_day != today or details['date'] <= today
                or details['date'] < self.config().get('start_date', today)):
            return None
        canonical = details['appointment_id']
        # Re-imports may add a booking ID to an appointment previously keyed by name.
        aliases = {key, canonical}
        for row in conn.execute('''SELECT appointment_id,snapshot FROM appointment_rows
                WHERE json_extract(snapshot,'$.date')=?''', (details['date'],)):
            other = json.loads(row['snapshot'])
            try:
                if appointment_details(other, other.get('phone', ''))['appointment_id'] == canonical:
                    aliases.add(row['appointment_id'])
            except ValueError:
                continue
        marks, keys = ','.join('?' for _ in aliases), tuple(aliases)
        if conn.execute(f'''SELECT 1 FROM calls WHERE mode='appointment' AND appointment_ref IN ({marks})
                AND (result IN ('1','2','3') OR status NOT IN ('terminated','rejected')) LIMIT 1''', keys).fetchone():
            return None
        if conn.execute(f'''SELECT 1 FROM appointment_rows WHERE appointment_id IN ({marks})
                AND followup_done=1 LIMIT 1''', keys).fetchone():
            return None
        scheduler = self.wa.app.extensions['workflow'].scheduler
        if scheduler.enabled and conn.execute(f'''SELECT 1 FROM retry_plans p
                JOIN appointment_rows r ON r.id=p.root_id WHERE r.appointment_id IN ({marks})
                AND p.state IN ('watching','scheduled','queued','paused')
                AND (p.attempts<p.max_retries OR p.pending_id IS NOT NULL) LIMIT 1''', keys).fetchone():
            return None
        # Approved or prepared callbacks must finish before the final request.
        if conn.execute(f'''SELECT 1 FROM appointment_rows r JOIN batches b ON b.id=r.batch_id
                WHERE r.appointment_id IN ({marks}) AND r.call_id IS NULL
                AND r.retry_kind IN ('no_response','admin','automatic') AND b.state NOT IN ('archived','complete')
                AND b.error!='retry_cancelled' AND (r.retry_kind!='automatic' OR ?) LIMIT 1''',
                (*keys, scheduler.enabled)).fetchone():
            return None
        if conn.execute(f'''SELECT 1 FROM whatsapp_reminders
                WHERE (appointment_key IN ({marks}) OR json_extract(snapshot,'$.appointment_id')=?)
                AND purpose IN ('reminder','confirmed','saturday_reminder')
                AND (entry_source!='manual' OR call_id IS NOT NULL OR staff_confirmation!='{{}}') LIMIT 1''',
                (*keys, canonical)).fetchone():
            return None
        current = conn.execute(f'''SELECT snapshot,reasons FROM appointment_rows
            WHERE appointment_id IN ({marks}) AND retry_kind IS NULL ORDER BY rowid DESC LIMIT 1''', keys).fetchone()
        if current:
            latest = json.loads(current['snapshot'])
            if set(json.loads(current['reasons'])) - {'already_submitted'}:
                return None
            if any(latest.get(field) != saved.get(field) for field in ('patient_name','phone','doctor','date','time')):
                return None
        for report in conn.execute(f'''SELECT snapshot FROM confirmed_whatsapp_rows
                WHERE appointment_key IN ({marks})''', keys):
            if normalized(json.loads(report['snapshot']).get('status')) not in ('unconfirmed', normalized('غير مؤكد')):
                return None
        details['message_kind'] = KIND
        details['call_date'] = call_day
        return details, source['id']

    def suppress(self, conn, identifier):
        conn.execute('''UPDATE whatsapp_reminders SET suppressed=1,updated=?,
            state=CASE WHEN state IN ('submitting','uncertain') THEN state ELSE 'cancelled' END,
            error='This appointment is no longer awaiting a response or follow-up is complete.'
            WHERE id=? AND message_id IS NULL AND suppressed=0''', (self.wa.now(), identifier))

    def recheck(self, conn, row):
        candidate = self.candidate(conn, row['appointment_key'])
        saved = json.loads(row['snapshot'])
        if not candidate or any(saved.get(field) != candidate[0].get(field)
                for field in ('patient_name','phone','doctor','date','time','language','call_date')):
            self.suppress(conn, row['id'])

    def sync(self, conn, now):
        from whatsapp_reminders import encoded

        if not self.config().get('template'):
            return
        for pending in conn.execute("""SELECT * FROM whatsapp_reminders WHERE purpose='waiting_answer'
                AND message_id IS NULL AND suppressed=0 AND state IN ('scheduled','blocked')""").fetchall():
            if not self.wa.dispatch_expired(pending, now):
                self.recheck(conn, pending)
        today = datetime.fromtimestamp(now, RIYADH).date().isoformat()
        sources = conn.execute('''SELECT DISTINCT c.appointment_ref AS appointment_id FROM calls c
            LEFT JOIN appointment_rows r ON r.call_id=c.id
            LEFT JOIN manual_appointments m ON m.call_id=c.id WHERE c.mode='appointment' AND c.appointment_ref!=''
            AND c.status IN ('terminated','rejected') AND COALESCE(c.result,'') NOT IN ('1','2','3')
            AND COALESCE(r.reasons,'[]')='[]' AND COALESCE(r.followup_done,0)=0
            AND json_extract(COALESCE(r.snapshot,m.snapshot),'$.date')>=?''',
            (max(today, self.config().get('start_date', today)),)).fetchall()
        for source in sources:
            candidate = self.candidate(conn, source['appointment_id'])
            if not candidate:
                continue
            details, call_id = candidate
            # The outbox's canonical snapshot provides duplicate protection across aliases.
            existing = conn.execute("""SELECT * FROM whatsapp_reminders WHERE purpose='waiting_answer'
                AND (appointment_key=? OR json_extract(snapshot,'$.appointment_id')=?) LIMIT 1""",
                (source['appointment_id'], details['appointment_id'])).fetchone()
            if existing:
                # A temporarily active call may have suppressed this message. A
                # later completed unanswered call can restore that same outbox row.
                if existing['state'] in ('cancelled', 'expired') and not existing['staff_cancelled'] and not existing['message_id']:
                    previous = json.loads(existing['snapshot'])
                    if self.wa.app.config.get('WHATSAPP_TIME_EDITING') and previous.get('message_time'):
                        details['message_time'] = previous['message_time']
                    conn.execute("""UPDATE whatsapp_reminders SET appointment_key=?,call_id=?,snapshot=?,due=?,
                        suppressed=0,state='scheduled',error='',next_attempt=0,updated=? WHERE id=?""",
                        (source['appointment_id'],call_id,encoded(details),now,now,existing['id']))
                continue  # Staff cancellations and ambiguous submissions never re-enrol.
            conn.execute('''INSERT INTO whatsapp_reminders
                (id,appointment_key,purpose,call_id,snapshot,due,created,updated)
                VALUES(?,?,'waiting_answer',?,?,?,?,?)''',
                (str(uuid.uuid4()), source['appointment_id'], call_id, encoded(details), now, now, now))
