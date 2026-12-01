import json

import pytest

import helpers
from helpers import create_app
from test_whatsapp import rig, pilot, confirm, reminders, stamp, add_decision


@pytest.fixture(autouse=True)
def enable_send_now(monkeypatch):
    original = helpers.real_create_app

    def enabled(*args, **kwargs):
        kwargs.setdefault('whatsapp_time_editing', True)
        kwargs.setdefault('whatsapp_send_now', True)
        return original(*args, **kwargs)

    monkeypatch.setattr(helpers, 'real_create_app', enabled)


def send_now(rig, row, **changes):
    body = {'reviewed': True, 'time': row['appointment'].get('message_time') or row['appointment']['time']}
    body.update(changes)
    return rig.client.post('/api/whatsapp/' + row['id'] + '/send-now', json=body, headers=rig.headers)


def test_send_now_uses_saved_time_and_never_sends_again_at_original_due(rig):
    pilot(rig)
    confirm(rig)
    original = reminders(rig)[0]
    path = '/api/whatsapp/' + original['id'] + '/message-time'
    preview = rig.client.post(path + '/preview', json={'time': '15:30'}, headers=rig.headers).json
    assert rig.client.post(path, json={'time': '15:30', 'revision': preview['revision'], 'reviewed': True},
                           headers=rig.headers).status_code == 200
    row = reminders(rig)[0]
    assert row['can_send_now'] and original['due'] > rig.clock[0]
    assert not rig.sent
    # An explicit send is independent of the automatic sending switch.
    config = rig.wa.settings()
    config['whatsapp']['enabled'] = False
    rig.wa.save_settings(config)
    response = send_now(rig, row)
    assert response.status_code == 202, response.json
    saved = response.json['reminder']
    assert saved['state'] == 'accepted' and saved['dispatch_mode'] == 'immediate'
    assert saved['due'] == rig.clock[0] and not saved['can_send_now']
    assert saved['appointment'] == row['appointment']
    assert saved['appointment_key'] == original['appointment_key']
    assert saved['call_id'] == original['call_id']
    assert len(rig.sent) == 1 and rig.sent[0]['params']['BODY_{{3}}'] == '3:30 م'
    assert send_now(rig, row).status_code == 200
    rig.clock[0] = original['due']
    rig.wa.tick()
    assert len(rig.sent) == 1
    assert rig.wa.public_config()['pilot_ready']['ar']
    with rig.wa.db() as conn:
        assert json.loads(conn.execute('SELECT snapshot FROM manual_appointments').fetchone()[0])['time'] == '11:00'
        assert conn.execute('SELECT count(*) FROM whatsapp_attempts WHERE reminder_id=?', (row['id'],)).fetchone()[0] == 1


@pytest.mark.parametrize('body', [{'reviewed': False}, {'time': '10:00'}])
def test_send_now_rejects_unreviewed_or_changed_message_time(rig, body):
    pilot(rig)
    confirm(rig)
    original = reminders(rig)[0]
    assert send_now(rig, original, **body).status_code == 400
    assert reminders(rig)[0] == original and not rig.sent


@pytest.mark.parametrize('state', ['blocked', 'uncertain', 'cancelled', 'expired', 'failed'])
def test_send_now_does_not_bypass_retry_or_terminal_states(rig, state):
    pilot(rig)
    confirm(rig)
    original = reminders(rig)[0]
    with rig.wa.db() as conn:
        conn.execute('UPDATE whatsapp_reminders SET state=? WHERE id=?', (state, original['id']))
    assert not reminders(rig)[0]['can_send_now']
    assert send_now(rig, original).status_code == 400
    assert not rig.sent


def test_send_now_requires_verified_template_and_allowed_destination(rig):
    confirm(rig)
    row = reminders(rig)[0]
    assert send_now(rig, row).status_code == 400
    assert reminders(rig)[0]['dispatch_mode'] == 'scheduled'
    pilot(rig)
    settings = rig.wa.settings()
    settings['operation'] = {'mode': 'pilot', 'phones': ['+966500000104'], 'batch_cap': 5}
    rig.wa.save_settings(settings)
    assert send_now(rig, row).status_code == 400
    assert not rig.sent and reminders(rig)[0]['due'] == row['due']


def test_send_now_honors_cancellation_during_provider_preflight(rig):
    pilot(rig)
    confirm(rig)
    row = reminders(rig)[0]

    def cancel():
        add_decision(rig, row['appointment_key'], '2', rig.clock[0] + 21)

    rig.provider['on_detail'] = cancel
    result = send_now(rig, row)
    assert result.json['reminder']['state'] == 'cancelled'
    assert not rig.sent


def test_send_now_does_not_resend_an_uncertain_immediate_submission(rig):
    import requests
    pilot(rig)
    confirm(rig)
    row = reminders(rig)[0]
    rig.provider['send_error'] = requests.Timeout()
    assert send_now(rig, row).json['reminder']['state'] == 'uncertain'
    assert send_now(rig, row).json['reminder']['state'] == 'uncertain'
    rig.wa.tick()
    assert len(rig.sent) == 1


def test_send_now_requires_authentication_csrf_and_an_open_sending_window(rig):
    pilot(rig)
    confirm(rig)
    row = reminders(rig)[0]
    path = '/api/whatsapp/' + row['id'] + '/send-now'
    body = {'reviewed': True, 'time': '11:00'}
    assert rig.client.post(path, json=body).status_code == 403
    rig.clock[0] = stamp('2026-10-02', '17:00')
    assert send_now(rig, row).status_code == 400
    assert not reminders(rig)[0]['can_send_now']
    rig.client.post('/api/auth/logout', json={}, headers=rig.headers)
    csrf = rig.client.get('/api/auth/state').json['csrf']
    assert rig.client.post(path, json=body, headers={'X-CSRF-Token': csrf}).status_code == 401
    assert not rig.sent


def test_send_now_route_is_absent_from_live_defaults(tmp_path):
    app = create_app(tmp_path, whatsapp_send_now=False)
    client = app.test_client()
    csrf = client.get('/api/state').json['csrf']
    assert client.post('/api/whatsapp/example/send-now', json={'reviewed': True, 'time': '11:00'},
                       headers={'X-CSRF-Token': csrf}).status_code == 404
    assert all('send-now' not in str(rule) for rule in app.url_map.iter_rules())
