"""Durable Friday follow-up calls for unanswered Saturday appointments."""
from datetime import date, datetime, time, timedelta
import json
import uuid

from flask import abort, g, jsonify, request, send_file

from appointments import RIYADH, normalize_phone, normalized
from call_scripts import CLOSINGS, choice_for
from reminder_policy import expired, saturday_call_due
from response_export import booking_status, build_friday_export
from whatsapp_reminders import encoded


KIND = 'saturday_reminder'
PENDING = ('scheduled', 'preparing', 'queued', 'paused', 'blocked')


class SaturdayCalls:
    def __init__(self, app, whatsapp):
        self.app, self.wa = app, whatsapp
        self.workflow = app.extensions['workflow']
        with self.wa.db() as conn:
            conn.execute('''CREATE TABLE IF NOT EXISTS saturday_call_plans (
                id TEXT PRIMARY KEY,appointment_key TEXT NOT NULL UNIQUE,
                snapshot TEXT NOT NULL,due REAL NOT NULL,state TEXT NOT NULL,
                batch_id TEXT NOT NULL,row_id TEXT NOT NULL,created REAL NOT NULL,
                updated REAL NOT NULL,error TEXT NOT NULL DEFAULT '')''')
            conn.execute("""UPDATE saturday_call_plans SET state='uncertain',error='reconcile_required'
                WHERE row_id IN (SELECT r.id FROM appointment_rows r LEFT JOIN calls c ON c.id=r.call_id
                    WHERE r.call_id IS NOT NULL AND c.id IS NULL)""")
        self.routes()

    def enabled(self):
        return self.wa.settings().get('saturday_calls', {}).get('enabled') is True

    def now(self):
        return self.wa.now()

    def sources(self, conn, key=None):
        # Only previously approved, completed unanswered calls qualify. Importing
        # a workbook alone must never authorize dialing its untouched patients.
        query = '''SELECT r.*,c.rowid AS call_sequence FROM appointment_rows r
            JOIN calls c ON c.id=r.call_id
            WHERE COALESCE(r.retry_kind,'') != ? AND r.reasons='[]'
                AND c.mode='appointment' AND c.status='terminated'
                AND COALESCE(c.result,'') NOT IN ('1','2','3')'''
        rows = conn.execute(query + (' AND r.appointment_id=?' if key else '') +
                            ' ORDER BY c.rowid DESC', (KIND, key) if key else (KIND,)).fetchall()
        result, seen = {}, set()
        for source in rows:
            appointment_key = source['appointment_id']
            if appointment_key in seen:
                continue
            seen.add(appointment_key)
            details = json.loads(source['snapshot'])
            try:
                due = saturday_call_due(details['date'])
                valid = due is not None and not expired(details['date'], self.now()) and normalize_phone(details['phone']) == details['phone']
            except (ValueError, KeyError, TypeError):
                valid = False
            if not valid:
                continue
            # Any recorded decision wins, even a late callback from an older attempt.
            if conn.execute("SELECT 1 FROM calls WHERE appointment_ref=? AND mode='appointment' AND result IN ('1','2','3') LIMIT 1",
                            (appointment_key,)).fetchone():
                continue
            if conn.execute('SELECT 1 FROM appointment_rows WHERE appointment_id=? AND followup_done=1 LIMIT 1',
                            (appointment_key,)).fetchone():
                continue
            # These reminders originate from a confirmed call, reception confirmation,
            # or an explicitly confirmed report; they are not unanswered patients.
            if conn.execute("""SELECT 1 FROM whatsapp_reminders WHERE appointment_key=?
                    AND purpose IN ('reminder','confirmed')
                    AND (entry_source!='manual' OR call_id IS NOT NULL OR staff_confirmation!='{}') LIMIT 1""",
                            (appointment_key,)).fetchone():
                continue
            latest_report = conn.execute('''SELECT snapshot,reasons FROM appointment_rows
                WHERE appointment_id=? AND retry_kind IS NULL ORDER BY rowid DESC LIMIT 1''',
                (appointment_key,)).fetchone()
            if latest_report:
                current = json.loads(latest_report['snapshot'])
                if set(json.loads(latest_report['reasons'])) - {'already_submitted'}:
                    continue
                if any(current.get(field) != details.get(field) for field in ('patient_name','doctor','date','time','phone')):
                    continue
            if any(normalized(json.loads(row['snapshot']).get('status')) not in ('unconfirmed', normalized('غير مؤكد'))
                   for row in conn.execute('SELECT snapshot FROM confirmed_whatsapp_rows WHERE appointment_key=?', (appointment_key,))):
                continue
            snapshot = {field: details[field] for field in ('patient_name', 'doctor', 'date', 'time', 'phone', 'language')}
            # WhatsApp-only time overrides must never change the spoken appointment time.
            snapshot.update(appointment_id=appointment_key,
                            call_reference_date=datetime.fromtimestamp(due, RIYADH).date().isoformat())
            result[appointment_key] = snapshot
        return result

    def stop(self, conn, plan, state, reason):
        conn.execute('UPDATE saturday_call_plans SET state=?,error=?,updated=? WHERE id=?',
                     (state, reason, self.now(), plan['id']))
        conn.execute("UPDATE batches SET state='paused',error=? WHERE id=? AND EXISTS "
                     '(SELECT 1 FROM appointment_rows WHERE id=? AND call_id IS NULL)',
                     (reason, plan['batch_id'], plan['row_id']))

    def create(self, conn, key, snapshot):
        plan_id, batch_id, row_id = (str(uuid.uuid4()) for _ in range(3))
        due, now = saturday_call_due(snapshot['date']), self.now()
        policy = self.wa.settings().get('saturday_calls', {})
        conn.execute('''INSERT INTO batches(id,filename,created,target,report_dates,state,start_after,approved_by)
            VALUES(?,?,?,?,?,'review',?,?)''',
            (batch_id, 'Friday reminder · ' + snapshot['patient_name'], now, snapshot['date'],
             encoded([snapshot['date']]), due, policy.get('approved_by')))
        conn.execute('''INSERT INTO appointment_rows(id,batch_id,appointment_id,snapshot,reasons,retry_kind,retry_reason)
            VALUES(?,?,?,?,'[]',?,'Friday 2 PM follow-up for an unanswered Saturday appointment')''',
            (row_id, batch_id, key, encoded(snapshot), KIND))
        conn.execute('''INSERT INTO saturday_call_plans(id,appointment_key,snapshot,due,state,batch_id,row_id,created,updated)
            VALUES(?,?,?,?,'preparing',?,?,?,?)''', (plan_id, key, encoded(snapshot), due, batch_id, row_id, now, now))
        try:
            profile = self.workflow.profile()
            main = self.workflow.script(snapshot, profile)
            audio = {'main': self.workflow.job(conn, main, snapshot['language'], profile),
                     'closings': [self.workflow.job(conn, text, snapshot['language'], profile)
                                  for text in CLOSINGS[snapshot['language']]]}
            conn.execute('UPDATE appointment_rows SET audio=? WHERE id=?', (encoded(audio), row_id))
            conn.execute("UPDATE batches SET state='preparing' WHERE id=?", (batch_id,))
        except ValueError as exc:
            plan = conn.execute('SELECT * FROM saturday_call_plans WHERE id=?', (plan_id,)).fetchone()
            self.stop(conn, plan, 'blocked', str(exc))

    def dispatch_blocker(self, conn, row):
        plan = conn.execute('SELECT * FROM saturday_call_plans WHERE row_id=?', (row['id'],)).fetchone()
        if not plan or plan['state'] not in PENDING:
            return 'saturday_call_cancelled'
        if not self.enabled():
            return 'saturday_calls_disabled'
        snapshot = json.loads(plan['snapshot'])
        if expired(snapshot['date'], self.now()):
            return 'saturday_call_window_closed'
        if self.now() < plan['due']:
            return 'saturday_call_not_due'
        current = self.sources(conn, plan['appointment_key']).get(plan['appointment_key'])
        if not current:
            return 'saturday_call_cancelled'
        if current != snapshot or json.loads(row['snapshot']) != snapshot:
            return 'saturday_call_details_changed'
        if conn.execute("SELECT 1 FROM calls WHERE appointment_ref=? AND id!=? AND status NOT IN ('terminated','rejected','unknown') LIMIT 1",
                        (plan['appointment_key'], row['call_id'] or '')).fetchone():
            return 'retry_call_active'
        return ''

    def tick(self):
        with self.wa.lock, self.wa.db() as conn:
            enabled = self.enabled()
            sources = self.sources(conn)
            if enabled:
                for key, snapshot in sources.items():
                    if not expired(snapshot['date'], self.now()) and not conn.execute(
                            'SELECT 1 FROM saturday_call_plans WHERE appointment_key=?', (key,)).fetchone():
                        self.create(conn, key, snapshot)
            for plan in conn.execute("SELECT * FROM saturday_call_plans WHERE state NOT IN ('complete','cancelled','expired','failed')").fetchall():
                row = conn.execute('SELECT * FROM appointment_rows WHERE id=?', (plan['row_id'],)).fetchone()
                if not row:
                    self.stop(conn, plan, 'cancelled', 'saturday_call_cancelled')
                    continue
                if row['call_id']:
                    call = conn.execute('SELECT status FROM calls WHERE id=?', (row['call_id'],)).fetchone()
                    if not call:
                        continue  # Another request may be between reservation and submission.
                    status = call['status']
                    state = {'terminated': 'complete', 'rejected': 'failed', 'unknown': 'uncertain'}.get(status, 'calling')
                    conn.execute('UPDATE saturday_call_plans SET state=?,updated=? WHERE id=?', (state, self.now(), plan['id']))
                    continue
                snapshot = json.loads(plan['snapshot'])
                if expired(snapshot['date'], self.now()):
                    self.stop(conn, plan, 'expired', 'saturday_call_window_closed')
                    continue
                if plan['appointment_key'] not in sources:
                    self.stop(conn, plan, 'cancelled', 'saturday_call_cancelled')
                    continue
                if not enabled:
                    self.stop(conn, plan, 'paused', 'saturday_calls_disabled')
                    continue
                if sources[plan['appointment_key']] != snapshot:
                    self.stop(conn, plan, 'blocked', 'saturday_call_details_changed')
                    continue
                batch = conn.execute('SELECT * FROM batches WHERE id=?', (plan['batch_id'],)).fetchone()
                if batch['state'] == 'archived':
                    self.stop(conn, plan, 'cancelled', 'saturday_call_cancelled')
                    continue
                if batch['state'] in ('paused', 'review') and batch['error'] not in ('restart_review', 'saturday_calls_disabled', 'retry_call_active'):
                    conn.execute("UPDATE saturday_call_plans SET state='blocked',error=? WHERE id=?",
                                 (batch['error'] or 'audio_not_ready', plan['id']))
                    continue
                audio_state, _ = self.workflow.audio_state(conn, json.loads(row['audio']), snapshot)
                if audio_state != 'ready':
                    conn.execute('UPDATE saturday_call_plans SET state=?,error=? WHERE id=?',
                        ('preparing' if audio_state == 'preparing' else 'blocked', '' if audio_state == 'preparing' else 'audio_not_ready', plan['id']))
                    continue
                try:
                    self.app.extensions['operators'].check_destination(snapshot['phone'])
                    if not self.workflow.ready_connection():
                        raise ValueError('connection_required')
                except ValueError as exc:
                    self.stop(conn, plan, 'blocked', str(exc))
                    continue
                conn.execute("UPDATE batches SET state='running',error='',start_after=? WHERE id=?",
                             (plan['due'], plan['batch_id']))
                conn.execute("UPDATE saturday_call_plans SET state='scheduled',error='',updated=? WHERE id=?", (self.now(), plan['id']))

    def public_config(self, offset=0, limit=100, search='', group='all', date_from='', date_to=''):
        # Filter and count the full history before paging, including older Fridays.
        source = '''FROM saturday_call_plans p LEFT JOIN appointment_rows r ON r.id=p.row_id
            LEFT JOIN calls c ON c.id=r.call_id'''
        category = """CASE WHEN p.state IN ('scheduled','preparing','queued','calling') THEN 'upcoming'
            WHEN p.state IN ('paused','blocked','failed','uncertain','expired')
                OR (p.state='complete' AND COALESCE(c.result,'') != '1' AND COALESCE(r.followup_done,0)=0) THEN 'attention'
            ELSE 'finished' END"""
        where, params = [], []
        try:
            first = date.fromisoformat(date_from) if date_from else None
            last = date.fromisoformat(date_to) if date_to else None
            if (first and first.isoformat() != date_from) or (last and last.isoformat() != date_to):
                raise ValueError()
            start = datetime.combine(first, time.min, RIYADH).timestamp() if first else None
            end = datetime.combine(last + timedelta(days=1), time.min, RIYADH).timestamp() if last else None
        except (ValueError, OverflowError):
            raise ValueError('Use valid call dates in YYYY-MM-DD format.')
        if first and last and first > last:
            raise ValueError('The start call date must be on or before the end date.')
        if start is not None:
            where.append('p.due >= ?')
            params.append(start)
        if end is not None:
            where.append('p.due < ?')
            params.append(end)
        if search.strip():
            where.append("instr(lower(COALESCE(json_extract(p.snapshot,'$.patient_name'),'') || ' ' || COALESCE(json_extract(p.snapshot,'$.phone'),'') || ' ' || COALESCE(json_extract(p.snapshot,'$.doctor'),'') || ' ' || COALESCE(json_extract(p.snapshot,'$.date'),'')), lower(?)) > 0")
            params.append(search.strip())
        base = ' WHERE ' + ' AND '.join(where) if where else ''
        with self.wa.db() as conn:
            counts = {key: 0 for key in ('all', 'upcoming', 'attention', 'finished')}
            for row in conn.execute(f'SELECT {category} AS category, count(*) AS n {source}{base} GROUP BY category', params):
                counts[row['category']] = row['n']
                counts['all'] += row['n']
            if group in ('upcoming', 'attention', 'finished'):
                where.append(f'({category}) = ?')
                params.append(group)
            else:
                group = 'all'
            total = counts[group]
            offset = min(offset, max(0, ((total - 1) // limit) * limit)) if limit else 0
            clause = ' WHERE ' + ' AND '.join(where) if where else ''
            paging = ' LIMIT ? OFFSET ?' if limit else ''
            plans = []
            for row in conn.execute(f'''SELECT p.*,r.call_id,r.followup_done,c.status AS call_status,c.result,c.menu_version {source}{clause}
                ORDER BY CASE WHEN p.state IN ('scheduled','preparing','queued','paused','blocked','calling') THEN 0 ELSE 1 END,
                    p.due DESC,p.created DESC,p.id DESC''' + paging, (*params, limit, offset) if limit else params):
                item = dict(row)
                item['appointment'] = json.loads(item.pop('snapshot'))
                choice = choice_for(item['result'], item['menu_version'])
                item['patient_response'] = choice[0] if choice else None
                item['can_cancel'] = item['state'] in PENDING and not item['call_id']
                plans.append(item)
        return {'enabled': self.enabled(), 'plans': plans, 'counts': counts, 'total': total, 'offset': offset, 'limit': limit}

    def export_rows(self, search='', group='all', date_from='', date_to=''):
        # Reuse the list's filters, but include every matching page in one workbook.
        with self.wa.lock, self.wa.db() as conn:
            plans = self.public_config(limit=None, search=search, group=group,
                                       date_from=date_from, date_to=date_to)['plans']
            for plan in plans:
                key, details = plan['appointment_key'], plan['appointment']
                source = conn.execute('''SELECT r.snapshot,b.created FROM appointment_rows r
                    JOIN batches b ON b.id=r.batch_id WHERE r.appointment_id=? AND r.retry_kind IS NULL
                    ORDER BY r.rowid DESC LIMIT 1''', (key,)).fetchone()
                original = json.loads(source['snapshot']) if source else {}
                details['file_number'] = original.get('file_number', '')
                decision = conn.execute('''SELECT result,created,menu_version FROM calls WHERE mode='appointment'
                    AND appointment_ref=? AND result IN ('1','2','3')
                    ORDER BY created DESC,rowid DESC LIMIT 1''', (key,)).fetchone()
                staff = self.app.extensions['staff_confirmation'].active(conn, key)
                report = conn.execute('''SELECT r.snapshot,b.created FROM confirmed_whatsapp_rows r
                    JOIN confirmed_whatsapp_batches b ON b.id=r.batch_id WHERE r.appointment_key=?
                    ORDER BY r.rowid DESC LIMIT 1''', (key,)).fetchone()
                reports = [row for row in (source, report) if row]
                current_report = max(reports, key=lambda row:row['created']) if reports else None
                saved = json.loads(current_report['snapshot']).get('status', '') if current_report else ''
                if staff:
                    status = 'مؤكد'
                elif decision:
                    status = {'CONFIRMED':'مؤكد', 'CANCELLATION_REQUESTED':'طلب إلغاء الموعد',
                              'RESCHEDULE_REQUESTED':'طلب تغيير الموعد'}[choice_for(decision['result'], decision['menu_version'])[0]]
                else:
                    status = booking_status(saved) if saved else 'غير مؤكد'
                decided_at = decision['created'] if decision else 0
                if staff:
                    receipt = self.app.extensions['staff_confirmation'].existing(conn, key)
                    decided_at = json.loads(receipt['staff_confirmation']).get('at', decided_at)
                if (current_report and current_report['created'] >= decided_at
                        and normalized(saved) not in ('', 'unconfirmed', 'confirmed', normalized('غير مؤكد'), normalized('مؤكد'))):
                    status = booking_status(saved)
                # Do not export a confirmation for obsolete appointment details.
                if original and any(original.get(field) != details.get(field)
                                    for field in ('patient_name','doctor','date','time','phone')):
                    status = 'تحتاج مراجعة'
                latest = conn.execute('''SELECT r.followup_done,r.followup_note FROM appointment_rows r
                    LEFT JOIN calls c ON c.id=r.call_id WHERE r.appointment_id=?
                    ORDER BY c.created DESC,c.rowid DESC,r.rowid DESC LIMIT 1''', (key,)).fetchone()
                plan.update(appointment_status=status, staff_confirmed=staff,
                            followup_done=latest['followup_done'] if latest else 0,
                            followup_note=latest['followup_note'] if latest else '')
            return plans

    def cancel_batch(self, conn, batch_id):
        plan = conn.execute('SELECT * FROM saturday_call_plans WHERE batch_id=?', (batch_id,)).fetchone()
        if plan:
            self.stop(conn, plan, 'cancelled', 'saturday_call_cancelled')

    def routes(self):
        @self.app.get('/api/saturday-calls/export')
        def export_friday_calls():
            rows = self.export_rows(request.args.get('search', ''), request.args.get('group', 'all'),
                                    request.args.get('date_from', ''), request.args.get('date_to', ''))
            output = build_friday_export(rows, self.workflow.profile().get('clinic_ar', ''))
            return send_file(output, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                             as_attachment=True, download_name='friday-calls-' + datetime.fromtimestamp(self.now(), RIYADH).strftime('%Y-%m-%d') + '.xlsx')

        @self.app.post('/api/saturday-calls/settings')
        def saturday_call_settings():
            payload = request.get_json()
            if not isinstance(payload, dict) or type(payload.get('enabled')) is not bool:
                raise ValueError('Choose whether Friday calls are enabled.')
            with self.wa.lock:
                settings = self.wa.settings()
                settings['saturday_calls'] = {'enabled': payload['enabled'], 'approved_by': g.operator['id']}
                self.wa.save_settings(settings)
                self.tick()
            return jsonify(saturday_calls=self.public_config())

        @self.app.post('/api/saturday-calls/<identifier>/cancel')
        def cancel_saturday_call(identifier):
            with self.wa.lock, self.wa.db() as conn:
                plan = conn.execute('SELECT p.*,r.call_id FROM saturday_call_plans p JOIN appointment_rows r ON r.id=p.row_id WHERE p.id=?', (identifier,)).fetchone()
                if not plan:
                    abort(404)
                if plan['call_id']:
                    raise ValueError('saturday_call_already_started')
                self.stop(conn, plan, 'cancelled', 'saturday_call_cancelled')
            return jsonify(ok=True)
