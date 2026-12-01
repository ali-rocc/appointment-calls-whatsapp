import json

import pytest

import helpers
from helpers import create_app
from test_whatsapp import rig, pilot, post, confirm, stamp, reminders, details
from test_confirmed_whatsapp import upload, view, send
from test_importer import appointment


@pytest.fixture(autouse=True)
def enable_dev_feature(monkeypatch):
    original = helpers.real_create_app

    def enabled(*args, **kwargs):
        kwargs.setdefault('whatsapp_time_editing', True)
        return original(*args, **kwargs)

    monkeypatch.setattr(helpers, 'real_create_app', enabled)


def edit(rig, path, time, **extra):
    preview = rig.client.post(path + '/preview', json={'time': time, **extra}, headers=rig.headers)
    assert preview.status_code == 200, preview.json
    saved = rig.client.post(path, json={'time': time, **extra, 'revision': preview.json['revision'], 'reviewed': True}, headers=rig.headers)
    assert saved.status_code == 200, saved.json
    return saved.json


def report_path(batch):
    return '/api/confirmed-whatsapp/batches/' + batch['id'] + '/rows/' + batch['rows'][0]['id'] + '/message-time'


def test_saturday_message_copies_friday_time_then_keeps_its_own_reviewed_edit(rig):
    pilot(rig)
    confirm(rig, appointment=details(date='2026-10-03'))
    friday = reminders(rig)[0]
    edit(rig, '/api/whatsapp/' + friday['id'] + '/message-time', '09:30')
    rig.clock[0] = stamp('2026-10-02', '17:00')
    rig.wa.tick()
    saturday = next(row for row in rig.client.get('/api/whatsapp').json['reminders'] if row['purpose'] == 'saturday_reminder')
    assert saturday['can_edit_message_time'] and saturday['appointment']['message_time'] == '09:30'
    edit(rig, '/api/whatsapp/' + saturday['id'] + '/message-time', '11:00')
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    assert len(rig.sent) == 1 and rig.sent[0]['params']['BODY_{{3}}'] == '11:00 ص'
    assert reminders(rig)[0]['appointment']['message_time'] == '09:30'


def test_scheduled_message_time_survives_restart_without_changing_appointment_schedule_or_verification(rig):
    pilot(rig)
    confirm(rig)
    original = reminders(rig)[0]
    config = rig.wa.public_config()
    result = edit(rig, '/api/whatsapp/' + original['id'] + '/message-time', '09:30')
    assert result['preview']['params']['BODY_{{3}}'] == '9:30 ص'
    edited = reminders(rig)[0]
    assert edited['appointment']['time'] == '11:00'
    assert edited['appointment']['message_time'] == '09:30'
    assert all(edited[key] == original[key] for key in ('id', 'appointment_key', 'call_id', 'due', 'state'))
    assert rig.wa.public_config() == config and not rig.sent
    with rig.wa.db() as conn:
        assert json.loads(conn.execute('SELECT snapshot FROM manual_appointments').fetchone()[0])['time'] == '11:00'
    restarted = create_app(rig.folder, transport=rig.phone_post, whatsapp_transport=rig.transport, whatsapp_clock=lambda: rig.clock[0])
    rig.wa = restarted.extensions['whatsapp']
    assert rig.wa.public_config() == config
    rig.clock[0] = stamp('2026-10-02', '12:00')
    rig.wa.tick()
    assert len(rig.sent) == 1 and rig.sent[0]['params']['BODY_{{3}}'] == '9:30 ص'


@pytest.mark.parametrize('language,expected', [('ar', 'الجمعة الساعة 9:30 ص'), ('en', 'Friday at 9:30 AM')])
def test_combined_weekday_time_parameter_uses_the_override(rig, language, expected):
    assert post(rig, '/template', {'language': 'ar', 'template_id': rig.template['template_id'],
        'value_language': language, 'mappings': {'body:1': 'patient_name', 'body:2': 'weekday_time', 'body:3': 'date'}}).status_code == 200
    pilot(rig)
    confirm(rig)
    row = reminders(rig)[0]
    result = edit(rig, '/api/whatsapp/' + row['id'] + '/message-time', '09:30')
    assert result['preview']['params']['BODY_{{2}}'] == expected
    assert rig.wa.public_config()['pilot_ready']['ar'] is True


def test_report_override_keeps_duplicate_identity_and_is_independent_of_scheduled_message(rig):
    pilot(rig)
    confirm(rig)
    scheduled = reminders(rig)[0]
    batch = upload(rig, [appointment(Statu='Confirmed', Date='02/10/2026', Time='11:00')])
    original = batch['rows'][0]['appointment']
    edit(rig, report_path(batch), '09:30', language='ar')
    assert send(rig, batch).status_code == 400  # Review must include the new time.
    changed = view(rig, batch['id'])
    assert changed['rows'][0]['appointment']['time'] == original['time']
    assert changed['rows'][0]['appointment']['appointment_id'] == original['appointment_id']
    assert changed['rows'][0]['preview']['params']['BODY_{{3}}'] == '9:30 ص'
    assert send(rig, changed).json['queued'] == 1
    rig.wa.tick()
    assert len(rig.sent) == 1 and rig.sent[0]['params']['BODY_{{3}}'] == '9:30 ص'
    assert reminders(rig) == [scheduled]
    duplicate = upload(rig, [appointment('OtherId', Statu='Confirmed', Date='02/10/2026', Time='11:00')])
    assert duplicate['eligible'] == 0 and duplicate['rows'][0]['reminder']['state'] == 'accepted'


def test_pending_immediate_message_updates_its_review_and_still_sends_once(rig):
    pilot(rig)
    batch = upload(rig)
    assert send(rig, batch).json['queued'] == 1
    original = view(rig, batch['id'])['rows'][0]['reminder']
    edit(rig, '/api/whatsapp/' + original['id'] + '/message-time', '10:15')
    saved = view(rig, batch['id'])['rows'][0]['reminder']
    assert saved['due'] == original['due'] and saved['appointment_key'] == original['appointment_key']
    assert saved['reviewed_fingerprint'] != original['reviewed_fingerprint']
    rig.wa.tick()
    rig.wa.tick()
    assert len(rig.sent) == 1 and rig.sent[0]['params']['BODY_{{3}}'] == '10:15 ص'


@pytest.mark.parametrize('value', ['', '9:00', '24:00', '09:60', '12:30:00', None, 930])
def test_invalid_times_are_rejected_without_changing_the_report(rig, value):
    batch = upload(rig)
    response = rig.client.post(report_path(batch) + '/preview', json={'time': value}, headers=rig.headers)
    assert response.status_code == 400
    assert view(rig, batch['id'])['revision'] == batch['revision']
    assert not rig.sent


@pytest.mark.parametrize('state', ['submitting', 'accepted', 'uncertain', 'cancelled', 'expired', 'failed'])
def test_time_cannot_change_after_submission_or_cancellation(rig, state):
    pilot(rig)
    confirm(rig)
    row = reminders(rig)[0]
    path = '/api/whatsapp/' + row['id'] + '/message-time'
    preview = rig.client.post(path + '/preview', json={'time': '09:30'}, headers=rig.headers).json
    with rig.wa.db() as conn:
        conn.execute('UPDATE whatsapp_reminders SET state=? WHERE id=?', (state, row['id']))
    assert rig.client.post(path, json={'time': '09:30', 'revision': preview['revision'], 'reviewed': True}, headers=rig.headers).status_code == 400
    assert not reminders(rig)[0]['can_edit_message_time']
    assert 'message_time' not in reminders(rig)[0]['appointment']


def test_saving_requires_the_current_preview_for_the_exact_time(rig):
    pilot(rig)
    confirm(rig)
    row = reminders(rig)[0]
    path = '/api/whatsapp/' + row['id'] + '/message-time'
    first = rig.client.post(path + '/preview', json={'time': '09:30'}, headers=rig.headers).json
    for body in ({'time': '09:30'}, {'time': '10:00', 'revision': first['revision'], 'reviewed': True}):
        assert rig.client.post(path, json=body, headers=rig.headers).status_code == 400
    edit(rig, path, '10:15')
    assert rig.client.post(path, json={'time': '09:30', 'revision': first['revision'], 'reviewed': True}, headers=rig.headers).status_code == 400
    edit(rig, path, '11:00')
    assert 'message_time' not in reminders(rig)[0]['appointment']
    assert rig.wa.public_config()['pilot_ready']['ar'] is True and not rig.sent


def test_report_time_persists_and_edit_requires_authentication_and_csrf(rig):
    batch = upload(rig)
    path = report_path(batch)
    edit(rig, path, '10:30')
    restarted = create_app(rig.folder, whatsapp_transport=rig.transport, whatsapp_clock=lambda: rig.clock[0])
    rig.client = restarted.test_client()
    assert view(rig, batch['id'])['rows'][0]['appointment']['message_time'] == '10:30'
    assert rig.client.post(path + '/preview', json={'time': '09:30'}).status_code == 403
    csrf = rig.client.get('/api/state').json['csrf']
    rig.client.post('/api/auth/logout', json={}, headers={'X-CSRF-Token': csrf})
    assert rig.client.post(path + '/preview', json={'time': '09:30'}, headers={'X-CSRF-Token': rig.client.get('/api/auth/state').json['csrf']}).status_code == 401


def test_time_editing_can_be_explicitly_disabled(tmp_path):
    instance = create_app(tmp_path, whatsapp_time_editing=False)
    client = instance.test_client()
    assert b'/static/whatsapp-message-time.js' not in client.get('/').data
    csrf = client.get('/api/state').json['csrf']
    assert client.post('/api/whatsapp/example/message-time/preview', json={'time': '09:30'}, headers={'X-CSRF-Token': csrf}).status_code == 404
    assert all('message-time' not in str(rule) for rule in instance.url_map.iter_rules())


def test_live_time_editor_does_not_enable_scheduled_send_now(rig):
    assert rig.app.config['WHATSAPP_TIME_EDITING'] is True
    assert rig.app.config['WHATSAPP_SEND_NOW'] is False
    assert b'/static/whatsapp-message-time.js' in rig.client.get('/').data
    confirm(rig)
    row = reminders(rig)[0]
    assert row['can_edit_message_time'] is True
    assert not row.get('can_send_now')
    assert rig.client.post('/api/whatsapp/' + row['id'] + '/send-now',
                           json={'reviewed': True, 'time': row['appointment']['time']},
                           headers=rig.headers).status_code == 404
    assert all('send-now' not in str(rule) for rule in rig.app.url_map.iter_rules())
    assert not rig.sent
