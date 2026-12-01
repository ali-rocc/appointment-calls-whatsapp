"""Read-only presentation of reports, call tasks, and appointment activity."""
class AppointmentActivity:
    def __init__(self, workflow):
        self.workflow = workflow

    def catalog(self, conn, reports_only=False):
        query = '''SELECT b.*,
            (SELECT retry_kind FROM appointment_rows r WHERE r.batch_id=b.id
                AND retry_kind IS NOT NULL LIMIT 1) AS task_type,
            (SELECT appointment_id FROM appointment_rows r WHERE r.batch_id=b.id LIMIT 1) AS appointment_key
            FROM batches b'''
        if reports_only:
            query += ''' WHERE NOT EXISTS (SELECT 1 FROM appointment_rows r
                WHERE r.batch_id=b.id AND r.retry_kind IS NOT NULL)'''
        batches = [dict(row) for row in conn.execute(query + ' ORDER BY b.created DESC,b.rowid DESC')]
        owners = {}
        if not reports_only:
            for row in conn.execute('''SELECT appointment_id,batch_id FROM appointment_rows
                WHERE retry_kind IS NULL AND appointment_id!=''
                ORDER BY (call_id IS NOT NULL) DESC,rowid DESC'''):
                owners.setdefault(row['appointment_id'], row['batch_id'])
        for batch in batches:
            batch['kind'] = 'call_task' if batch['task_type'] else 'report'
            batch['automatic'] = batch['task_type'] in ('automatic', 'saturday_reminder')
            batch['report_id'] = owners.get(batch.pop('appointment_key')) if batch['task_type'] else batch['id']
        return batches

    def describe(self, conn, batch):
        catalog = self.catalog(conn)
        meta = next(item for item in catalog if item['id'] == batch['id'])
        batch.update({key: meta[key] for key in ('kind', 'task_type', 'report_id')})
        parent = next((item for item in catalog if item['id'] == meta['report_id']), None)
        batch['parent_report'] = {key: parent[key] for key in ('id', 'filename', 'target')} if parent else None

    def summary(self, conn, key):
        if not key:
            return None
        worker = self.workflow
        records = conn.execute('''SELECT c.id,r.id AS row_id,r.followup_done,r.reconciled
            FROM calls c LEFT JOIN appointment_rows r ON r.call_id=c.id
            WHERE c.mode='appointment' AND c.appointment_ref=? ORDER BY c.rowid DESC''', (key,)).fetchall()
        latest = worker.get_call(records[0]['id'], conn=conn) if records else None
        upcoming = []
        for row in conn.execute('''SELECT r.id,r.batch_id,r.retry_kind,b.state,b.start_after,b.error
            FROM appointment_rows r JOIN batches b ON b.id=r.batch_id
            WHERE r.appointment_id=? AND r.call_id IS NULL AND r.retry_kind IS NOT NULL
                AND b.state!='archived' ORDER BY r.rowid''', (key,)):
            item = dict(row)
            if item['retry_kind'] == 'saturday_reminder':
                plan = conn.execute('SELECT id,state,due FROM saturday_call_plans WHERE row_id=?', (row['id'],)).fetchone()
                if not plan or plan['state'] not in ('scheduled','preparing','queued','paused','blocked'):
                    continue
                item.update(state=plan['state'], due=plan['due'], saturday_plan_id=plan['id'])
            else:
                plan = conn.execute('SELECT * FROM retry_plans WHERE pending_id=?', (row['id'],)).fetchone()
                if plan and plan['state'] not in ('scheduled','queued','paused','watching'):
                    continue
                item['due'] = plan['due'] if plan else row['start_after']
                if plan:
                    item['retry_root_id'] = plan['root_id']
            upcoming.append(item)
        for plan in conn.execute('''SELECT p.* FROM retry_plans p
            JOIN appointment_rows r ON r.id=p.root_id
            WHERE r.appointment_id=? AND p.pending_id IS NULL AND p.state='scheduled' ''', (key,)):
            upcoming.append({'retry_kind':'automatic','state':'scheduled','due':plan['due'],
                             'retry_root_id':plan['root_id'],'batch_id':None})
        reminders = [worker.app.extensions['whatsapp'].status(row) for row in conn.execute(
            "SELECT * FROM whatsapp_reminders WHERE appointment_key=? AND purpose IN ('reminder','saturday_reminder','waiting_answer','confirmed') ORDER BY created", (key,))]
        staff = next((item['staff_confirmation'] for item in reminders
                      if item['staff_confirmation'] and not item['staff_confirmation'].get('superseded_by')), None)
        needs_followup = bool(records and not records[0]['followup_done'] and not staff and latest and (
            latest['patient_response'] in ('CANCELLATION_REQUESTED','RESCHEDULE_REQUESTED','NO_RESPONSE')
            or (latest['status'] == 'unknown' and not records[0]['reconciled'])))
        return {'latest_call':latest, 'latest_row_id':records[0]['row_id'] if records else None,
                'attempt_count':len(records), 'needs_followup':needs_followup,
                'staff_confirmation':staff, 'reminders':reminders,
                'upcoming':sorted(upcoming,key=lambda item:item.get('due') or float('inf'))}
