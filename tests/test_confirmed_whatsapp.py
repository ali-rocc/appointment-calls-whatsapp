from io import BytesIO
import json
import sqlite3

import pytest

from helpers import create_app
from test_importer import appointment, workbook
from test_whatsapp import rig, pilot, post, confirm, stamp, reminders, add_decision


def upload(rig, rows=None):
    response = rig.client.post('/api/confirmed-whatsapp/imports', headers=rig.headers,
        data={'file': (BytesIO(workbook(rows or [appointment(Statu='مؤكد')])), 'confirmed.xlsx')})
    assert response.status_code == 201, response.json
    return view(rig, response.json['id'])


def view(rig, identifier):
    response = rig.client.get('/api/confirmed-whatsapp/batches/' + identifier + '?language=ar')
    assert response.status_code == 200, response.json
    return response.json['batch']


def send(rig, batch, **changes):
    body = {'row_ids': [r['id'] for r in batch['rows'] if not r['reasons']],
            'revision': batch['revision'], 'language': 'ar', 'reviewed': True}
    body.update(changes)
    return rig.client.post('/api/confirmed-whatsapp/batches/' + batch['id'] + '/send', json=body, headers=rig.headers)


def test_separate_import_previews_only_confirmed_and_does_not_start_calls_or_messages(rig):
    batch = upload(rig, [appointment(Statu='مؤكد'), appointment('A2', Patient='Completed', Statu='اكمل الموعد'),
                         appointment('A3', Patient='Unconfirmed'), appointment('A4', Patient='Invalid phone', Statu='Confirmed', Mobile='')])
    assert batch['eligible'] == 1
    assert batch['rows'][0]['preview']['template'] == rig.template['name']
    assert '01/10/2026' in batch['rows'][0]['preview']['text']
    assert 'not_confirmed' in batch['rows'][1]['reasons']
    assert 'not_confirmed' in batch['rows'][2]['reasons']
    assert 'missing_phone' in batch['rows'][3]['reasons']
    assert rig.client.get('/api/workflow').json['batches'] == []
    assert not rig.sent and not rig.calls


def test_send_requires_review_and_rejects_excluded_rows(rig):
    pilot(rig)
    batch = upload(rig, [appointment(Statu='مؤكد'), appointment('A2', Patient='Not confirmed')])
    assert send(rig, batch, reviewed=False).status_code == 400
    assert send(rig, batch, revision='stale').status_code == 400
    assert send(rig, batch, row_ids=[batch['rows'][1]['id']]).status_code == 400
    assert send(rig, batch, row_ids=['unknown']).status_code == 400
    rig.wa.tick()
    assert not rig.sent


def test_explicit_send_is_immediate_after_five_with_automatic_reminders_disabled_and_deduplicated(rig):
    pilot(rig)
    post(rig, '/enabled', {'enabled': False})
    rig.clock[0] = stamp('2026-10-01', '18:00')
    batch = upload(rig)
    response = send(rig, batch)
    assert response.status_code == 202 and response.json['queued'] == 1
    assert not rig.sent  # The worker owns provider submissions.
    assert send(rig, batch).json['queued'] == 0
    rig.wa.tick()
    rig.wa.tick()
    assert len(rig.sent) == 1
    assert rig.sent[0]['templateName'] == rig.template['name']
    status = view(rig, batch['id'])['rows'][0]['reminder']
    assert status['state'] == 'accepted' and status['delivery_status'] == 'sent'
    assert status['dispatch_mode'] == 'immediate'
    assert not rig.calls
    repeat = upload(rig, [appointment('DifferentBookingId', Statu='مؤكد')])
    assert repeat['eligible'] == 0 and 'already_registered' in repeat['rows'][0]['reasons']


def test_scheduled_reminder_allows_immediate_send_and_keeps_its_original_schedule(rig):
    pilot(rig)
    confirm(rig)
    original = reminders(rig)[0]
    rig.clock[0] = stamp('2026-10-02', '10:00')
    batch = upload(rig, [appointment(Statu='مؤكد', Date='02/10/2026', Time='11:00')])
    assert batch['eligible'] == 1 and batch['rows'][0]['reminder'] is None
    assert send(rig, batch).json['queued'] == 1
    assert send(rig, batch).json['queued'] == 0
    rig.wa.tick()
    assert len(rig.sent) == 1
    immediate = view(rig, batch['id'])['rows'][0]['reminder']
    assert immediate['purpose'] == 'confirmed' and immediate['state'] == 'accepted'
    assert immediate['id'] != original['id']
    assert reminders(rig) == [original]
    overview = rig.client.get('/api/whatsapp').json
    assert overview['total'] == len(overview['reminders']) == 2  # Staff test and scheduled reminder only.
    assert all(row['id'] != immediate['id'] for row in overview['reminders'])
    repeat = upload(rig, [appointment('OtherBookingId', Statu='مؤكد', Date='02/10/2026', Time='11:00')])
    assert repeat['eligible'] == 0
    assert repeat['rows'][0]['reminder']['id'] == immediate['id']
    rig.clock[0] = stamp('2026-10-02', '12:00')
    rig.wa.tick()
    assert len(rig.sent) == 2
    assert reminders(rig)[0]['state'] == 'accepted'
    assert reminders(rig)[0]['due'] == original['due']


def test_already_sent_scheduled_reminder_does_not_block_report_send(rig):
    pilot(rig)
    confirm(rig)
    rig.clock[0] = stamp('2026-10-02', '12:00')
    rig.wa.tick()
    original = reminders(rig)[0]
    assert original['state'] == 'accepted'
    batch = upload(rig, [appointment(Statu='مؤكد', Date='02/10/2026', Time='11:00')])
    assert batch['eligible'] == 1
    assert send(rig, batch).json['queued'] == 1
    rig.wa.tick()
    assert len(rig.sent) == 2 and reminders(rig) == [original]


@pytest.mark.parametrize('result', ['2', '3'])
def test_report_send_does_not_block_later_scheduling_and_ignores_call_cancellation(rig, result):
    pilot(rig)
    batch = upload(rig, [appointment(Statu='مؤكد', Date='02/10/2026', Time='11:00')])
    assert send(rig, batch).json['queued'] == 1
    immediate = view(rig, batch['id'])['rows'][0]['reminder']
    confirm(rig)
    assert len(reminders(rig)) == 1 and reminders(rig)[0]['state'] == 'scheduled'
    add_decision(rig, reminders(rig)[0]['appointment_key'], result, rig.clock[0] + 21)
    assert reminders(rig)[0]['state'] == 'cancelled'
    assert view(rig, batch['id'])['rows'][0]['reminder'] == immediate
    rig.wa.tick()
    assert len(rig.sent) == 1
    assert view(rig, batch['id'])['rows'][0]['reminder']['state'] == 'accepted'


@pytest.mark.parametrize('cancel_immediate', [True, False])
def test_staff_cancellation_applies_only_to_the_selected_workflow(rig, cancel_immediate):
    pilot(rig)
    confirm(rig)
    batch = upload(rig, [appointment(Statu='مؤكد', Date='02/10/2026', Time='11:00')])
    assert send(rig, batch).json['queued'] == 1
    immediate = view(rig, batch['id'])['rows'][0]['reminder']
    scheduled = reminders(rig)[0]
    target = immediate if cancel_immediate else scheduled
    assert post(rig, '/' + target['id'] + '/cancel', {'note': 'Cancel only this message'}).status_code == 200
    assert view(rig, batch['id'])['rows'][0]['reminder']['state'] == ('cancelled' if cancel_immediate else 'scheduled')
    assert reminders(rig)[0]['state'] == ('scheduled' if cancel_immediate else 'cancelled')
    rig.clock[0] = stamp('2026-10-02', '12:00')
    rig.wa.tick()
    assert len(rig.sent) == 1


@pytest.mark.parametrize('state', ['scheduled', 'blocked', 'accepted', 'uncertain', 'cancelled', 'expired'])
def test_upgrade_preserves_legacy_immediate_history_and_duplicate_protection(rig, state):
    pilot(rig)
    batch = upload(rig)
    assert send(rig, batch).json['queued'] == 1
    identifier = view(rig, batch['id'])['rows'][0]['reminder']['id']
    with rig.wa.db() as conn:
        conn.execute("UPDATE whatsapp_reminders SET purpose='reminder',state=?,message_id=? WHERE id=?",
                     (state, 'existing-message' if state == 'accepted' else None, identifier))
        original = dict(conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone())
    for _ in range(2):
        restarted = create_app(rig.folder, transport=rig.phone_post, whatsapp_transport=rig.transport, whatsapp_clock=lambda: rig.clock[0])
        rig.client = restarted.test_client()
        with rig.wa.db() as conn:
            migrated = dict(conn.execute('SELECT * FROM whatsapp_reminders WHERE id=?', (identifier,)).fetchone())
        assert migrated == {**original, 'purpose': 'confirmed'}
        restored = view(rig, batch['id'])
        assert restored['rows'][0]['reminder']['id'] == identifier
        assert restored['eligible'] == (1 if state == 'blocked' else 0)
    assert not rig.sent


def test_upgrade_separates_legacy_report_job_before_restoring_call_schedule(rig):
    pilot(rig)
    confirm(rig)
    with rig.wa.db() as conn:
        conn.execute("DELETE FROM whatsapp_reminders WHERE purpose='reminder'")
    batch = upload(rig, [appointment(Statu='مؤكد', Date='02/10/2026', Time='11:00')])
    assert send(rig, batch).json['queued'] == 1
    original = view(rig, batch['id'])['rows'][0]['reminder']
    with rig.wa.db() as conn:
        conn.execute("UPDATE whatsapp_reminders SET purpose='reminder' WHERE id=?", (original['id'],))
    restarted = create_app(rig.folder, transport=rig.phone_post, whatsapp_transport=rig.transport, whatsapp_clock=lambda: rig.clock[0])
    rig.client = restarted.test_client()
    assert view(rig, batch['id'])['rows'][0]['reminder'] == original
    assert reminders(rig)[0]['state'] == 'scheduled'
    assert reminders(rig)[0]['id'] != original['id']
    assert not rig.sent


def test_canonical_duplicates_waiting_list_and_past_dates_are_excluded(rig):
    batch = upload(rig, [appointment('A1', Statu='مؤكد'), appointment('A2', Statu='Confirmed'),
                        appointment('A3', Patient='Old', Statu='مؤكد', Date='30/09/2026')])
    assert batch['eligible'] == 0
    assert 'duplicate_appointment' in batch['rows'][0]['reasons']
    assert 'duplicate_appointment' in batch['rows'][1]['reasons']
    assert 'past_appointment' in batch['rows'][2]['reasons']


def test_pilot_and_verified_template_are_required(rig):
    batch = upload(rig)
    assert send(rig, batch).status_code == 400
    pilot(rig)
    assert rig.client.post('/api/operator/settings', json={'mode': 'pilot', 'phones': ['+966500000104']}, headers=rig.headers).status_code == 200
    assert send(rig, batch).json['error'] == 'pilot_number_required'
    rig.wa.tick()
    assert not rig.sent


def test_review_is_invalidated_by_changed_template_and_dispatch_rechecks_it(rig):
    pilot(rig)
    batch = upload(rig)
    with rig.wa.db() as conn:
        config = rig.wa.settings()
        config['whatsapp']['templates']['ar']['recipe']['BODY_{{1}}'] = '{{patient_name}}'
        conn.execute('UPDATE settings SET value=? WHERE id=1', (json.dumps(config),))
    assert send(rig, batch).status_code == 400
    pilot(rig)
    batch = view(rig, batch['id'])
    assert send(rig, batch).status_code == 202
    with rig.wa.db() as conn:
        config = rig.wa.settings()
        config['whatsapp']['templates']['ar']['recipe']['BODY_{{1}}'] = '{{first_name}}'
        conn.execute('UPDATE settings SET value=? WHERE id=1', (json.dumps(config),))
    rig.wa.tick()
    assert not rig.sent
    assert view(rig, batch['id'])['rows'][0]['reminder']['state'] == 'blocked'
    # Re-review the new preview in this workflow; it reuses the existing outbox record.
    batch = view(rig, batch['id'])
    assert batch['rows'][0]['retryable'] and batch['eligible'] == 1
    assert send(rig, batch).status_code == 202
    rig.wa.tick()
    assert len(rig.sent) == 1


@pytest.mark.parametrize('state', ['scheduled', 'blocked'])
def test_immediate_queue_survives_restart_and_expires_after_appointment_day(rig, state):
    pilot(rig)
    batch = upload(rig)
    assert send(rig, batch).status_code == 202
    original = view(rig, batch['id'])['rows'][0]['reminder']
    with rig.wa.db() as conn:
        conn.execute('UPDATE whatsapp_reminders SET state=? WHERE id=?', (state, original['id']))
    restarted = create_app(rig.folder, transport=rig.phone_post, whatsapp_transport=rig.transport, whatsapp_clock=lambda: rig.clock[0])
    rig.client = restarted.test_client()
    with sqlite3.connect(rig.folder / 'calls.sqlite3') as conn:
        assert conn.execute('SELECT due FROM whatsapp_reminders WHERE id=?', (original['id'],)).fetchone()[0] == original['due']
    rig.clock[0] = stamp('2026-10-02', '00:00')
    restarted.extensions['whatsapp'].tick()
    assert view(rig, batch['id'])['rows'][0]['reminder']['state'] == 'expired'
    assert not rig.sent


def test_cancel_pending_message_and_uncertain_submission_do_not_send_again(rig):
    import requests
    pilot(rig)
    batch = upload(rig)
    assert send(rig, batch).status_code == 202
    reminder = view(rig, batch['id'])['rows'][0]['reminder']
    assert post(rig, '/' + reminder['id'] + '/cancel', {'note': 'Patient requested cancellation'}).status_code == 200
    rig.wa.tick()
    assert not rig.sent
    batch = upload(rig, [appointment('A2', Patient='Another patient', Statu='مؤكد')])
    assert send(rig, batch).status_code == 202
    rig.provider['send_error'] = requests.Timeout()
    rig.wa.tick()
    rig.wa.tick()
    assert len(rig.sent) == 1
    assert view(rig, batch['id'])['rows'][0]['reminder']['state'] == 'uncertain'


def test_uncertain_immediate_send_can_be_reconciled_without_changing_schedule(rig):
    import requests
    pilot(rig)
    confirm(rig)
    scheduled = reminders(rig)[0]
    batch = upload(rig, [appointment(Statu='مؤكد', Date='02/10/2026', Time='11:00')])
    assert send(rig, batch).json['queued'] == 1
    rig.provider['send_error'] = requests.Timeout()
    rig.wa.tick()
    reminder = view(rig, batch['id'])['rows'][0]['reminder']
    assert reminder['state'] == 'uncertain'
    assert post(rig, '/' + reminder['id'] + '/retry', {'note': 'Checked provider'}).status_code == 400
    assert post(rig, '/' + reminder['id'] + '/retry',
                {'note': 'Checked provider; no message was created', 'no_message_created': True}).status_code == 200
    rig.provider['send_error'] = None
    rig.wa.tick()
    assert len(rig.sent) == 2
    assert view(rig, batch['id'])['rows'][0]['reminder']['state'] == 'accepted'
    assert reminders(rig) == [scheduled]


def test_report_routes_require_login_csrf_and_local_access(rig):
    assert rig.client.post('/api/confirmed-whatsapp/imports', data={}).status_code == 403
    assert rig.client.get('/api/confirmed-whatsapp', headers={'Host': 'public.example.com'}).status_code == 403
    assert rig.client.post('/api/auth/logout', json={}, headers=rig.headers).status_code == 200
    assert rig.client.get('/api/confirmed-whatsapp').status_code == 401
