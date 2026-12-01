"""Friday call scheduling uses mocked Maqsam, Karzoun, and speech providers."""
from datetime import datetime, timedelta
import json
import subprocess

import imageio_ffmpeg
import pytest

from appointments import RIYADH
from helpers import create_app, login, PASSWORD
from test_importer import appointment
from test_whatsapp import rig as whatsapp_rig, pilot, stamp
from test_workflow import upload, prepare, start, finish
from test_retries import no_response, retry
from test_retry_scheduler import begin
from test_staff_confirmation import schedule
from test_confirmed_whatsapp import upload as confirmed_upload, send as confirmed_send


@pytest.fixture
def rig(whatsapp_rig, tmp_path):
    rig = whatsapp_rig
    pilot(rig)
    rig.wa_sent, rig.sent = rig.sent, rig.calls
    rig.spoken = []
    rig.worker = rig.app.extensions['workflow']
    rig.scheduler = rig.app.extensions['saturday_calls']
    rig.worker.tomorrow = lambda: (datetime.fromtimestamp(rig.clock[0], RIYADH).date() + timedelta(days=1)).isoformat()
    sample = tmp_path / 'sample.mp3'
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-loglevel', 'error', '-f',
                    'lavfi', '-i', 'anullsrc=r=24000:cl=mono', '-t', '0.2', str(sample)], check=True)
    def speech(text, voice, rate, destination):
        rig.spoken.append(text)
        destination.write_bytes(sample.read_bytes())
    rig.worker.synthesize = speech
    return rig


def enabled(rig, value=True):
    result = rig.client.post('/api/saturday-calls/settings', json={'enabled': value}, headers=rig.headers)
    assert result.status_code == 200, result.json
    return result.json['saturday_calls']


def plans(rig):
    return rig.client.get('/api/whatsapp').json['saturday_calls']['plans']


def test_friday_list_search_filters_and_paging_cover_more_than_100_plans(whatsapp_rig):
    rig = whatsapp_rig
    with rig.wa.db() as conn:
        for index in range(130):
            snapshot = json.dumps({'patient_name': f'Patient {index}', 'doctor': 'Doctor A',
                'date': '2026-10-03', 'time': '12:00', 'phone': '+966500000104', 'language': 'en'})
            conn.execute('''INSERT INTO saturday_call_plans
                (id,appointment_key,snapshot,due,state,batch_id,row_id,created,updated)
                VALUES (?,?,?,?,?,?,?,?,?)''', (f'plan-{index}', f'appointment-{index}', snapshot,
                stamp('2026-10-02', '14:00'), ('scheduled', 'cancelled', 'blocked')[index % 3],
                'batch', 'row', index, index))
    pages = [rig.client.get('/api/whatsapp', query_string={'friday_limit': 10, 'friday_offset': n}).json['saturday_calls']
             for n in range(0, 130, 10)]
    assert len({plan['id'] for page in pages for plan in page['plans']}) == 130
    assert pages[0]['counts'] == {'all': 130, 'upcoming': 44, 'finished': 43, 'attention': 43}
    for group in ('upcoming', 'finished', 'attention'):
        page = rig.client.get('/api/whatsapp', query_string={'friday_limit': 10, 'friday_group': group}).json['saturday_calls']
        assert page['total'] == pages[0]['counts'][group] and len(page['plans']) == 10
    found = rig.client.get('/api/whatsapp', query_string={'friday_search': 'Patient 129', 'friday_offset': 120, 'friday_limit': 10}).json['saturday_calls']
    assert found['total'] == 1 and found['offset'] == 0 and found['plans'][0]['id'] == 'plan-129'
    literal = rig.client.get('/api/whatsapp', query_string={'friday_search': '%'}).json['saturday_calls']
    assert literal['total'] == 0
    assert not rig.sent and not rig.calls


def test_friday_dates_filter_riyadh_call_day_before_counts_search_and_paging(whatsapp_rig):
    rig = whatsapp_rig
    entries = [('before', '2026-10-01', '23:59:59', 'scheduled'),
               ('start', '2026-10-02', '00:00', 'cancelled'),
               ('end', '2026-10-02', '23:59:59', 'blocked'),
               ('after', '2026-10-03', '00:00', 'scheduled'),
               ('next-friday', '2026-10-09', '14:00', 'scheduled')]
    entries += [(f'inside-{index}', '2026-10-02', '14:00', 'scheduled') for index in range(10)]
    with rig.wa.db() as conn:
        for identifier, day, clock, state in entries:
            snapshot = json.dumps({'patient_name': 'Patient ' + identifier, 'doctor': 'Doctor A',
                'date': '2026-10-03', 'time': '12:00', 'phone': '+966500000104', 'language': 'en'})
            conn.execute('''INSERT INTO saturday_call_plans
                (id,appointment_key,snapshot,due,state,batch_id,row_id,created,updated)
                VALUES (?,?,?,?,?,'batch','row',1,1)''', (identifier,identifier,snapshot,stamp(day,clock),state))
    filters = {'friday_date_from':'2026-10-02', 'friday_date_to':'2026-10-02', 'friday_limit':5}
    pages = [rig.client.get('/api/whatsapp', query_string={**filters, 'friday_offset':offset}).json['saturday_calls']
             for offset in (0,5,10)]
    assert pages[0]['counts'] == {'all':12, 'upcoming':10, 'finished':1, 'attention':1}
    assert {p['id'] for page in pages for p in page['plans']} == {'start','end', *(f'inside-{i}' for i in range(10))}
    filtered = rig.client.get('/api/whatsapp', query_string={**filters, 'friday_search':'Patient end',
        'friday_group':'attention', 'friday_offset':100}).json['saturday_calls']
    assert filtered['total'] == 1 and filtered['offset'] == 0 and filtered['plans'][0]['id'] == 'end'
    assert rig.client.get('/api/whatsapp', query_string={'friday_date_to':'2026-10-02'}).json['saturday_calls']['total'] == 13
    assert rig.client.get('/api/whatsapp', query_string={'friday_date_from':'2026-10-02'}).json['saturday_calls']['total'] == 14
    assert rig.client.get('/api/whatsapp', query_string={'friday_date_from':'2026-10-02', 'friday_date_to':'2026-10-09'}).json['saturday_calls']['total'] == 14
    assert rig.client.get('/api/whatsapp', query_string={'friday_date_from':'2026-10-10'}).json['saturday_calls']['total'] == 0
    assert rig.client.get('/api/whatsapp').json['saturday_calls']['total'] == 15
    assert not rig.sent and not rig.calls


@pytest.mark.parametrize('start,end', [('2026-02-30',''), ('','bad-date'), ('20261002',''), ('2026-10-09','2026-10-02')])
def test_invalid_friday_date_ranges_are_rejected_by_list_and_export(whatsapp_rig, start, end):
    rig = whatsapp_rig
    listing = rig.client.get('/api/whatsapp', query_string={'friday_date_from':start, 'friday_date_to':end})
    export = rig.client.get('/api/saturday-calls/export', query_string={'date_from':start, 'date_to':end})
    assert listing.status_code == export.status_code == 400
    assert listing.json['error'] == export.json['error']
    assert not rig.sent and not rig.calls


@pytest.mark.parametrize('result,done,group', [('1', 0, 'finished'), ('2', 0, 'attention'), ('3', 0, 'attention'), ('', 0, 'attention'), ('', 1, 'finished'), ('2', 1, 'finished')])
def test_completed_friday_call_filter_uses_the_patient_response(rig, result, done, group):
    row = unanswered(rig)
    enabled(rig)
    plan = plans(rig)[0]
    # Add a separate completed call without contacting the provider.
    with rig.wa.db() as conn:
        conn.execute("INSERT INTO calls (id,phone,created,status,token_hash,callbacks,mode,result) VALUES ('friday-outcome','+966500000104',1,'terminated','test',0,'appointment',?)", (result,))
        conn.execute('UPDATE saturday_call_plans SET state=? WHERE id=?', ('complete', plan['id']))
        conn.execute('UPDATE appointment_rows SET call_id=?,followup_done=? WHERE id=?', ('friday-outcome', done, plan['row_id']))
    page = rig.client.get('/api/whatsapp', query_string={'friday_group': group}).json['saturday_calls']
    assert page['total'] == 1 and page['plans'][0]['result'] == result
    assert page['plans'][0]['can_cancel'] is False
    assert page['plans'][0]['followup_done'] == done


def pump(rig):
    for _ in range(16):
        rig.worker.tick()


def confirmed(rig, day='2026-10-03', key='1'):
    batch = prepare(rig, upload(rig, [appointment('', Date=datetime.fromisoformat(day))]))
    start(rig, batch)
    if key:
        finish(rig, key=key)
    else:
        no_response(rig)
    rig.worker.tick()
    return rig.worker.view(batch['id'])['rows'][0]


def unanswered(rig, day='2026-10-03'):
    return confirmed(rig, day, key=None)


def test_unanswered_saturday_gets_one_friday_two_pm_call_with_correct_recording(rig):
    row = unanswered(rig)
    assert not plans(rig)  # A new installation needs the administrator's rule approval.
    enabled(rig)
    pump(rig)
    plan = plans(rig)[0]
    assert plan['due'] == stamp('2026-10-02', '14:00')
    assert plan['state'] == 'scheduled' and len(rig.sent) == 1
    assert 'غداً، يوم السبت' in rig.worker.view(plan['batch_id'])['rows'][0]['script']
    assert any('غداً، يوم السبت' in text for text in rig.spoken)
    rig.clock[0] = stamp('2026-10-02', '12:00')
    rig.wa.tick()
    rig.worker.tick()
    assert not rig.wa_sent and len(rig.sent) == 1
    rig.clock[0] = stamp('2026-10-02', '13:59')
    rig.worker.tick()
    assert len(rig.sent) == 1
    rig.clock[0] = stamp('2026-10-02', '14:00')
    pump(rig)
    assert len(rig.sent) == 2 and not rig.wa_sent
    assert rig.sent[-1]['MaxTrials'] == '0'
    no_response(rig, 1)
    rig.clock[0] += 3601
    pump(rig)
    assert len(rig.sent) == 2 and plans(rig)[0]['state'] == 'complete'
    assert rig.client.get('/api/workflow').json['retry_plans'] == []
    assert rig.client.get('/api/workflow/history').json['total'] == 2
    assert len(plans(rig)) == 1
    assert plans(rig)[0]['appointment_key'] == row['appointment_id']
    assert not rig.wa_sent


def test_manually_scheduling_a_message_does_not_count_as_patient_confirmation(rig):
    row = unanswered(rig)
    with rig.wa.db() as conn:
        snapshot = conn.execute('SELECT snapshot FROM appointment_rows WHERE id=?', (row['id'],)).fetchone()[0]
        conn.execute('''INSERT INTO whatsapp_reminders
            (id,appointment_key,snapshot,due,created,updated,entry_source)
            VALUES('staff-scheduled',?,?,?,?,?,'manual')''',
            (row['appointment_id'], snapshot, stamp('2026-10-02','12:00'), rig.clock[0], rig.clock[0]))
    enabled(rig)
    assert len(plans(rig)) == 1


def test_manual_confirmation_cancels_friday_call_and_keeps_whatsapp_time_override(rig):
    row = confirmed(rig, key=None)
    enabled(rig)
    pump(rig)
    assert plans(rig)[0]['state'] == 'scheduled'
    response, _ = schedule(rig, row)
    assert response.status_code == 201, response.json
    with rig.wa.db() as conn:
        record = conn.execute("SELECT * FROM whatsapp_reminders WHERE purpose='reminder'").fetchone()
        details = json.loads(record['snapshot'])
        details['message_time'] = '15:30'
        conn.execute('UPDATE whatsapp_reminders SET snapshot=? WHERE id=?', (json.dumps(details), record['id']))
    pump(rig)
    assert plans(rig)[0]['state'] == 'cancelled'
    rig.clock[0] = stamp('2026-10-02', '14:00')
    pump(rig)
    assert len(rig.sent) == 1
    with rig.wa.db() as conn:
        saved = conn.execute('SELECT snapshot FROM whatsapp_reminders WHERE id=?', (record['id'],)).fetchone()
        assert json.loads(saved['snapshot'])['message_time'] == '15:30'
    rig.wa.tick()
    assert len(rig.wa_sent) == 1


@pytest.mark.parametrize('day,key', [('2026-10-02',None), ('2026-10-03','1'), ('2026-10-03','2'), ('2026-10-03','3')])
def test_other_days_and_answered_saturday_appointments_get_no_friday_call(rig, day, key):
    enabled(rig)
    confirmed(rig, day, key)
    pump(rig)
    assert plans(rig) == []
    assert len(rig.sent) == 1


def test_confirmed_reports_never_schedule_friday_calls(rig):
    enabled(rig)
    batch = confirmed_upload(rig, [appointment('', Date=datetime(2026,10,3), Statu='Confirmed')])
    rig.worker.tick()
    assert plans(rig) == []
    assert confirmed_send(rig, batch).status_code == 202
    pump(rig)
    assert not plans(rig) and not rig.sent
    unanswered(rig)
    pump(rig)
    assert not plans(rig)
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    assert not plans(rig) and len(rig.sent) == 1
    rig.wa.tick()
    assert len(rig.wa_sent) == 1


def test_importing_or_preparing_a_report_does_not_authorize_friday_calls(rig):
    enabled(rig)
    prepare(rig, upload(rig, [appointment('', Date=datetime(2026,10,3))]))
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    assert not plans(rig) and not rig.sent


def test_confirmed_report_import_cancels_an_unanswered_friday_plan_before_enqueue(rig):
    unanswered(rig)
    enabled(rig)
    pump(rig)
    confirmed_upload(rig, [appointment('', Date=datetime(2026,10,3), Statu='Confirmed')])
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    assert plans(rig)[0]['state'] == 'cancelled' and len(rig.sent) == 1
    with rig.wa.db() as conn:
        assert conn.execute("SELECT count(*) FROM whatsapp_reminders WHERE purpose='confirmed'").fetchone()[0] == 0


def test_same_report_reimport_preserves_unanswered_friday_plan_without_duplicates(rig):
    unanswered(rig)
    enabled(rig)
    pump(rig)
    identifier = plans(rig)[0]['id']
    repeated = upload(rig, [appointment('', Date=datetime(2026,10,3))])
    assert repeated['rows'][0]['reasons'] == ['already_submitted']
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    assert len(plans(rig)) == 1 and plans(rig)[0]['id'] == identifier
    assert len(rig.sent) == 2


def test_confirmation_on_friday_followup_gets_friday_and_saturday_whatsapp(rig):
    row = unanswered(rig)
    enabled(rig)
    pump(rig)
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    finish(rig, 1, key='1')
    pump(rig)
    rig.wa.tick()
    assert len(rig.sent) == 2 and len(rig.wa_sent) == 1
    assert plans(rig)[0]['state'] == 'complete'
    messages = rig.client.get('/api/whatsapp', query_string={'report': row['batch_id']}).json
    assert messages['total'] == 1 and messages['reminders'][0]['appointment_key'] == row['appointment_id']
    rig.clock[0] = stamp('2026-10-02', '17:00')
    rig.wa.tick()
    messages = rig.client.get('/api/whatsapp', query_string={'report': row['batch_id']}).json
    assert messages['total'] == 2 and len(rig.wa_sent) == 1
    assert {message['purpose'] for message in messages['reminders']} == {'reminder', 'saturday_reminder'}
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    rig.wa.tick()
    assert len(rig.sent) == 2 and len(rig.wa_sent) == 2
    assert rig.wa_sent[0] == rig.wa_sent[1]


@pytest.mark.parametrize('completed_retries', [0, 3])
def test_friday_call_replaces_remaining_hourly_retries_and_also_runs_after_exhaustion(rig, completed_retries, monkeypatch):
    # This compatibility test covers the retained hourly scheduler when explicitly enabled.
    monkeypatch.setattr(rig.worker.scheduler, 'enabled', True)
    rig.clock[0] = stamp('2026-10-02', '09:00' if completed_retries else '13:30')
    batch = prepare(rig, upload(rig, [appointment('', Date=datetime(2026,10,3))]))
    begin(rig, batch, count=3)
    no_response(rig)
    enabled(rig)
    pump(rig)
    for index in range(completed_retries):
        rig.clock[0] += 3600
        pump(rig)
        assert len(rig.sent) == index + 2
        no_response(rig, index + 1)
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    assert len(rig.sent) == completed_retries + 2
    assert plans(rig)[0]['call_id']
    no_response(rig, completed_retries + 1)
    rig.clock[0] = stamp('2026-10-02','16:00')
    pump(rig)
    assert len(rig.sent) == completed_retries + 2
    assert not rig.client.get('/api/workflow').json['retry_plans']


def test_friday_call_waits_for_an_active_callback_then_resumes(rig):
    row = unanswered(rig)
    enabled(rig)
    pump(rig)
    rig.clock[0] = stamp('2026-10-02','13:59')
    callback = retry(rig, row)
    assert callback.status_code == 201, callback.json
    start(rig, prepare(rig, callback.json['batch']))
    assert len(rig.sent) == 2
    rig.client.post('/api/workflow/calling',json={'max_active_calls':0},headers=rig.headers)
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    assert len(rig.sent) == 2
    no_response(rig, 1)
    pump(rig)
    assert len(rig.sent) == 3 and plans(rig)[0]['call_id']


@pytest.mark.parametrize('state', ['scheduled','complete'])
def test_old_confirmed_policy_cancels_only_unsent_calls_and_preserves_history(rig, state):
    row = confirmed(rig)
    with rig.wa.db() as conn:
        details = json.loads(conn.execute('SELECT snapshot FROM appointment_rows WHERE id=?', (row['id'],)).fetchone()[0])
        details = {field: details[field] for field in ('patient_name','doctor','date','time','phone','language')}
        details.update(appointment_id=row['appointment_id'], call_reference_date='2026-10-02')
        # Recreate a plan saved by the old confirmed-patient policy.
        rig.scheduler.create(conn, row['appointment_id'], details)
        plan = conn.execute('SELECT * FROM saturday_call_plans').fetchone()
        conn.execute('UPDATE saturday_call_plans SET state=? WHERE id=?', (state, plan['id']))
        if state == 'complete':
            conn.execute("INSERT INTO calls(id,phone,created,status,mode,appointment_ref,result,token_hash,callbacks) VALUES('old-friday',?,?,'terminated','appointment',?,'1','test',1)",
                         (row['phone'],rig.clock[0],row['appointment_id']))
            conn.execute("UPDATE appointment_rows SET call_id='old-friday' WHERE id=?", (plan['row_id'],))
            conn.execute("UPDATE batches SET state='complete' WHERE id=?", (plan['batch_id'],))
    enabled(rig)
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    assert plans(rig)[0]['state'] == ('cancelled' if state == 'scheduled' else 'complete')
    assert len(rig.sent) == 1
    rig.wa.tick()
    assert len(rig.wa_sent) == 1


@pytest.mark.parametrize('clock,state,total', [('16:59','scheduled',2),('17:00','expired',1)])
def test_delayed_friday_calls_only_catch_up_before_five(rig, clock, state, total):
    unanswered(rig)
    enabled(rig)
    pump(rig)
    rig.clock[0] = stamp('2026-10-02', clock)
    pump(rig)
    assert len(rig.sent) == total
    assert plans(rig)[0]['state'] == ('calling' if total == 2 else state)


def test_enabling_after_friday_cutoff_never_creates_late_calls(rig):
    unanswered(rig)
    rig.clock[0] = stamp('2026-10-03','10:00')
    enabled(rig)
    pump(rig)
    assert not plans(rig) and len(rig.sent) == 1


def test_cancel_extra_call_is_durable_and_leaves_message_unchanged(rig):
    unanswered(rig)
    enabled(rig)
    plan = plans(rig)[0]
    with rig.wa.db() as conn:
        before = [tuple(row) for row in conn.execute('SELECT * FROM whatsapp_reminders')]
    response = rig.client.post('/api/saturday-calls/' + plan['id'] + '/cancel', json={}, headers=rig.headers)
    assert response.status_code == 200
    enabled(rig, False)
    enabled(rig)
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    assert plans(rig)[0]['state'] == 'cancelled' and len(rig.sent) == 1
    with rig.wa.db() as conn:
        assert [tuple(row) for row in conn.execute('SELECT * FROM whatsapp_reminders')] == before


def test_switch_pauses_and_resumes_and_new_import_preserves_friday_queue(rig):
    unanswered(rig)
    enabled(rig)
    pump(rig)
    plan = plans(rig)[0]
    upload(rig, [appointment('NEXT', Date=datetime(2026,10,4))])
    assert rig.worker.view(plan['batch_id'])['state'] == 'running'
    enabled(rig, False)
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    assert len(rig.sent) == 1 and plans(rig)[0]['state'] == 'paused'
    enabled(rig)
    pump(rig)
    assert len(rig.sent) == 2


@pytest.mark.parametrize('change', ['1','2','3','followup_done','details','confirmed_report','cancelled_report'])
def test_response_and_appointment_changes_rechecked_before_dispatch(rig, change):
    row = unanswered(rig)
    enabled(rig)
    pump(rig)
    if change in ('1','2','3'):
        finish(rig, key=change)  # A late response to the original call.
    elif change in ('confirmed_report','cancelled_report'):
        upload(rig, [appointment('', Date=datetime(2026,10,3), Statu='Confirmed' if change == 'confirmed_report' else 'Cancelled')])
    else:
        with rig.wa.db() as conn:
            if change == 'followup_done':
                conn.execute('UPDATE appointment_rows SET followup_done=1 WHERE id=?', (row['id'],))
            else:
                record = conn.execute('SELECT snapshot FROM appointment_rows WHERE id=?', (row['id'],)).fetchone()
                details = json.loads(record['snapshot'])
                details['time'] = '16:00'
                conn.execute('UPDATE appointment_rows SET snapshot=? WHERE id=?',(json.dumps(details),row['id']))
    rig.clock[0] = stamp('2026-10-02','14:00')
    # Recheck directly at dispatch, without relying on a prior scheduler tick.
    rig.worker.dispatch_one()
    assert len(rig.sent) == 1
    pump(rig)
    assert len(rig.sent) == 1
    assert plans(rig)[0]['state'] == ('blocked' if change == 'details' else 'cancelled')


def test_restart_resumes_unsent_call_but_never_repeats_a_reserved_attempt(rig):
    unanswered(rig)
    enabled(rig)
    pump(rig)
    original = plans(rig)[0]
    def restart():
        app = create_app(rig.folder, transport=rig.phone_post, whatsapp_transport=rig.transport,
            whatsapp_clock=lambda: rig.clock[0], speech_generator=rig.worker.synthesize,
            tomorrow_provider=rig.worker.tomorrow)
        rig.app, rig.worker = app, app.extensions['workflow']
        rig.client = app.test_client()
        rig.headers = {'X-CSRF-Token':rig.client.get('/api/state').json['csrf']}
    restart()
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    assert len(rig.sent) == 2 and plans(rig)[0]['id'] == original['id']
    with rig.wa.db() as conn:
        conn.execute("UPDATE calls SET status='submitting' WHERE id=?", (plans(rig)[0]['call_id'],))
    restart()
    pump(rig)
    assert len(rig.sent) == 2 and plans(rig)[0]['state'] == 'uncertain'
    finish(rig, 1)
    pump(rig)
    assert plans(rig)[0]['state'] == 'complete' and len(rig.sent) == 2


def test_staff_callback_on_saturday_does_not_reuse_fridays_tomorrow_recording(rig):
    unanswered(rig)
    enabled(rig)
    pump(rig)
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    finish(rig, 1)
    rig.worker.tick()
    plan = plans(rig)[0]
    rig.clock[0] = stamp('2026-10-03','09:00')
    response = rig.client.post('/api/appointments/'+plan['row_id']+'/retry',json={
        'kind':'admin','previous_call_id':plan['call_id'],'reason':'Patient requested a call today'},headers=rig.headers)
    assert response.status_code == 201, response.json
    draft = response.json['batch']['rows'][0]
    assert 'اليوم، يوم السبت' in draft['script']
    assert draft['audio_state'] == 'not_prepared'
    assert len(rig.sent) == 2


@pytest.mark.parametrize('failure', ['audio','pilot','connection'])
def test_existing_call_safeguards_block_friday_call(rig, failure):
    unanswered(rig)
    if failure == 'audio':
        rig.worker.synthesize = lambda *args: (_ for _ in ()).throw(ValueError('test speech failure'))
    elif failure == 'pilot':
        response = rig.client.post('/api/operator/settings', json={'mode':'pilot','phones':['+966500000104'],'reviewed':True},headers=rig.headers)
        assert response.status_code == 200, response.json
    else:
        rig.worker.credentials['secret'] = ''
    enabled(rig)
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    assert len(rig.sent) == 1 and plans(rig)[0]['state'] == 'blocked'


def test_future_batch_does_not_starve_due_friday_call(rig):
    unanswered(rig)
    with rig.wa.db() as conn:
        conn.execute("INSERT INTO batches(id,filename,created,target,report_dates,state,start_after) VALUES('future','future',0,'2026-10-03','[]','running',?)",
                     (stamp('2026-10-03','14:00'),))
    enabled(rig)
    pump(rig)
    rig.clock[0] = stamp('2026-10-02','14:00')
    pump(rig)
    assert len(rig.sent) == 2


@pytest.mark.parametrize('limit,total', [(0,4),(1,3)])
def test_friday_batches_respect_the_selected_simultaneous_call_limit(rig, limit, total):
    batch = prepare(rig, upload(rig, [appointment('',Date=datetime(2026,10,3)),
        appointment('',Patient='Other Patient',Mobile='0550000102',Date=datetime(2026,10,3))]))
    start(rig, batch)
    no_response(rig)
    rig.worker.tick()
    no_response(rig, 1)
    rig.worker.tick()
    assert len(rig.sent) == 2
    enabled(rig)
    pump(rig)
    rig.client.post('/api/workflow/calling',json={'max_active_calls':limit},headers=rig.headers)
    rig.clock[0] = stamp('2026-10-02','14:00')
    rig.worker.tick()
    assert len(rig.sent) == total
    if limit == 1:
        finish(rig, 2)
        rig.worker.tick()
        assert len(rig.sent) == 4


def test_staff_can_cancel_but_cannot_enable_the_rule(rig):
    unanswered(rig)
    enabled(rig)
    identifier = plans(rig)[0]['id']
    result = rig.client.post('/api/users',json={'username':'reception','display_name':'Reception','password':PASSWORD,'role':'staff'},headers=rig.headers)
    assert result.status_code == 201, result.json
    with rig.wa.db() as conn:
        conn.execute("UPDATE operator_users SET must_change=0 WHERE username='reception'")
    headers = login(rig.client, 'reception')
    assert rig.client.post('/api/saturday-calls/settings',json={'enabled':False},headers=headers).status_code == 403
    assert rig.client.post('/api/saturday-calls/'+identifier+'/cancel',json={},headers=headers).status_code == 200
