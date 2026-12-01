"""Extra Saturday messages use mock providers and a Riyadh clock throughout."""
import pytest
import requests

from app import create_app
from test_staff_confirmation import source_row, schedule
from test_whatsapp import rig, pilot, stamp, details, confirm, post, reminders, add_decision
from test_confirmed_whatsapp import upload as upload_confirmed, send as send_confirmed, view as confirmed_view
from test_importer import appointment


def saturday_jobs(rig):
    return [row for row in rig.client.get('/api/whatsapp').json['reminders']
            if row['purpose'] == 'saturday_reminder']


def saturday_details(**changes):
    return details(date='2026-10-03', **changes)


def restart(rig):
    replacement = create_app(rig.folder, transport=rig.phone_post, whatsapp_transport=rig.transport,
                             whatsapp_clock=lambda: rig.clock[0]).extensions['whatsapp']
    # Startup expires old staff sessions independently of the durable message queue.
    rig.client = rig.app.test_client()
    rig.headers = {'X-CSRF-Token': rig.client.get('/api/state').json['csrf']}
    return replacement


def test_queues_after_friday_cutoff_sends_same_template_saturday_noon_once(rig):
    pilot(rig)
    _, hook, event = confirm(rig, appointment=saturday_details())
    rig.clock[0] = stamp('2026-10-02', '16:59:59')
    rig.wa.tick()
    assert len(rig.sent) == 1 and not saturday_jobs(rig)
    friday = reminders(rig)[0]
    rig.clock[0] = stamp('2026-10-02', '17:00')
    rig.wa.tick()
    job = saturday_jobs(rig)[0]
    assert job['state'] == 'scheduled' and job['due'] == stamp('2026-10-03', '12:00')
    assert job['id'] != friday['id'] and job['appointment_key'] == friday['appointment_key']
    # Duplicate callbacks and repeated worker passes preserve both outbox slots.
    rig.client.post(hook, data=event)
    rig.wa.tick()
    rig.clock[0] = stamp('2026-10-03', '11:59:59')
    replacement = restart(rig)
    replacement.tick()
    assert len(rig.sent) == 1
    rig.clock[0] = stamp('2026-10-03', '12:00')
    replacement.tick()
    replacement.tick()
    restart(rig).tick()
    assert len(rig.sent) == 2 and rig.sent[0] == rig.sent[1]
    assert saturday_jobs(rig)[0]['state'] == 'accepted'
    assert reminders(rig)[0]['message_id'] == friday['message_id']


@pytest.mark.parametrize('day,eligible', [
    ('2026-09-28', True), ('2026-09-30', True), ('2026-10-01', True), ('2026-10-02', True), ('2026-10-03', False),
])
def test_all_confirmations_before_saturday_qualify(rig, day, eligible):
    pilot(rig)
    rig.clock[0] = max(rig.clock[0], stamp(day, '14:00'))
    identifier, _, _ = confirm(rig, appointment=saturday_details())
    with rig.wa.db() as conn:
        conn.execute('UPDATE calls SET created=?,decision_at=? WHERE id=?', (stamp(day, '14:00'), stamp(day, '14:00'), identifier))
    rig.clock[0] = stamp('2026-10-03', '14:01')
    rig.wa.tick()
    assert len(saturday_jobs(rig)) == len(rig.sent) == int(eligible)


def confirmed_saturday(rig, **changes):
    return upload_confirmed(rig, [appointment(Statu='مؤكد', Date='03/10/2026', Time='11:00',
                                             Mobile='0500000101', **changes)])


def test_approved_confirmed_report_repeats_same_message_at_noon_once(rig):
    pilot(rig)
    rig.clock[0] = stamp('2026-10-02', '12:00')
    batch = confirmed_saturday(rig)
    assert send_confirmed(rig, batch).json['queued'] == 1
    rig.wa.tick()
    original = confirmed_view(rig, batch['id'])['rows'][0]['reminder']
    assert len(rig.sent) == 1 and original['state'] == 'accepted'
    rig.clock[0] = stamp('2026-10-02', '17:00')
    rig.wa.tick()
    job = saturday_jobs(rig)[0]
    assert job['due'] == stamp('2026-10-03', '12:00') and job['dispatch_mode'] == 'scheduled'
    assert job['call_id'] is None and not reminders(rig)
    rig.clock[0] = stamp('2026-10-03', '11:59:59')
    replacement = restart(rig)
    replacement.tick()
    assert len(rig.sent) == 1
    rig.clock[0] = stamp('2026-10-03', '12:00')
    replacement.tick()
    restart(rig).tick()
    assert len(rig.sent) == 2 and rig.sent[0] == rig.sent[1]
    assert saturday_jobs(rig)[0]['state'] == 'accepted'
    assert confirmed_view(rig, batch['id'])['rows'][0]['reminder']['message_id'] == original['message_id']


def test_confirmed_upload_without_approval_does_not_enroll_saturday(rig):
    pilot(rig)
    confirmed_saturday(rig)
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    assert not rig.sent and not saturday_jobs(rig)


@pytest.mark.parametrize('booking_id', [False, True])
def test_both_workflows_share_one_saturday_message_even_with_different_booking_ids(rig, booking_id):
    pilot(rig)
    call_id, _, _ = confirm(rig, appointment=saturday_details())
    key = reminders(rig)[0]['appointment_key']
    if booking_id:
        with rig.wa.db() as conn:
            conn.execute("UPDATE calls SET appointment_ref='BOOKING-1' WHERE id=?", (call_id,))
            conn.execute("UPDATE whatsapp_reminders SET appointment_key='BOOKING-1' WHERE appointment_key=?", (key,))
    rig.clock[0] = stamp('2026-10-02', '12:00')
    batch = confirmed_saturday(rig)
    assert send_confirmed(rig, batch).json['queued'] == 1
    rig.wa.tick()
    assert len(rig.sent) == 2
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    restart(rig).tick()
    assert len(saturday_jobs(rig)) == 1 and len(rig.sent) == 3
    assert rig.sent[0] == rig.sent[1] == rig.sent[2]


def test_report_approval_added_after_saturday_send_cannot_create_another_repeat(rig):
    pilot(rig)
    call_id, _, _ = confirm(rig, appointment=saturday_details())
    key = reminders(rig)[0]['appointment_key']
    with rig.wa.db() as conn:
        conn.execute("UPDATE calls SET appointment_ref='BOOKING-1' WHERE id=?", (call_id,))
        conn.execute("UPDATE whatsapp_reminders SET appointment_key='BOOKING-1' WHERE appointment_key=?", (key,))
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    assert len(rig.sent) == 1
    batch = confirmed_saturday(rig)
    assert send_confirmed(rig, batch).json['queued'] == 1
    rig.wa.tick()
    rig.wa.tick()
    assert len(saturday_jobs(rig)) == 1 and len(rig.sent) == 2


@pytest.mark.parametrize('result', ['2', '3'])
@pytest.mark.parametrize('during_preflight', [False, True])
def test_newer_call_cancellation_blocks_report_saturday_repeat(rig, result, during_preflight):
    pilot(rig)
    batch = confirmed_saturday(rig)
    send_confirmed(rig, batch)
    rig.wa.tick()
    rig.clock[0] = stamp('2026-10-02', '17:00')
    rig.wa.tick()
    rig.clock[0] = stamp('2026-10-03', '12:00')
    def cancel():
        # Confirmed-report outbox has a name ID; the report's booking ID is A-1.
        add_decision(rig, 'A-1', result, rig.clock[0])
    if during_preflight:
        rig.provider['on_detail'] = cancel
    else:
        cancel()
    rig.wa.tick()
    assert len(rig.sent) == 1 and saturday_jobs(rig)[0]['suppressed']
    assert saturday_jobs(rig)[0]['state'] == 'cancelled'


def test_confirmed_saturday_obeys_automatic_switch_and_source_cancellation(rig):
    pilot(rig)
    batch = confirmed_saturday(rig)
    send_confirmed(rig, batch)
    original = confirmed_view(rig, batch['id'])['rows'][0]['reminder']
    # Keep the immediate job pending to exercise cancellation of its approval.
    with rig.wa.db() as conn:
        conn.execute('UPDATE whatsapp_reminders SET next_attempt=? WHERE id=?',
                     (stamp('2026-10-04'), original['id']))
    post(rig, '/enabled', {'enabled': False})
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    assert not rig.sent and saturday_jobs(rig)[0]['state'] == 'scheduled'
    assert post(rig, '/' + original['id'] + '/cancel', {'note': 'Stop these reminders'}).status_code == 200
    post(rig, '/enabled', {'enabled': True})
    rig.wa.tick()
    assert not rig.sent and saturday_jobs(rig)[0]['state'] == 'cancelled'


def test_combines_thursday_and_friday_patients_and_accepts_late_friday_callback(rig):
    pilot(rig)
    confirm(rig, appointment=saturday_details(patient_name='Thursday Patient'))
    rig.clock[0] = stamp('2026-10-02', '17:00')
    rig.wa.tick()
    assert len(saturday_jobs(rig)) == 1 and not rig.sent
    # A call started before cutoff can finish later Friday; its confirmation counts.
    rig.clock[0] = stamp('2026-10-02', '17:01')
    confirm(rig, appointment=saturday_details(patient_name='Friday Patient'))
    rig.wa.tick()
    assert len(saturday_jobs(rig)) == 2 and not rig.sent
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    assert len(rig.sent) == 2
    assert {row['appointment']['patient_name'] for row in saturday_jobs(rig)} == {'Thursday Patient', 'Friday Patient'}
    assert all(message['params']['BODY_{{2}}'] == '03/10/2026' for message in rig.sent)


@pytest.mark.parametrize('clock,sends,state', [('12:45', 1, 'accepted'), ('16:59:59', 1, 'accepted'), ('17:00', 0, 'expired')])
def test_saturday_recovery_and_exact_cutoff(rig, clock, sends, state):
    pilot(rig)
    confirm(rig, appointment=saturday_details(time='08:00'))
    rig.clock[0] = stamp('2026-10-02', '17:00')
    rig.wa.tick()
    rig.clock[0] = stamp('2026-10-03', clock)
    restart(rig).tick()
    assert len(rig.sent) == sends and saturday_jobs(rig)[0]['state'] == state
    assert reminders(rig)[0]['state'] == 'expired'  # Missed Friday does not prevent Saturday.
    rig.clock[0] = stamp('2026-10-04', '12:00')
    rig.wa.tick()
    assert len(rig.sent) == sends


@pytest.mark.parametrize('key', ['2', '3'])
@pytest.mark.parametrize('during_preflight', [False, True])
def test_newer_reschedule_or_decline_stops_saturday_even_after_friday_send(rig, key, during_preflight):
    pilot(rig)
    _, hook, event = confirm(rig, appointment=saturday_details())
    rig.clock[0] = stamp('2026-10-02', '12:00')
    rig.wa.tick()
    assert len(rig.sent) == 1
    rig.clock[0] = stamp('2026-10-02', '17:00')
    rig.wa.tick()
    rig.clock[0] = stamp('2026-10-03', '12:00')
    reference = saturday_jobs(rig)[0]['appointment_key']

    def cancel():
        add_decision(rig, reference, key, rig.clock[0])
        rig.client.post(hook, data=event)  # An older confirmation must not undo it.

    if during_preflight:
        rig.provider['on_detail'] = cancel
    else:
        cancel()
    rig.wa.tick()
    assert len(rig.sent) == 1
    assert saturday_jobs(rig)[0]['state'] == 'cancelled'
    assert saturday_jobs(rig)[0]['suppressed']
    assert reminders(rig)[0]['message_id']


@pytest.mark.parametrize('which', ['friday', 'saturday'])
def test_staff_cancellation_is_not_reenrolled(rig, which):
    pilot(rig)
    confirm(rig, appointment=saturday_details())
    rig.clock[0] = stamp('2026-10-02', '17:00')
    rig.wa.tick()
    job = (reminders(rig) if which == 'friday' else saturday_jobs(rig))[0]
    assert post(rig, '/' + job['id'] + '/cancel', {'note': 'Patient asked to stop reminders'}).status_code == 200
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    restart(rig).tick()
    assert not rig.sent and saturday_jobs(rig)[0]['state'] == 'cancelled'


def test_staff_confirmation_is_included_in_report_and_activity(rig):
    pilot(rig)
    source = source_row(rig, '2026-10-03')
    rig.clock[0] = stamp('2026-10-02', '15:00')
    response, _ = schedule(rig, source)
    assert response.status_code == 201
    rig.clock[0] = stamp('2026-10-02', '17:00')
    rig.wa.tick()
    report = rig.client.get('/api/whatsapp', query_string={'report': source['batch_id']}).json
    assert report['total'] == 2
    assert {row['purpose'] for row in report['reminders']} == {'reminder', 'saturday_reminder'}
    assert report['reports'][0]['message_count'] == 2
    with rig.wa.db() as conn:
        history = rig.app.extensions['workflow'].activity.summary(conn, source['appointment_id'])
    assert len(history['reminders']) == 2 and history['staff_confirmation']['source'] == 'patient_message'
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    assert len(rig.sent) == 1 and saturday_jobs(rig)[0]['state'] == 'accepted'


def test_manual_schedule_without_confirmation_does_not_qualify(rig):
    pilot(rig)
    confirm(rig, appointment=saturday_details())
    with rig.wa.db() as conn:
        conn.execute("UPDATE calls SET result=NULL,decision_at=NULL WHERE mode='appointment'")
        conn.execute("UPDATE whatsapp_reminders SET entry_source='manual' WHERE purpose='reminder'")
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    assert not rig.sent and not saturday_jobs(rig)


def test_extra_message_waits_for_automatic_sending_to_be_enabled(rig):
    pilot(rig)
    confirm(rig, appointment=saturday_details())
    assert post(rig, '/enabled', {'enabled': False}).status_code == 200
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    assert not rig.sent and saturday_jobs(rig)[0]['state'] == 'scheduled'
    assert post(rig, '/enabled', {'enabled': True}).status_code == 200
    rig.wa.tick()
    assert len(rig.sent) == 1


def test_uncertain_submission_survives_restart_without_duplicate(rig):
    pilot(rig)
    confirm(rig, appointment=saturday_details())
    rig.provider['send_error'] = requests.Timeout()
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    assert len(rig.sent) == 1 and saturday_jobs(rig)[0]['state'] == 'uncertain'
    rig.provider['send_error'] = None
    restart(rig).tick()
    rig.wa.tick()
    assert len(rig.sent) == 1 and saturday_jobs(rig)[0]['state'] == 'uncertain'


def test_saturday_retry_requires_review_and_uses_saturday_cutoff(rig):
    pilot(rig)
    confirm(rig, appointment=saturday_details())
    rig.provider['send_error'] = requests.Timeout()
    rig.clock[0] = stamp('2026-10-03', '12:00')
    rig.wa.tick()
    job = saturday_jobs(rig)[0]
    assert post(rig, '/' + job['id'] + '/retry', {'note': 'Checked'}).status_code == 400
    rig.clock[0] = stamp('2026-10-03', '16:59')
    assert post(rig, '/' + job['id'] + '/retry', {'note': 'No message in provider', 'no_message_created': True}).status_code == 200
    with rig.wa.db() as conn:
        conn.execute("UPDATE whatsapp_reminders SET state='blocked' WHERE id=?", (job['id'],))
    rig.clock[0] = stamp('2026-10-03', '17:00')
    assert post(rig, '/' + job['id'] + '/retry', {'note': 'Checked'}).status_code == 400
    assert saturday_jobs(rig)[0]['state'] == 'expired' and len(rig.sent) == 1
