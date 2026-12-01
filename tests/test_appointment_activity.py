"""Appointments stay together while durable call jobs retain their own records."""
from test_workflow import rig, upload, prepare, start, finish
from test_retries import no_response, retry, cooldown
from test_saturday_calls import rig as saturday_rig, whatsapp_rig, confirmed, enabled, pump


def callback_flow(rig):
    report = prepare(rig, upload(rig))
    start(rig, report)
    no_response(rig)
    row = rig.worker.view(report['id'])['rows'][0]
    task = retry(rig, row).json['batch']
    return report, row, task


def test_report_catalog_excludes_callback_jobs_and_retains_their_parent(rig):
    report, row, task = callback_flow(rig)
    overview = rig.client.get('/api/workflow').json
    assert [item['id'] for item in overview['reports']] == [report['id']]
    assert len(overview['batches']) == 2
    compact = rig.client.get('/api/workflow?catalog=reports').json
    assert compact['reports'] == overview['reports']
    assert compact['batches'] == overview['reports']
    assert compact['retry_plans'] == overview['retry_plans']
    assert compact['unresolved'] == overview['unresolved']
    assert rig.client.get('/api/batches/' + task['id']).json['batch']['report_id'] == report['id']
    assert task['kind'] == 'call_task' and task['task_type'] == 'no_response'
    assert task['report_id'] == report['id']
    assert task['parent_report']['filename'] == report['filename']
    current = rig.worker.view(report['id'])['rows'][0]['activity']
    assert current['latest_call']['patient_response'] == 'NO_RESPONSE'
    assert current['upcoming'][0]['batch_id'] == task['id']
    assert len(rig.sent) == 1  # Merely opening the appointment never calls.


def test_original_report_updates_to_latest_result_and_grouped_history_keeps_all_attempts(rig):
    report, row, task = callback_flow(rig)
    rig.client.post('/api/appointments/'+row['id']+'/followup',json={'note':'Earlier staff note','done':False},headers=rig.headers)
    cooldown(rig)
    start(rig, task)
    finish(rig, 1, '1')
    current = rig.worker.view(report['id'])
    assert current['rows'][0]['call']['patient_response'] == 'NO_RESPONSE'
    activity = current['rows'][0]['activity']
    assert activity['latest_call']['patient_response'] == 'CONFIRMED'
    assert activity['attempt_count'] == 2 and not activity['upcoming']
    assert current['counts']['followup'] == 0
    grouped = rig.client.get('/api/workflow/history?view=appointments&batch_id='+report['id']).json
    assert grouped['total'] == 1
    assert grouped['rows'][0]['call']['patient_response'] == 'CONFIRMED'
    assert len(grouped['rows'][0]['attempts']) == 2
    assert grouped['rows'][0]['attempts'][0]['followup_note'] == 'Earlier staff note'
    assert rig.client.get('/api/workflow/history?batch_id='+report['id']).json['total'] == 2
    assert rig.client.get('/api/workflow/history?view=appointments&attention=1').json['total'] == 0
    assert rig.client.get('/api/workflow/history/export?batch_id='+report['id']).status_code == 200


def test_patient_history_filter_and_grouped_pagination_use_appointment_identity(rig):
    with rig.worker.db() as conn:
        for index in range(55):
            for attempt in range(2):
                conn.execute("INSERT INTO calls(id,phone,created,status,mode,appointment_ref,result,token_hash,callbacks) VALUES(?,?,?,'terminated','appointment',?,'1','test',0)",
                    (f'call-{index}-{attempt}','+966500000104',index*2+attempt,f'appointment-{index}'))
    first=rig.client.get('/api/workflow/history?view=appointments').json
    second=rig.client.get('/api/workflow/history?view=appointments&offset=50').json
    assert first['total'] == second['total'] == 55
    assert len(first['rows']) == 50 and len(second['rows']) == 5
    assert len({row['appointment_id'] for row in first['rows']+second['rows']}) == 55
    scoped=rig.client.get('/api/workflow/history?appointment_id=appointment-3').json
    assert scoped['total'] == 2
    assert rig.client.get('/api/workflow/history?view=appointments&appointment_id=appointment-3').json['total'] == 1


def test_friday_reminder_stays_under_the_original_appointment(saturday_rig):
    rig=saturday_rig
    row=confirmed(rig, key=None)
    enabled(rig)
    pump(rig)
    overview=rig.client.get('/api/workflow').json
    assert len(overview['reports']) == 1
    task=next(item for item in overview['batches'] if item['kind']=='call_task')
    assert task['task_type'] == 'saturday_reminder'
    assert task['report_id'] == row['batch_id']
    current=rig.worker.view(row['batch_id'])['rows'][0]['activity']
    assert current['upcoming'][0]['retry_kind'] == 'saturday_reminder'
    assert current['upcoming'][0]['saturday_plan_id']
    assert current['reminders'] == []
    messages = rig.client.get('/api/whatsapp', query_string={'report': row['batch_id']}).json
    assert len(messages['reports']) == 1 and messages['reports'][0]['id'] == row['batch_id']
    assert [item['id'] for item in messages['reminders']] == [item['id'] for item in current['reminders']]
    assert current['latest_call']['patient_response'] == 'NO_RESPONSE'
    with rig.wa.db() as conn:
        before=[tuple(item) for item in conn.execute('SELECT * FROM calls')]
    rig.worker.view(task['id'])
    rig.client.get('/api/workflow/history?view=appointments')
    with rig.wa.db() as conn:
        assert [tuple(item) for item in conn.execute('SELECT * FROM calls')] == before
