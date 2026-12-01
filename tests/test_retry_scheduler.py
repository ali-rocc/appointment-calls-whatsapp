import sqlite3
import time
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest

from helpers import create_app
from retry_scheduler import RetryScheduler
from test_workflow import rig, upload, prepare, finish
from test_retries import no_response, retry
from test_importer import appointment


@pytest.fixture(autouse=True)
def enable_retained_scheduler(monkeypatch):
    """Keep coverage of the preserved implementation; production defaults to disabled."""
    monkeypatch.setattr(RetryScheduler, 'enabled', True)


@pytest.fixture
def clock(monkeypatch):
    current = [time.time()]
    monkeypatch.setattr(time, 'time', lambda: current[0])
    return current


def begin(rig, batch=None, count=3):
    batch = batch or prepare(rig, upload(rig))
    result = rig.client.post('/api/batches/' + batch['id'] + '/start',
        json={'revision': batch['revision'], 'reviewed': True, 'start_mode': 'now', 'max_retries': count}, headers=rig.headers)
    assert result.status_code == 202, result.json
    rig.worker.tick()
    return batch


def plans(rig):
    return rig.client.get('/api/workflow').json['retry_plans']


def test_three_retries_one_hour_after_each_ended_attempt_and_no_fifth_call(rig, clock):
    batch = begin(rig)
    for attempt in range(4):
        assert len(rig.sent) == attempt + 1
        no_response(rig, attempt)
        if attempt == 3:
            break
        due = plans(rig)[0]['due']
        assert due == clock[0] + 3600
        assert plans(rig)[0]['attempts'] == attempt
        clock[0] += 3599
        rig.worker.tick()
        assert len(rig.sent) == attempt + 1
        clock[0] += 1
        rig.worker.tick()
        rig.worker.tick()  # Reservations remain idempotent on repeated worker ticks.
    clock[0] += 10000
    rig.worker.tick()
    assert len(rig.sent) == 4 and not plans(rig)
    assert rig.client.get('/api/workflow/history').json['total'] == 4
    assert len(rig.worker.view(batch['id'])['rows'][0]['attempts']) == 4


@pytest.mark.parametrize('key', ['1', '2', '3'])
def test_valid_response_stops_retry_rule(rig, clock, key):
    begin(rig)
    no_response(rig)
    clock[0] += 3600
    rig.worker.tick()
    assert len(rig.sent) == 2
    finish(rig, index=1, key=key)
    rig.worker.tick()
    clock[0] += 8000
    rig.worker.tick()
    assert len(rig.sent) == 2 and not plans(rig)


def test_late_response_from_first_attempt_stops_future_retries(rig, clock):
    begin(rig)
    no_response(rig)
    clock[0] += 3600
    rig.worker.tick()
    no_response(rig, 1)
    finish(rig, index=0, key='1')
    clock[0] += 3600
    rig.worker.tick()
    assert len(rig.sent) == 2 and not plans(rig)


def test_schedule_survives_restart_and_uses_saved_end_time(rig, clock):
    begin(rig)
    no_response(rig)
    due = plans(rig)[0]['due']
    sent = []
    restarted = create_app(rig.folder, transport=lambda *a, **kw: (sent.append(kw) or SimpleNamespace(status_code=200, text='restarted-inquiry')),
                           tomorrow_provider=lambda: '2026-10-01')
    worker = restarted.extensions['workflow']
    clock[0] = due - 1
    worker.tick()
    assert not sent
    clock[0] = due
    worker.tick()
    worker.tick()
    assert len(sent) == 1


@pytest.mark.parametrize('method', ['cancel', 'pause', 'upload', 'followup', 'manual'])
def test_staff_actions_cancel_scheduled_retries(rig, clock, method):
    batch = begin(rig)
    no_response(rig)
    row = rig.worker.view(batch['id'])['rows'][0]
    if method == 'cancel':
        result = rig.client.post('/api/workflow/retries/cancel', json={'root_id': row['id']}, headers=rig.headers)
        assert result.status_code == 200
    elif method == 'pause':
        rig.client.post('/api/batches/' + batch['id'] + '/pause', json={}, headers=rig.headers)
    elif method == 'upload':
        upload(rig, [appointment('NEW')])
    elif method == 'followup':
        rig.client.post('/api/appointments/' + row['id'] + '/followup', json={'note': 'Handled', 'done': True}, headers=rig.headers)
    else:
        assert retry(rig, row).status_code == 201
    clock[0] += 8000
    rig.worker.tick()
    assert len(rig.sent) == 1 and not plans(rig)


def test_audio_day_change_requires_review_before_automatic_callback(rig, clock):
    begin(rig)
    no_response(rig)
    rig.worker.tomorrow = lambda: '2026-10-02'
    clock[0] += 3600
    rig.worker.tick()
    pending = plans(rig)[0]
    assert pending['state'] == 'paused' and pending['reason'] == 'audio_not_ready'
    assert len(rig.sent) == 1
    batch = prepare(rig, rig.worker.view(pending['pending_batch_id']))
    begin(rig, batch)
    assert len(rig.sent) == 2
    no_response(rig, 1)
    assert plans(rig)[0]['attempts'] == 1  # Reviewing does not reset the three-retry cap.


def test_rejected_and_unknown_calls_are_not_automatically_retried(rig, clock):
    rig.provider['status_code'] = 429
    begin(rig)
    clock[0] += 3600
    rig.worker.tick()
    assert len(rig.sent) == 1
    assert not plans(rig)


def test_unknown_call_pauses_retry_plan(rig, clock):
    begin(rig)
    clock[0] += 3600
    rig.worker.tick()
    assert len(rig.sent) == 1
    assert plans(rig)[0]['state'] == 'paused'


def test_rule_settings_do_not_enroll_old_calls_and_inputs_are_validated(rig, clock):
    begin(rig, count=0)
    no_response(rig)
    result = rig.client.post('/api/workflow/retry-rule', json={'max_retries': 3}, headers=rig.headers)
    assert result.status_code == 200 and not plans(rig)
    clock[0] += 3600
    rig.worker.tick()
    assert len(rig.sent) == 1
    for invalid in (4, -1, True, 2.5, '3'):
        assert rig.client.post('/api/workflow/retry-rule', json={'max_retries': invalid}, headers=rig.headers).status_code == 400
    assert rig.client.post('/api/workflow/retries/cancel', json={}).status_code == 403


def test_dispatch_rechecks_cancellation_after_reservation_is_queued(rig, clock):
    begin(rig)
    no_response(rig)
    clock[0] += 3600
    rig.worker.scheduler.tick()
    pending = plans(rig)[0]
    assert pending['state'] == 'queued'
    rig.client.post('/api/workflow/retries/cancel', json={'root_id': pending['root_id']}, headers=rig.headers)
    rig.worker.tick()
    assert len(rig.sent) == 1


def test_no_pickup_schedules_from_end_and_late_answer_blocks_queued_retry(rig, clock):
    begin(rig)
    hook = urlparse(rig.sent[0]['CallbackUrl']).path
    rig.client.post(hook, data={'InquiryId': 'inquiry-1', 'Event': 'hangup', 'ToState': 'terminated', 'UnreachableReason': 'no-answer'})
    rig.worker.tick()
    assert plans(rig)[0]['due'] == clock[0] + 3600
    clock[0] += 3600
    rig.worker.scheduler.tick()
    assert plans(rig)[0]['state'] == 'queued'
    finish(rig, key='2')
    rig.worker.dispatch_one()  # Rechecks answers even between scheduling and dispatch.
    assert len(rig.sent) == 1


def test_only_selected_appointments_receive_retry_plans(rig):
    batch = upload(rig, [appointment(), appointment('A2', Mobile='0550000102')])
    batch = rig.client.post('/api/batches/' + batch['id'] + '/selection',
        json={'revision': batch['revision'], 'mode': 'row', 'row_id': batch['rows'][1]['id'], 'selected': False}, headers=rig.headers).json['batch']
    begin(rig, prepare(rig, batch))
    assert len(plans(rig)) == 1
    assert plans(rig)[0]['root_id'] == batch['rows'][0]['id']


def test_queued_retry_recovers_after_restart_without_duplicate_submission(rig, clock):
    begin(rig)
    no_response(rig)
    clock[0] += 3600
    rig.worker.scheduler.tick()
    sent = []
    worker = create_app(rig.folder, transport=lambda *a, **kw: (sent.append(kw) or SimpleNamespace(status_code=200, text='restarted')),
                        tomorrow_provider=lambda: '2026-10-01').extensions['workflow']
    worker.tick()
    worker.tick()
    assert len(sent) == 1
