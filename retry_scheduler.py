"""Durable, bounded hourly retries for an explicitly started appointment list."""
import json
import time
import uuid


ACTIVE_STATES = ('watching', 'scheduled', 'queued', 'paused')


class RetryScheduler:
    # Keep the implementation available, but staff settings cannot enable it.
    enabled = False

    def __init__(self, workflow):
        self.workflow = workflow
        with workflow.db() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS retry_plans (
                root_id TEXT PRIMARY KEY, last_id TEXT NOT NULL, pending_id TEXT,
                max_retries INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                due REAL, state TEXT NOT NULL DEFAULT 'watching', reason TEXT NOT NULL DEFAULT '')""")
            if not self.enabled:
                self.cancel(conn)

    def enroll(self, conn, row, limit):
        if self.enabled and limit and row['retry_kind'] not in ('automatic', 'saturday_reminder'):
            conn.execute("""INSERT INTO retry_plans(root_id,last_id,max_retries) VALUES(?,?,?)
                ON CONFLICT(root_id) DO UPDATE SET state='watching',reason='',max_retries=excluded.max_retries
                WHERE retry_plans.state='cancelled' AND retry_plans.pending_id IS NULL""",
                         (row['id'], row['id'], limit))

    def stop(self, conn, plan, state='cancelled', reason='retry_cancelled'):
        conn.execute("UPDATE retry_plans SET state=?,reason=? WHERE root_id=?", (state, reason, plan['root_id']))
        if plan['pending_id']:
            conn.execute("UPDATE batches SET state='paused',error=? WHERE id IN "
                         "(SELECT batch_id FROM appointment_rows WHERE id=? AND call_id IS NULL) AND state!='archived'",
                         (reason, plan['pending_id']))

    def cancel(self, conn, batch_id=None, appointment_id=None, root_id=None):
        for plan in conn.execute("SELECT p.*,r.batch_id,r.appointment_id FROM retry_plans p JOIN appointment_rows r ON r.id=p.root_id WHERE p.state IN ('watching','scheduled','queued','paused')").fetchall():
            if ((batch_id is None or plan['batch_id'] == batch_id)
                    and (appointment_id is None or plan['appointment_id'] == appointment_id)
                    and (root_id is None or plan['root_id'] == root_id)):
                self.stop(conn, plan)

    def blocker(self, conn, plan):
        source = conn.execute("SELECT * FROM appointment_rows WHERE id=?", (plan['last_id'],)).fetchone()
        if not source:
            return 'retry_not_available'
        # A late valid answer from ANY attempt in this chain cancels further calls.
        answered = conn.execute("""SELECT 1 FROM appointment_rows r JOIN calls c ON c.id=r.call_id
            WHERE r.appointment_id=? AND r.rowid >= (SELECT rowid FROM appointment_rows WHERE id=?)
            AND (c.result IN ('1','2','3') OR r.followup_done=1) LIMIT 1""",
            (source['appointment_id'], plan['root_id'])).fetchone()
        if answered:
            return 'retry_response_changed'
        reserved = conn.execute("SELECT call_id FROM appointment_rows WHERE id=?", (plan['pending_id'],)).fetchone() if plan['pending_id'] else None
        return self.workflow.retry_blocker(conn, source, 'no_response', reserved[0] if reserved and reserved[0] else '')

    def dispatch_blocker(self, conn, row):
        if row['retry_kind'] != 'automatic':
            return ''
        if not self.enabled:
            return 'retry_cancelled'
        plan = conn.execute("SELECT * FROM retry_plans WHERE pending_id=?", (row['id'],)).fetchone()
        if not plan or plan['state'] != 'queued':
            return 'retry_cancelled'
        if plan['due'] is None or plan['due'] > time.time():
            return 'retry_not_due'
        return self.blocker(conn, plan)

    def resume(self, conn, batch_id):
        if not self.enabled:
            self.cancel(conn)
            return
        for plan in conn.execute("SELECT p.* FROM retry_plans p JOIN appointment_rows r ON r.id=p.pending_id WHERE r.batch_id=? AND p.state='paused'", (batch_id,)).fetchall():
            blocker = self.blocker(conn, plan)
            if blocker:
                raise ValueError(blocker)
            conn.execute("UPDATE retry_plans SET state='queued',reason='' WHERE root_id=?", (plan['root_id'],))

    def tick(self):
        worker = self.workflow
        with worker.lock, worker.db() as conn:
            if not self.enabled:
                self.cancel(conn)
                return
            plans = conn.execute("SELECT * FROM retry_plans WHERE state IN ('watching','scheduled','queued')").fetchall()
            for saved in plans:
                plan = dict(saved)
                if plan['pending_id']:
                    pending = conn.execute("SELECT r.*,b.state AS batch_state,b.error FROM appointment_rows r JOIN batches b ON b.id=r.batch_id WHERE r.id=?", (plan['pending_id'],)).fetchone()
                    if pending and pending['call_id']:
                        conn.execute("UPDATE retry_plans SET last_id=pending_id,pending_id=NULL,attempts=attempts+1,due=NULL,state='watching' WHERE root_id=?", (plan['root_id'],))
                        plan.update(last_id=plan['pending_id'], pending_id=None, attempts=plan['attempts']+1, due=None, state='watching')
                    elif not pending or pending['batch_state'] == 'archived':
                        self.stop(conn, plan)
                        continue
                    elif pending['batch_state'] != 'running' and pending['error'] != 'restart_review':
                        self.stop(conn, plan, 'paused', pending['error'] or 'retry_paused')
                        continue
                source = conn.execute("SELECT * FROM appointment_rows WHERE id=?", (plan['last_id'],)).fetchone()
                if not source or not source['call_id']:
                    continue
                call = worker.get_call(source['call_id'])
                if call and call['status'] in ('submitting','submitted','awaiting-connect','awaiting-entry','closing'):
                    continue
                blocker = self.blocker(conn, plan)
                if blocker:
                    self.stop(conn, plan, 'complete' if blocker == 'retry_response_changed' else 'paused', blocker)
                    continue
                if plan['attempts'] >= plan['max_retries']:
                    self.stop(conn, plan, 'complete', 'retry_limit_reached')
                    continue
                if plan['due'] is None:
                    plan['due'] = (call.get('ended_at') or time.time()) + 3600
                    conn.execute("UPDATE retry_plans SET due=?,state='scheduled' WHERE root_id=?", (plan['due'], plan['root_id']))
                if plan['due'] > time.time():
                    continue
                if plan['pending_id']:
                    # Pending retries recovered after restart still pass dispatch checks.
                    conn.execute("UPDATE batches SET state='running',error='' WHERE id=? AND error='restart_review'", (pending['batch_id'],))
                    continue
                if conn.execute("SELECT 1 FROM appointment_rows WHERE retry_of=?", (source['call_id'],)).fetchone():
                    self.stop(conn, plan, reason='retry_not_latest')
                    continue
                snapshot = json.loads(source['snapshot'])
                audio_state, jobs = worker.audio_state(conn, json.loads(source['audio']), snapshot)
                profile = worker.profile()
                same_voice = all(json.loads(j['payload'])['voice'] == profile['voice_' + snapshot['language']]
                                 and json.loads(j['payload'])['rate'] == profile['rate'] for j in jobs if j)
                ready = audio_state == 'ready' and same_voice
                batch_id, row_id = str(uuid.uuid4()), str(uuid.uuid4())
                conn.execute("INSERT INTO batches(id,filename,created,target,report_dates,state,error) VALUES(?,?,?,?,?,?,?)",
                    (batch_id, 'Automatic callback', time.time(), snapshot['date'], json.dumps([snapshot['date']]),
                     'running' if ready else 'review', '' if ready else 'audio_not_ready'))
                conn.execute('UPDATE batches SET approved_by=(SELECT approved_by FROM batches WHERE id=?) WHERE id=?', (source['batch_id'], batch_id))
                conn.execute("""INSERT INTO appointment_rows(id,batch_id,appointment_id,snapshot,reasons,audio,retry_of,retry_kind,retry_reason)
                    VALUES(?,?,?,?,'[]',?,?,'automatic',?)""",
                    (row_id, batch_id, source['appointment_id'], source['snapshot'], source['audio'] if ready else '{}',
                     source['call_id'], f"Hourly retry {plan['attempts']+1} of {plan['max_retries']}"))
                conn.execute("UPDATE retry_plans SET pending_id=?,state=?,reason=? WHERE root_id=?",
                    (row_id, 'queued' if ready else 'paused', '' if ready else 'audio_not_ready', plan['root_id']))

    def view(self):
        if not self.enabled:
            return []
        with self.workflow.db() as conn:
            rows = conn.execute("""SELECT p.*,r.snapshot,r.batch_id,
                (SELECT batch_id FROM appointment_rows WHERE id=p.pending_id) AS pending_batch_id
                FROM retry_plans p JOIN appointment_rows r ON r.id=p.root_id
                WHERE p.state IN ('watching','scheduled','queued','paused') ORDER BY p.due,p.root_id""").fetchall()
            return [{**dict(r), 'snapshot': None, 'patient_name': json.loads(r['snapshot'])['patient_name']} for r in rows]
