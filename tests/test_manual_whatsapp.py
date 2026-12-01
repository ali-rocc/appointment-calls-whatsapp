from io import BytesIO
from datetime import datetime, time

from flask import Flask
import pytest
import requests

from test_importer import appointment, workbook
from test_whatsapp import rig, configure, pilot, post, details, stamp, confirm, add_decision


@pytest.fixture
def manual(rig):
    # The provider locale can be en even when this is the app's Arabic assignment.
    rig.template.update(name='maqsam', language='en')
    saved = rig.wa.settings()
    saved['whatsapp']['templates']['ar']['language'] = 'en'
    rig.wa.save_settings(saved)
    configure(rig)
    response = rig.client.post('/api/confirmed-whatsapp/imports', headers=rig.headers,
        data={'file': (BytesIO(workbook([appointment(Doctor='د. تجريبي', Statu='مؤكد')])), 'doctors.xlsx')})
    assert response.status_code == 201
    pilot(rig)
    return rig


def payload(**changes):
    return {**details(), 'phone': '0500000101', **changes}


def preview(rig, body=None):
    return rig.client.post('/api/manual-whatsapp/preview', json=body or payload(), headers=rig.headers)


def send(rig, body=None, review=None):
    body = body or payload()
    review = review or preview(rig, body).json
    return rig.client.post('/api/manual-whatsapp/schedule', headers=rig.headers,
        json={**body, 'revision': review['revision'], 'reviewed': True})


def test_preview_uses_saved_maqsam_locale_and_known_doctors_without_sending(manual):
    overview = manual.client.get('/api/manual-whatsapp').json
    assert overview['doctors'] == ['د. تجريبي']
    assert overview['templates'] == [{'language': 'ar', 'locale': 'en', 'name': 'maqsam'}]
    result = preview(manual)
    assert result.status_code == 200, result.json
    assert result.json['appointment']['phone'] == '+966500000101'
    assert result.json['preview']['locale'] == 'en'
    assert 'مراجع' in result.json['preview']['text']
    manual.wa.tick()
    assert not manual.sent and not manual.calls


@pytest.mark.parametrize('change', [
    {'phone': ''}, {'phone': 123}, {'phone': '123'}, {'patient_name': ''},
    {'doctor': 'not in list'}, {'date': '2026-09-30'}, {'date': 'invalid'},
    {'time': '25:30'}, {'language': 'xx'},
])
def test_invalid_manual_details_cannot_preview_or_send(manual, change):
    body = payload(**change)
    assert preview(manual, body).status_code == 400
    assert send(manual, body, {'revision': 'invalid'}).status_code == 400
    manual.wa.tick()
    assert not manual.sent


@pytest.mark.parametrize('change', [
    {'phone': '+966500000105'}, {'patient_name': 'مراجع اسم آخر'},
    {'date': '2026-10-03'}, {'time': '12:30'},
])
def test_review_binds_all_patient_details_even_fields_missing_from_template(manual, change):
    reviewed = preview(manual).json
    response = send(manual, payload(**change), reviewed)
    assert response.status_code == 400 and response.json['error'] == 'manual_preview_changed'
    assert not manual.sent


def test_added_appointment_joins_scheduler_and_waits_for_enabled_sending_window(manual):
    post(manual, '/enabled', {'enabled': False})
    before = manual.client.get('/api/confirmed-whatsapp').json['batches']
    reviewed = preview(manual).json
    result = send(manual, review=reviewed)
    assert result.status_code == 202, result.json
    assert result.json['reminder']['purpose'] == 'reminder'
    assert result.json['reminder']['entry_source'] == 'manual'
    assert result.json['reminder']['dispatch_mode'] == 'scheduled'
    assert result.json['reminder']['due'] == stamp('2026-10-02', '12:00')
    assert result.json['reminder']['staff_confirmation'] == {}
    assert send(manual, review=reviewed).json['queued'] is False
    manual.wa.tick()
    assert not manual.sent
    manual.clock[0] = stamp('2026-10-02', '12:00')
    manual.wa.tick()
    assert not manual.sent  # the automatic scheduler switch still governs sending
    assert post(manual, '/enabled', {'enabled': True}).status_code == 200
    manual.wa.tick()
    assert len(manual.sent) == 1
    assert manual.sent[0]['recipient'] == '+966500000101'
    assert send(manual, review=reviewed).json['queued'] is False
    manual.wa.tick()
    assert len(manual.sent) == 1 and not manual.calls
    assert manual.client.get('/api/confirmed-whatsapp').json['batches'] == before
    assert manual.client.get('/api/workflow').json['batches'] == []
    listing = manual.client.get('/api/whatsapp?report=unassigned').json
    assert result.json['reminder']['id'] in {r['id'] for r in listing['reminders']}
    assert manual.client.get('/api/manual-whatsapp').json['reminders'][0]['message_id']


def test_template_change_requires_fresh_review_and_verified_template(manual):
    reviewed = preview(manual).json
    manual.template['components'][0]['text'] = 'Updated {{1}} on {{2}} at {{3}}'
    configure(manual)
    assert send(manual, review=reviewed).json['error'] == 'manual_preview_changed'
    assert send(manual).status_code == 400  # verification is no longer current
    pilot(manual)
    result = send(manual)
    assert result.status_code == 202
    # A later change while queued is also stopped by the dispatcher's review fingerprint.
    config = manual.wa.settings()
    config['whatsapp']['templates']['ar']['recipe']['BODY_{{1}}'] = '{{patient_name}}'
    manual.wa.save_settings(config)
    manual.clock[0] = stamp('2026-10-02', '12:00')
    manual.wa.tick()
    assert not manual.sent
    assert manual.client.get('/api/manual-whatsapp').json['reminders'][0]['state'] == 'blocked'
    pilot(manual)
    assert send(manual).status_code == 202  # explicit fresh preview permits safe recovery
    manual.wa.tick()
    assert len(manual.sent) == 1


def test_review_pilot_destination_and_auth_are_enforced(manual):
    anon = Flask.test_client(manual.app)
    assert anon.get('/api/manual-whatsapp').status_code == 401
    assert anon.post('/api/manual-whatsapp/schedule', json=payload()).status_code in (401, 403)
    assert manual.client.post('/api/manual-whatsapp/schedule', json=payload()).status_code == 403
    assert manual.client.post('/api/manual-whatsapp/schedule', json=payload(), headers=manual.headers).json['error'] == 'manual_review_required'
    config = manual.wa.settings()
    config['operation'] = {'mode': 'pilot', 'phones': ['+966500000104'], 'batch_cap': 5}
    manual.wa.save_settings(config)
    assert send(manual).json['error'] == 'pilot_number_required'
    assert not manual.sent


def test_unknown_send_outcome_is_not_blindly_retried(manual):
    result = send(manual)
    identifier = result.json['reminder']['id']
    manual.clock[0] = stamp('2026-10-02', '12:00')
    manual.provider['send_error'] = requests.Timeout()
    manual.wa.tick()
    assert len(manual.sent) == 1
    assert send(manual).json['queued'] is False
    manual.wa.tick()
    assert len(manual.sent) == 1
    assert post(manual, '/'+identifier+'/retry', {'note': 'Checked'}).status_code == 400
    manual.provider['send_error'] = None
    assert post(manual, '/'+identifier+'/retry', {'note': 'No message exists', 'no_message_created': True}).status_code == 200
    manual.wa.tick()
    assert len(manual.sent) == 2


def test_cancel_expire_and_history_pagination(manual):
    first = send(manual).json['reminder']
    assert post(manual, '/'+first['id']+'/cancel', {'note': 'Wrong appointment'}).status_code == 200
    assert send(manual).json['queued'] is False
    for index in range(6):
        assert send(manual, payload(patient_name=f'Patient {index}')).status_code == 202
    page = manual.client.get('/api/manual-whatsapp?offset=5').json
    assert page['total'] == 7 and len(page['reminders']) == 2
    assert manual.client.get('/api/manual-whatsapp?offset=invalid').status_code == 400
    manual.clock[0] = stamp('2026-10-03')
    manual.wa.tick()
    with manual.wa.db() as conn:
        assert conn.execute("SELECT count(*) FROM whatsapp_reminders WHERE entry_source='manual' AND state='expired'").fetchone()[0] == 6
    assert not manual.sent


def test_cannot_fall_back_to_unrelated_template(manual):
    manual.template['name'] = 'another_template'
    configure(manual)
    assert manual.client.get('/api/manual-whatsapp').json['templates'] == []
    assert preview(manual).json['error'] == 'manual_template_required'


def test_regular_staff_can_compose_and_send(manual):
    # Exercise role gates with a real staff account and session.
    from test_operator_access import staff
    client = staff((manual.app, manual.client, manual.folder))
    csrf = {'X-CSRF-Token': client.get('/api/state').json['csrf']}
    assert client.get('/api/manual-whatsapp').status_code == 200
    reviewed = client.post('/api/manual-whatsapp/preview', json=payload(), headers=csrf)
    assert reviewed.status_code == 200
    result = client.post('/api/manual-whatsapp/schedule', json={**payload(), 'reviewed': True,
                         'revision': reviewed.json['revision']}, headers=csrf)
    assert result.status_code == 202
    manual.wa.tick()
    assert not manual.sent
    manual.clock[0] = stamp('2026-10-02', '12:00')
    manual.wa.tick()
    assert len(manual.sent) == 1


def test_old_immediate_send_endpoint_cannot_send_from_a_stale_tab(manual):
    reviewed = preview(manual).json
    result = manual.client.post('/api/manual-whatsapp/send', json={**payload(),
        'reviewed': True, 'revision': reviewed['revision']}, headers=manual.headers)
    assert result.status_code == 400 and result.json['error'] == 'manual_schedule_required'
    assert manual.client.get('/api/manual-whatsapp').json['total'] == 0
    manual.wa.tick()
    assert not manual.sent


@pytest.mark.parametrize('day,now,allowed', [
    ('2026-10-02', '2026-10-02T16:59', True),
    ('2026-10-02', '2026-10-02T17:00', False),
    ('2026-10-03', '2026-10-02T16:59', True),
    ('2026-10-03', '2026-10-02T17:00', False),
    ('2026-10-03', '2026-10-03T11:00', False),
])
def test_scheduler_cutoff_and_saturday_friday_policy(manual, day, now, allowed):
    manual.clock[0] = stamp(*now.split('T'))
    body = payload(date=day)
    reviewed = preview(manual, body)
    if not allowed:
        assert reviewed.json['error'] == 'manual_window_closed'
        assert send(manual, body, {'revision': 'stale'}).status_code == 400
        return
    assert reviewed.json['due'] == stamp('2026-10-02', '12:00')
    assert reviewed.json['catch_up'] is True
    response = send(manual, body, reviewed.json)
    assert response.status_code == 202 and not manual.sent
    manual.wa.tick()
    assert len(manual.sent) == 1


def test_saturday_message_waits_until_friday_noon_and_expires_at_friday_five(manual):
    body = payload(date='2026-10-03')
    response = send(manual, body)
    assert response.json['reminder']['due'] == stamp('2026-10-02', '12:00')
    manual.wa.tick()
    assert not manual.sent
    manual.clock[0] = stamp('2026-10-02', '17:00')
    manual.wa.tick()
    assert not manual.sent
    assert manual.client.get('/api/manual-whatsapp').json['reminders'][0]['state'] == 'expired'


def test_call_confirmation_and_typed_entry_share_one_scheduled_message(manual):
    response = send(manual)
    identifier = response.json['reminder']['id']
    confirm(manual)
    with manual.wa.db() as conn:
        assert conn.execute("SELECT count(*) FROM whatsapp_reminders WHERE purpose='reminder'").fetchone()[0] == 1
        assert conn.execute('SELECT call_id FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone()[0]
    assert send(manual).json['queued'] is False


def test_existing_call_reminder_is_not_overwritten_or_duplicated(manual):
    confirm(manual)
    response = send(manual)
    assert response.status_code == 202 and response.json['queued'] is False
    assert response.json['reminder']['entry_source'] == ''
    with manual.wa.db() as conn:
        assert conn.execute("SELECT count(*) FROM whatsapp_reminders WHERE purpose='reminder'").fetchone()[0] == 1


@pytest.mark.parametrize('decision', ['1', '2', '3'])
def test_later_call_with_booking_id_reuses_or_cancels_typed_reminder(manual, decision):
    original = send(manual).json['reminder']
    add_decision(manual, 'new-booking-id', decision, manual.clock[0] + 30)
    with manual.wa.db() as conn:
        records = conn.execute("SELECT * FROM whatsapp_reminders WHERE purpose='reminder'").fetchall()
        assert len(records) == 1 and records[0]['id'] == original['id']
        assert records[0]['appointment_key'] == 'new-booking-id'
        assert records[0]['state'] == ('scheduled' if decision == '1' else 'cancelled')


@pytest.mark.parametrize('add_first', [False, True, 'blocked'])
def test_scheduler_entry_appears_in_matching_report_and_never_creates_a_report(manual, add_first):
    original = send(manual).json['reminder'] if add_first else None
    if add_first == 'blocked':
        with manual.wa.db() as conn:
            conn.execute("UPDATE whatsapp_reminders SET state='blocked' WHERE id=?", (original['id'],))
    response = manual.client.post('/api/imports', headers=manual.headers,
        data={'file': (BytesIO(workbook([appointment('booking-123', Date=datetime(2026,10,2), Time=time(11))])), 'appointments.xlsx')})
    assert response.status_code == 201, response.json
    batch = response.json['batch']
    # Simulate a report carrying a booking-system ID instead of a generated name key.
    with manual.wa.db() as conn:
        conn.execute("UPDATE appointment_rows SET appointment_id='booking-123' WHERE batch_id=?", (batch['id'],))
    response = send(manual)
    assert response.status_code == 202, response.json
    saved = response.json['reminder']
    assert saved['appointment_key'] == 'booking-123'
    if original:
        assert response.json['queued'] is (add_first == 'blocked') and saved['id'] == original['id']
    report = manual.client.get('/api/whatsapp', query_string={'report_for': saved['appointment_key']}).json
    assert report['selected_report'] == batch['id']
    assert [r['id'] for r in report['reminders']] == [saved['id']]
    assert len(manual.client.get('/api/workflow').json['batches']) == 1
    assert not manual.sent
