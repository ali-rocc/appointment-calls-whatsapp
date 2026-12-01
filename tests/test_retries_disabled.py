"""The shipped policy is one attempt, including clients and plans from older versions."""
import pytest

from helpers import create_app
from retry_scheduler import RetryScheduler
from test_retry_scheduler import begin, clock
from test_retries import no_response
from test_workflow import rig


@pytest.mark.parametrize('requested', [1, 2, 3])
def test_old_client_and_saved_preferences_cannot_enable_hourly_retries(rig, clock, requested):
    assert not rig.worker.scheduler.enabled
    config = rig.worker.settings()
    config['retry_limit'] = 3
    rig.worker.save_settings(config)
    overview = rig.client.get('/api/workflow').json
    assert overview['automatic_retries_enabled'] is False
    assert overview['retry_limit'] == 0
    setting = rig.client.post('/api/workflow/retry-rule', json={'max_retries': requested}, headers=rig.headers)
    assert setting.status_code == 200 and setting.json['max_retries'] == 0
    assert rig.worker.settings()['retry_limit'] == 0

    batch = begin(rig, count=requested)
    assert len(rig.sent) == 1 and rig.sent[0]['MaxTrials'] == '0'
    no_response(rig)
    clock[0] += 4 * 3600
    rig.worker.tick()
    assert len(rig.sent) == 1
    assert rig.client.get('/api/workflow/history').json['total'] == 1
    assert rig.client.get('/api/workflow').json['retry_plans'] == []
    with rig.worker.db() as conn:
        row = conn.execute('SELECT * FROM appointment_rows WHERE batch_id=?', (batch['id'],)).fetchone()
        rig.worker.scheduler.enroll(conn, row, 3)
        assert conn.execute('SELECT count(*) FROM retry_plans').fetchone()[0] == 0


@pytest.mark.parametrize('state', ['watching', 'scheduled', 'queued', 'paused'])
def test_startup_cancels_legacy_retry_plans_without_deleting_history(rig, clock, monkeypatch, state):
    # Save real old-version plans before loading the current disabled policy.
    monkeypatch.setattr(RetryScheduler, 'enabled', True)
    begin(rig)
    no_response(rig)
    if state in ('queued', 'paused'):
        clock[0] += 3600
        rig.worker.scheduler.tick()
    with rig.worker.db() as conn:
        conn.execute('UPDATE retry_plans SET state=?', (state,))
        if state == 'paused':
            conn.execute("UPDATE batches SET state='paused' WHERE id IN "
                         "(SELECT batch_id FROM appointment_rows WHERE id IN (SELECT pending_id FROM retry_plans))")
        saved = dict(conn.execute('SELECT * FROM retry_plans').fetchone())
        assert conn.execute('SELECT count(*) FROM calls').fetchone()[0] == 1

    monkeypatch.setattr(RetryScheduler, 'enabled', False)
    restarted = create_app(rig.folder, transport=lambda *a, **kw: pytest.fail('An old automatic retry must never be sent'),
                           tomorrow_provider=lambda: '2026-10-01')
    worker = restarted.extensions['workflow']
    clock[0] += 4 * 3600
    worker.tick()
    with worker.db() as conn:
        plan = conn.execute('SELECT * FROM retry_plans').fetchone()
        assert plan['state'] == 'cancelled' and plan['reason'] == 'retry_cancelled'
        assert plan['root_id'] == saved['root_id'] and plan['attempts'] == saved['attempts']
        assert conn.execute('SELECT count(*) FROM calls').fetchone()[0] == 1
        if saved['pending_id']:
            row = conn.execute('SELECT * FROM appointment_rows WHERE id=?', (saved['pending_id'],)).fetchone()
            assert row['call_id'] is None
            batch = conn.execute('SELECT * FROM batches WHERE id=?', (row['batch_id'],)).fetchone()
            assert batch['state'] == 'paused' and batch['error'] == 'retry_cancelled'
            assert worker.scheduler.dispatch_blocker(conn, row) == 'retry_cancelled'
    client = restarted.test_client()
    assert client.get('/api/workflow/history').json['total'] == 1
    assert client.get('/api/workflow').json['retry_plans'] == []
    if saved['pending_id']:
        headers = {'X-CSRF-Token': client.get('/api/state').json['csrf']}
        response = client.post('/api/batches/' + batch['id'] + '/start', headers=headers,
                               json={'revision': batch['revision'], 'reviewed': True, 'start_mode': 'now', 'max_retries': 3})
        assert response.status_code == 400 and response.json['error'] == 'retry_cancelled'


def test_disabling_retries_blocks_an_already_queued_dispatch_before_the_next_tick(rig, clock, monkeypatch):
    monkeypatch.setattr(RetryScheduler, 'enabled', True)
    begin(rig)
    no_response(rig)
    clock[0] += 3600
    rig.worker.scheduler.tick()
    monkeypatch.setattr(RetryScheduler, 'enabled', False)
    rig.worker.dispatch_one()
    rig.worker.scheduler.tick()
    assert len(rig.sent) == 1
    with rig.worker.db() as conn:
        assert conn.execute('SELECT state FROM retry_plans').fetchone()[0] == 'cancelled'
        assert conn.execute("SELECT count(*) FROM appointment_rows WHERE retry_kind='automatic' AND call_id IS NOT NULL").fetchone()[0] == 0
