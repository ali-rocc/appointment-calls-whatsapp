from datetime import datetime
import time

import pytest

from appointments import RIYADH
from helpers import create_app, login, PASSWORD
from test_workflow import rig, upload, prepare


def stamp(day, clock):
    return datetime.fromisoformat(day + 'T' + clock).replace(tzinfo=RIYADH).timestamp()


@pytest.fixture
def schedule(rig, monkeypatch):
    clock = [stamp('2026-10-07', '10:00')]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    rig.headers = login(rig.client)
    response = rig.client.post('/api/users', json={'username': 'reception', 'display_name': 'Reception',
        'password': PASSWORD, 'role': 'staff'}, headers=rig.headers)
    assert response.status_code == 201
    with rig.worker.db() as conn:
        conn.execute("UPDATE operator_users SET must_change=0 WHERE username='reception'")
    staff = rig.app.test_client()
    rig.staff_headers = login(staff, 'reception')
    rig.staff = staff
    rig.clock = clock
    return rig


def approve(rig, batch, *, staff=False, **changes):
    client, headers = (rig.staff, rig.staff_headers) if staff else (rig.client, rig.headers)
    return client.post('/api/batches/' + batch['id'] + '/start', json={
        'revision': batch['revision'], 'reviewed': True, 'start_mode': 'scheduled',
        'calling_date': '2026-10-07', **changes}, headers=headers)


def test_staff_choose_future_date_and_calls_wait_for_one_pm(schedule):
    rig = schedule
    batch = prepare(rig, upload(rig))
    assert rig.staff.get('/api/workflow').json['staff_call_time'] == '13:00'
    response = approve(rig, batch, staff=True, calling_date='2026-10-08', calling_time='13:00')
    assert response.status_code == 202, response.json
    assert response.json['batch']['waiting_for_start'] is True
    assert response.json['batch']['start_after'] == stamp('2026-10-08', '13:00')
    rig.clock[0] = stamp('2026-10-08', '12:59')
    rig.worker.tick()
    assert not rig.sent
    rig.clock[0] = stamp('2026-10-08', '13:00')
    rig.worker.tick()
    assert len(rig.sent) == 1


def test_staff_cannot_override_time_start_now_or_change_the_default(schedule):
    rig = schedule
    batch = prepare(rig, upload(rig))
    response = approve(rig, batch, staff=True, start_mode='now', role='admin')
    assert response.status_code == 403 and response.json['error'] == 'admin_required'
    response = approve(rig, batch, staff=True, calling_time='09:30', role='admin')
    assert response.status_code == 400 and response.json['error'] == 'staff_call_time_changed'
    assert rig.staff.post('/api/workflow/call-schedule', json={'staff_call_time': '09:30'}, headers=rig.staff_headers).status_code == 403
    assert rig.staff.get('/api/workflow').json['staff_call_time'] == '13:00'
    rig.worker.tick()
    assert not rig.sent


def test_admin_custom_schedule_and_staff_default_are_independent_and_persist(schedule):
    rig = schedule
    batch = prepare(rig, upload(rig))
    response = approve(rig, batch, calling_date='2026-10-08', calling_time='08:45')
    assert response.status_code == 202
    due = stamp('2026-10-08', '08:45')
    assert response.json['batch']['start_after'] == due
    saved = rig.client.post('/api/workflow/call-schedule', json={'staff_call_time': '15:25'}, headers=rig.headers)
    assert saved.status_code == 200 and saved.json['staff_call_time'] == '15:25'
    assert rig.staff.get('/api/workflow').json['staff_call_time'] == '15:25'
    assert rig.worker.view(batch['id'])['start_after'] == due
    replacement = create_app(rig.folder, transport=lambda *a, **k: pytest.fail('Restart must not start calls'))
    assert replacement.test_client().get('/api/workflow').json['staff_call_time'] == '15:25'
    assert replacement.extensions['workflow'].view(batch['id'])['start_after'] == due
    assert replacement.extensions['workflow'].view(batch['id'])['state'] == 'paused'


def test_changed_staff_default_is_enforced_for_new_approvals(schedule):
    rig = schedule
    batch = prepare(rig, upload(rig))
    rig.client.post('/api/workflow/call-schedule', json={'staff_call_time': '16:10'}, headers=rig.headers)
    assert approve(rig, batch, staff=True, calling_time='13:00').json['error'] == 'staff_call_time_changed'
    response = approve(rig, batch, staff=True, calling_time='16:10')
    assert response.status_code == 202 and response.json['batch']['start_after'] == stamp('2026-10-07', '16:10')
    rig.worker.tick()
    assert not rig.sent


def test_staff_late_approval_starts_today_without_changing_the_date(schedule):
    rig = schedule
    rig.clock[0] = stamp('2026-10-07', '14:10')
    batch = prepare(rig, upload(rig))
    response = approve(rig, batch, staff=True)
    assert response.status_code == 202 and response.json['batch']['start_after'] == rig.clock[0]
    rig.worker.tick()
    assert len(rig.sent) == 1


@pytest.mark.parametrize('mode', ['now', 'scheduled'])
def test_immediate_admin_approval_does_not_round_the_start_into_the_future(schedule, mode):
    rig = schedule
    rig.clock[0] = stamp('2026-10-07', '14:10') + 0.1234567
    batch = prepare(rig, upload(rig))
    response = approve(rig, batch, start_mode=mode)
    assert response.status_code == 202 and not response.json['batch']['waiting_for_start']
    rig.worker.tick()
    assert len(rig.sent) == 1


def test_invalid_schedule_values_do_not_save_or_start_calls(schedule):
    rig = schedule
    batch = prepare(rig, upload(rig))
    for value in ('24:00', '9:00', '13:60', '13:00:01', '12:00+03:00', '', None, True, 13):
        assert rig.client.post('/api/workflow/call-schedule', json={'staff_call_time': value}, headers=rig.headers).status_code == 400
        assert approve(rig, batch, calling_time=value).status_code == 400
    assert rig.client.post('/api/workflow/call-schedule', json=[], headers=rig.headers).status_code == 400
    for day in ('2026-10-06', 'invalid', None):
        assert approve(rig, batch, calling_date=day).status_code == 400
    assert approve(rig, batch, start_mode='now', calling_date='2026-10-08').status_code == 400
    assert rig.worker.staff_call_time() == '13:00' and not rig.sent
