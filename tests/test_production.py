"""Clinic rules with mocked providers and durable temporary databases."""
from datetime import datetime, timezone
from io import BytesIO
import json
import sqlite3
import time
import uuid

import pytest

from app import create_app as real_create_app
from helpers import login
from reminder_policy import due_at, expired
from test_importer import appointment
from test_workflow import rig as workflow_rig, upload, prepare, finish
from test_whatsapp import rig as whatsapp_rig, stamp, confirm, reminders, pilot, post, details


@pytest.mark.parametrize('appointment_day, sending_day', [
    ('2026-10-04', '2026-10-04'), ('2026-10-05', '2026-10-05'),
    ('2026-10-06', '2026-10-06'), ('2026-10-07', '2026-10-07'),
    ('2026-10-08', '2026-10-08'), ('2026-10-09', '2026-10-09'),
    ('2026-10-10', '2026-10-09'), ('2027-01-02', '2027-01-01'),
])
def test_noon_riyadh_and_exact_five_pm_boundary(appointment_day, sending_day):
    assert due_at(appointment_day) == datetime.fromisoformat(sending_day + 'T09:00').replace(tzinfo=timezone.utc).timestamp()
    assert not expired(appointment_day, stamp(sending_day, '16:59:59'))
    assert expired(appointment_day, stamp(sending_day, '17:00'))
    assert expired(appointment_day, stamp(sending_day, '23:59:59'))


@pytest.mark.parametrize('clock, count, state', [('11:59:59', 0, 'scheduled'), ('12:00', 1, 'accepted'), ('16:59:59', 1, 'accepted'), ('17:00', 0, 'expired'), ('18:00', 0, 'expired')])
@pytest.mark.parametrize('appointment_day', ['2026-10-02', '2026-10-03'])
def test_catch_up_window_and_cutoff(whatsapp_rig, clock, count, state, appointment_day):
    rig = whatsapp_rig
    pilot(rig)
    confirm(rig, appointment=details(date=appointment_day))
    rig.clock[0] = stamp(clock=clock)
    rig.wa.tick()
    assert len(rig.sent) == count
    assert reminders(rig)[0]['state'] == state


@pytest.mark.parametrize('appointment_day', ['2026-10-02', '2026-10-03'])
def test_cutoff_rechecked_after_provider_preflight(whatsapp_rig, appointment_day):
    rig = whatsapp_rig
    pilot(rig)
    confirm(rig, appointment=details(date=appointment_day))
    rig.clock[0] = stamp(clock='16:59:59')
    rig.provider['on_detail'] = lambda: rig.clock.__setitem__(0, stamp(clock='17:00'))
    rig.wa.tick()
    assert not rig.sent
    assert reminders(rig)[0]['state'] == 'expired'


def test_cutoff_preserves_accepted_uncertain_and_explicit_staff_tests(whatsapp_rig):
    rig = whatsapp_rig
    pilot(rig)
    confirm(rig)
    rig.clock[0] = stamp(clock='12:00')
    rig.wa.tick()
    row = reminders(rig)[0]
    rig.clock[0] = stamp(clock='18:00')
    rig.wa.tick()
    assert reminders(rig)[0]['state'] == 'accepted'
    with rig.wa.db() as conn:
        conn.execute("UPDATE whatsapp_reminders SET state='uncertain',message_id=NULL WHERE id=?", (row['id'],))
    rig.wa.tick()
    assert reminders(rig)[0]['state'] == 'uncertain'
    assert post(rig, '/' + row['id'] + '/retry', {'note': 'Checked no message', 'no_message_created': True}).status_code == 400
    assert reminders(rig)[0]['state'] == 'expired'
    count = len(rig.sent)
    assert post(rig, '/test', {'request_id': str(uuid.uuid4()), 'phone': '+966500000104', 'appointment': details()}).status_code == 202
    assert len(rig.sent) == count + 1


def test_same_day_confirmation_and_ineligible_source_never_enroll(whatsapp_rig):
    rig = whatsapp_rig
    rig.clock[0] = stamp('2026-10-01', '13:00')
    identifier, _, _ = confirm(rig, appointment=details(patient_name='Other patient'))
    row = reminders(rig)[0]
    with rig.wa.db() as conn:
        conn.execute("INSERT INTO batches(id,filename,created,target,report_dates,state) VALUES('excluded','test',0,'2026-10-02','[]','review')")
        conn.execute("INSERT INTO appointment_rows(id,batch_id,appointment_id,snapshot,reasons,call_id) VALUES('excluded','excluded',?,?,'[\"not_unconfirmed\"]',?)", (row['appointment_key'], json.dumps(details(patient_name='Other patient')), identifier))
        rig.wa.sync_confirmation(conn, identifier)
    assert reminders(rig)[0]['state'] == 'cancelled'
    rig.clock[0] = stamp(clock='09:00')
    confirm(rig)
    assert len(reminders(rig)) == 1


@pytest.mark.parametrize('appointment_day', ['2026-10-02', '2026-10-03'])
@pytest.mark.parametrize('state', ['scheduled', 'blocked'])
def test_restart_migrates_unsent_jobs_but_preserves_history(whatsapp_rig, appointment_day, state):
    rig = whatsapp_rig
    confirm(rig, appointment=details(date=appointment_day))
    row = reminders(rig)[0]
    legacy_due = stamp(appointment_day, '14:00')
    with rig.wa.db() as conn:
        conn.execute('UPDATE whatsapp_reminders SET due=?,state=? WHERE id=?', (legacy_due, state, row['id']))
    replacement = real_create_app(rig.folder, transport=rig.phone_post, whatsapp_transport=rig.transport, whatsapp_clock=lambda: rig.clock[0])
    with replacement.extensions['whatsapp'].db() as conn:
        assert conn.execute('SELECT due FROM whatsapp_reminders WHERE id=?', (row['id'],)).fetchone()[0] == stamp(clock='12:00')
        conn.execute("UPDATE whatsapp_reminders SET state='accepted',message_id='already-sent',due=? WHERE id=?", (legacy_due, row['id']))
    again = real_create_app(rig.folder, transport=rig.phone_post, whatsapp_transport=rig.transport, whatsapp_clock=lambda: rig.clock[0])
    with again.extensions['whatsapp'].db() as conn:
        saved = conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (row['id'],)).fetchone()
        assert saved['due'] == legacy_due and saved['message_id'] == 'already-sent'


def test_saturday_appointment_gets_friday_and_extra_saturday_reminders(whatsapp_rig):
    rig = whatsapp_rig
    pilot(rig)
    _, hook, event = confirm(rig, appointment=details(date='2026-10-03'))
    row = reminders(rig)[0]
    assert row['due'] == stamp('2026-10-02', '12:00')
    rig.wa.tick()  # Thursday's confirmation must wait for Friday.
    assert not rig.sent
    rig.clock[0] = stamp('2026-10-02', '12:00')
    rig.wa.tick()
    assert len(rig.sent) == 1
    assert rig.sent[0]['params']['BODY_{{2}}'] == '03/10/2026'
    assert reminders(rig)[0]['appointment']['date'] == '2026-10-03'
    rig.client.post(hook, data=event)
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    assert len(rig.sent) == 2 and reminders(rig)[0]['state'] == 'accepted'
    assert rig.sent[0] == rig.sent[1]
    assert len(rig.calls) == 1


@pytest.mark.parametrize('when', [stamp('2026-10-02', '17:00'), stamp('2026-10-03', '12:00')])
def test_saturday_reminder_cannot_send_retry_or_enroll_after_friday_cutoff(whatsapp_rig, when):
    rig = whatsapp_rig
    pilot(rig)
    identifier, _, _ = confirm(rig, appointment=details(date='2026-10-03'))
    row = reminders(rig)[0]
    rig.clock[0] = when
    rig.wa.tick()
    expected_sends = int(when == stamp('2026-10-03', '12:00'))
    assert len(rig.sent) == expected_sends and reminders(rig)[0]['state'] == 'expired'
    with rig.wa.db() as conn:
        conn.execute("UPDATE whatsapp_reminders SET state='blocked' WHERE id=?", (row['id'],))
    assert post(rig, '/' + row['id'] + '/retry', {'note': 'Checked no message'}).status_code == 400
    with rig.wa.db() as conn:
        conn.execute('DELETE FROM whatsapp_reminders WHERE id=?', (row['id'],))
    assert rig.client.get('/api/whatsapp/enrollment').json['appointments'] == []
    assert post(rig, '/enrollment', {'call_ids': [identifier]}).status_code == 400
    assert len(rig.sent) == expected_sends


@pytest.mark.parametrize('confirmation_day, count', [('2026-10-02', 1), ('2026-10-03', 0)])
def test_saturday_eligibility_uses_actual_appointment_day(whatsapp_rig, confirmation_day, count):
    rig = whatsapp_rig
    pilot(rig)
    rig.clock[0] = stamp(confirmation_day, '13:00')
    confirm(rig, appointment=details(date='2026-10-03'))
    rig.wa.tick()
    assert len(reminders(rig)) == count and len(rig.sent) == count


def test_pilot_guards_manual_calls_whatsapp_and_changed_allowlist(whatsapp_rig):
    rig = whatsapp_rig
    assert rig.client.post('/api/operator/settings', json={'mode': 'pilot', 'phones': ['+966500000104']}, headers=rig.headers).status_code == 200
    result = rig.client.post('/api/calls', json={'phone': '+966500000101', 'request_id': str(uuid.uuid4())}, headers=rig.headers)
    assert result.json['error'] == 'pilot_number_required' and not rig.calls
    assert post(rig, '/test', {'request_id': str(uuid.uuid4()), 'phone': '+966500000101', 'appointment': details()}).status_code == 202
    assert not rig.sent
    pilot(rig)  # Approved staff number can still complete the template pilot.
    rig.client.post('/api/operator/settings', json={'mode': 'live', 'phones': [], 'reviewed': True}, headers=rig.headers)
    confirm(rig)
    rig.client.post('/api/operator/settings', json={'mode': 'pilot', 'phones': ['+966500000104']}, headers=rig.headers)
    rig.clock[0] = stamp(clock='12:00')
    rig.wa.tick()
    assert not rig.sent and reminders(rig)[0]['state'] == 'blocked'


def test_approved_calls_wait_for_one_pm_and_signout_keeps_queue(workflow_rig, monkeypatch):
    rig = workflow_rig
    clock = [stamp('2026-10-07', '12:59')]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    rig.headers = login(rig.client)
    batch = prepare(rig, upload(rig))
    response = rig.client.post('/api/batches/' + batch['id'] + '/start', json={'revision': batch['revision'], 'reviewed': True}, headers=rig.headers)
    assert response.status_code == 202
    assert rig.worker.view(batch['id'])['waiting_for_start']
    rig.worker.tick()
    assert not rig.sent
    assert rig.client.post('/api/auth/logout', json={}, headers=rig.headers).status_code == 200
    clock[0] = stamp('2026-10-07', '13:00')
    rig.worker.tick()
    assert len(rig.sent) == 1
    with sqlite3.connect(rig.folder / 'calls.sqlite3') as conn:
        assert conn.execute('SELECT approved_by FROM calls').fetchone()[0]


@pytest.mark.parametrize('clock, mode', [('15:20', 'afternoon'), ('11:00', 'now')])
def test_late_start_and_explicit_early_start(workflow_rig, monkeypatch, clock, mode):
    rig = workflow_rig
    monkeypatch.setattr(time, 'time', lambda: stamp('2026-10-07', clock))
    rig.headers = login(rig.client)
    batch = prepare(rig, upload(rig))
    response = rig.client.post('/api/batches/' + batch['id'] + '/start', json={'revision': batch['revision'], 'reviewed': True, 'start_mode': mode}, headers=rig.headers)
    assert response.status_code == 202
    rig.worker.tick()
    assert len(rig.sent) == 1


def test_pilot_batch_cap_and_pause_cancel_pending_start(workflow_rig, monkeypatch):
    rig = workflow_rig
    monkeypatch.setattr(time, 'time', lambda: stamp('2026-10-07', '13:00'))
    rig.headers = login(rig.client)
    rig.client.post('/api/operator/settings', json={'mode': 'pilot', 'phones': ['+966500000101']}, headers=rig.headers)
    batch = prepare(rig, upload(rig, [appointment('P' + str(i)) for i in range(6)]))
    result = rig.client.post('/api/batches/' + batch['id'] + '/start', json={'revision': batch['revision'], 'reviewed': True}, headers=rig.headers)
    assert result.json['error'] == 'pilot_batch_limit' and not rig.sent
    batch = prepare(rig, upload(rig))
    assert rig.client.post('/api/batches/' + batch['id'] + '/start', json={'revision': batch['revision'], 'reviewed': True}, headers=rig.headers).status_code == 202
    assert rig.client.post('/api/batches/' + batch['id'] + '/pause', json={}, headers=rig.headers).status_code == 200
    monkeypatch.setattr(time, 'time', lambda: stamp('2026-10-07', '15:00'))
    rig.worker.tick()
    assert not rig.sent


def test_attention_filter_and_export_keep_scope(workflow_rig):
    rig = workflow_rig
    batch = prepare(rig, upload(rig))
    from test_workflow import start
    start(rig, batch)
    finish(rig, key='3')
    response = rig.client.get('/api/workflow/history?attention=1')
    assert response.json['total'] == 1
    assert rig.client.get('/api/workflow/history/export?attention=1').status_code == 200
    row = response.json['rows'][0]
    assert rig.client.post('/api/appointments/' + row['id'] + '/followup', json={'note': 'Contacted patient', 'done': True}, headers=rig.headers).status_code == 200
    assert rig.client.get('/api/workflow/history?attention=1').json['total'] == 0
    assert rig.client.get('/api/workflow/history').json['total'] == 1


def test_future_calling_date_is_explicit_and_survives_as_paused_schedule(workflow_rig, monkeypatch):
    rig = workflow_rig
    monkeypatch.setattr(time, 'time', lambda: stamp('2026-10-07', '13:00'))
    rig.headers = login(rig.client)
    batch = prepare(rig, upload(rig))
    path = '/api/batches/' + batch['id'] + '/start'
    base = {'revision': batch['revision'], 'reviewed': True}
    assert rig.client.post(path, json={**base, 'calling_date': '2026-10-06'}, headers=rig.headers).status_code == 400
    assert rig.client.post(path, json={**base, 'calling_date': '2026-10-08', 'start_mode': 'now'}, headers=rig.headers).status_code == 400
    assert rig.client.post(path, json={**base, 'calling_date': '2026-10-08'}, headers=rig.headers).status_code == 202
    rig.worker.tick()
    assert not rig.sent
    replacement = real_create_app(rig.folder, transport=lambda *a, **k: pytest.fail('Restart requires staff review'))
    saved = replacement.extensions['workflow'].view(batch['id'])
    assert saved['state'] == 'paused' and saved['start_after'] == stamp('2026-10-08', '13:00')


def test_network_offline_at_noon_catches_up_without_consuming_send_attempts(whatsapp_rig):
    import requests
    rig = whatsapp_rig
    pilot(rig)
    confirm(rig)
    rig.clock[0] = stamp(clock='12:00')
    rig.provider['detail_error'] = requests.ConnectionError('offline')
    for _ in range(4):
        rig.wa.tick()
        rig.clock[0] += 60
    assert not rig.sent
    row = reminders(rig)[0]
    assert row['state'] == 'scheduled' and row['attempts'] == 0
    rig.provider['detail_error'] = None
    rig.wa.tick()
    assert len(rig.sent) == 1 and reminders(rig)[0]['attempts'] == 1


def test_persistent_network_outage_expires_at_cutoff(whatsapp_rig):
    import requests
    rig = whatsapp_rig
    pilot(rig)
    confirm(rig)
    rig.provider['detail_error'] = requests.Timeout('offline')
    rig.clock[0] = stamp(clock='16:59')
    rig.wa.tick()
    rig.clock[0] = stamp(clock='17:00')
    rig.provider['detail_error'] = None
    rig.wa.tick()
    assert not rig.sent and reminders(rig)[0]['state'] == 'expired'
