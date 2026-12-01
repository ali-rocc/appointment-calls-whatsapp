from datetime import datetime
from io import BytesIO
import json
import sqlite3
from types import SimpleNamespace
from urllib.parse import urlparse
import uuid
import threading

import pytest
import requests

from helpers import create_app
from appointments import RIYADH
from clean_database import clean_database
from karzoun import Karzoun, ProviderError, endpoint, render_params, template_params, text_recipe
from test_importer import appointment, workbook


def stamp(day='2026-10-02', clock='11:59'):
    return datetime.fromisoformat(day + 'T' + clock).replace(tzinfo=RIYADH).timestamp()


@pytest.fixture
def rig(tmp_path, monkeypatch):
    current = [stamp('2026-10-01')]
    monkeypatch.setattr('time.time', lambda: current[0])
    calls, sent = [], []
    template = {'template_id': 'meta-123', 'name': 'appointment_reminder', 'language': 'ar',
                'status': 'APPROVED', 'parameter_format': 'POSITIONAL',
                'components': [{'type': 'BODY', 'text': 'مرحباً {{1}}، موعدك يوم {{2}} الساعة {{3}}'}]}
    provider = {'status': 'sent', 'send_error': None, 'query_error': None, 'on_detail': None, 'detail_error': None}

    def phone_post(_url, **kwargs):
        calls.append(kwargs['data'])
        return SimpleNamespace(status_code=200, text='inquiry-' + str(len(calls)))

    def whatsapp_post(_url, **kwargs):
        assert kwargs['headers']['x-app-token'] == 'private-test-token'
        assert kwargs['allow_redirects'] is False
        operation, variables = kwargs['json']['query'], kwargs['json']['variables']
        if 'whatsappSendTemplateMessage' in operation:
            assert isinstance(variables['params'], dict), 'Karzoun requires a keyed params object.'
            sent.append(variables)
            if provider['send_error']:
                error = provider['send_error']
                if isinstance(error, Exception):
                    raise error
                return SimpleNamespace(status_code=error.get('http', 200), json=lambda: error.get('body', {}))
            data = {'whatsappSendTemplateMessage': [{'_id': 'message-' + str(len(sent)),
                    'conversationId': 'conversation-1', 'origin': {'externalId': 'wa-1'},
                    'delivery': {'status': provider['status'], 'error': None}}]}
        elif 'whatsappGetMessageTemplateDetail' in operation:
            if provider['detail_error']:
                raise provider['detail_error']
            if provider['on_detail']:
                provider['on_detail']()
            data = {'whatsappGetMessageTemplateDetail': template.copy()}
        elif 'whatsappGetTemplates' in operation:
            data = {'whatsappGetTemplates': {'data': [template.copy()], 'pagination': {'hasNextPage': False}}}
        elif 'conversationMessage' in operation:
            if provider['query_error']:
                raise provider['query_error']
            data = {'conversationMessage': {'_id': variables['_id'], 'delivery': {'status': provider['status']}}}
        else:
            data = {'currentUser': {'_id': 'staff'}}
        return SimpleNamespace(status_code=200, json=lambda: {'data': data})

    folder = tmp_path / 'app'
    app = create_app(folder, transport=phone_post, whatsapp_transport=whatsapp_post, whatsapp_clock=lambda: current[0])
    app.config['TESTING'] = True
    client = app.test_client()
    headers = {'X-CSRF-Token': client.get('/api/state').json['csrf']}
    client.post('/api/settings', json={'base_url': 'maqsam.com', 'public_url': 'https://calls.example.com',
        'source': 'url', 'audio_url': 'https://audio.example.com/menu.mp3', 'access_key': 'test', 'access_secret': 'test'}, headers=headers)
    client.post('/api/workflow/profile', json={'clinic_ar': 'عيادة الاختبار', 'clinic_en': 'Test Clinic'}, headers=headers)
    wa = app.extensions['whatsapp']
    result = SimpleNamespace(app=app, client=client, headers=headers, wa=wa, folder=folder,
        clock=current, calls=calls, sent=sent, provider=provider, template=template, transport=whatsapp_post, phone_post=phone_post)
    configure(result)
    return result


def post(rig, path, body):
    return rig.client.post('/api/whatsapp' + path, json=body, headers=rig.headers)


def configure(rig):
    response = post(rig, '/settings', {'endpoint': 'https://clinic.karzoun.chat', 'integration_id': 'wa-integration', 'token': 'private-test-token'})
    assert response.status_code == 200, response.json
    response = post(rig, '/template', {'language': 'ar', 'template_id': 'meta-123',
        'mappings': {'body:1': 'first_name', 'body:2': 'date', 'body:3': 'time'}})
    assert response.status_code == 200, response.json


def details(**changes):
    # Ordinary appointment-day behavior uses Friday; Saturday is tested explicitly.
    item = {'patient_name': 'مراجع تجريبي', 'doctor': 'د. تجريبي', 'date': '2026-10-02', 'time': '11:00', 'language': 'ar'}
    item.update(changes)
    return item


def test_reminder_list_pages_and_search_are_read_only(rig):
    with rig.wa.db() as conn:
        for index in range(26):
            snapshot = json.dumps(details(patient_name=f'Patient {index}', phone='+966500000104', doctor='Doctor A'))
            conn.execute('''INSERT INTO whatsapp_reminders(id,appointment_key,snapshot,due,created,updated)
                VALUES (?,?,?,?,?,?)''', (f'reminder-{index}', f'appointment-{index}', snapshot, stamp(), index, index))
    pages = [rig.client.get('/api/whatsapp', query_string={'limit': 10, 'offset': n}).json for n in (0, 10, 20)]
    assert [len(page['reminders']) for page in pages] == [10, 10, 6]
    assert len({row['id'] for page in pages for row in page['reminders']}) == 26
    found = rig.client.get('/api/whatsapp', query_string={'search': 'patient 25', 'offset': 20, 'limit': 10}).json
    assert found['total'] == 1 and found['offset'] == 0 and found['reminders'][0]['id'] == 'reminder-25'
    assert rig.client.get('/api/whatsapp', query_string={'search': '%'}).json['total'] == 0
    assert rig.client.get('/api/whatsapp', query_string={'search': 'Doctor A'}).json['total'] == 26
    for key in ('limit', 'offset', 'friday_limit', 'friday_offset'):
        assert rig.client.get('/api/whatsapp', query_string={key: 'bad'}).status_code == 400
    assert not rig.sent and not rig.calls


def test_reminders_are_scoped_to_uploaded_reports_including_callback_confirmations(rig):
    with rig.wa.db() as conn:
        for index, identifier in enumerate(('old', 'new', 'callback', 'friday')):
            conn.execute("INSERT INTO batches(id,filename,created,target,report_dates,state) VALUES(?,?,?,'2026-10-02','[]','complete')",
                         (identifier, identifier+'.xlsx', index))
        for index in range(13):
            key = f'appointment-{index}'
            snapshot = json.dumps(details(patient_name=f'Patient {index:02}', phone='+966500000104'))
            conn.execute("INSERT INTO appointment_rows(id,batch_id,appointment_id,snapshot,reasons) VALUES(?,?,?,?,'[]')",
                         (f'row-{index}', 'old' if index == 0 else 'new', key, snapshot))
            conn.execute('INSERT INTO whatsapp_reminders(id,appointment_key,snapshot,due,created,updated) VALUES(?,?,?,?,?,?)',
                         (f'message-{index}', key, snapshot, stamp(), index, index))
        # Extra attempts and duplicate report rows must not become reports or duplicate messages.
        for identifier, report, kind in [('retry-row', 'callback', 'automatic'), ('friday-row', 'friday', 'saturday_reminder'), ('duplicate', 'old', None)]:
            conn.execute("INSERT INTO appointment_rows(id,batch_id,appointment_id,snapshot,reasons,retry_kind) VALUES(?,?,'appointment-0',?,'[]',?)",
                         (identifier, report, snapshot, kind))
        for identifier, purpose in [('standalone', 'reminder'), ('staff-test', 'test')]:
            conn.execute('INSERT INTO whatsapp_reminders(id,appointment_key,purpose,snapshot,due,created,updated) VALUES(?,?,?,?,?,1,1)',
                         (identifier, identifier, purpose, snapshot, stamp()))
        before = [tuple(row) for row in conn.execute('SELECT * FROM whatsapp_reminders ORDER BY id')]
    first = rig.client.get('/api/whatsapp?report=latest&limit=10').json
    assert first['selected_report'] == 'new' and first['total'] == 12 and len(first['reminders']) == 10
    assert {item['id']: item['message_count'] for item in first['reports']} == {'old': 1, 'new': 12}
    second = rig.client.get('/api/whatsapp?report=new&limit=10&offset=10').json
    assert len(second['reminders']) == 2 and len({row['id'] for page in (first, second) for row in page['reminders']}) == 12
    old = rig.client.get('/api/whatsapp?report=old').json
    assert [row['id'] for row in old['reminders']] == ['message-0']
    assert rig.client.get('/api/whatsapp?report=new&search=Patient%2000').json['total'] == 0
    assert rig.client.get('/api/whatsapp?report=all&search=Patient%2000').json['total'] == 1
    assert rig.client.get('/api/whatsapp?report=all').json['total'] == 15
    assert {row['id'] for row in rig.client.get('/api/whatsapp?report=unassigned').json['reminders']} == {'standalone', 'staff-test'}
    assert rig.client.get('/api/whatsapp?report=new&report_for=appointment-0').json['selected_report'] == 'old'
    assert rig.client.get('/api/whatsapp?report_for=standalone').json['selected_report'] == 'unassigned'
    assert rig.client.get('/api/whatsapp?report=deleted-report').json['selected_report'] == 'new'
    with rig.wa.db() as conn:
        assert [tuple(row) for row in conn.execute('SELECT * FROM whatsapp_reminders ORDER BY id')] == before
        conn.execute("INSERT INTO batches(id,filename,created,target,report_dates,state) VALUES('empty','empty.xlsx',99,'2026-10-02','[]','review')")
    empty = rig.client.get('/api/whatsapp?report=latest').json
    assert empty['selected_report'] == 'empty' and empty['total'] == 0
    assert not rig.calls and not rig.sent


def pilot(rig):
    response = post(rig, '/test', {'request_id': str(uuid.uuid4()), 'phone': '+966500000104', 'appointment': details()})
    assert response.status_code == 202, response.json
    assert response.json['reminder']['state'] == 'accepted'
    assert post(rig, '/enabled', {'enabled': True}).status_code == 200
    rig.sent.clear()
    return response.json['reminder']


def confirm(rig, key='1', appointment=None):
    identifier = str(uuid.uuid4())
    response = rig.client.post('/api/calls', json={'phone': '+966500000101', 'request_id': identifier,
        'mode': 'appointment', 'menu_reviewed': True, 'appointment': appointment or details()}, headers=rig.headers)
    assert response.status_code == 202, response.json
    hook = urlparse(rig.calls[-1]['CallbackUrl']).path
    event = {'InquiryId': 'inquiry-' + str(len(rig.calls)), 'ToState': 'closing', 'Event': 'valid-entry', 'Result': key}
    assert rig.client.post(hook, data=event).status_code == 204
    return identifier, hook, event


def reminders(rig):
    return [r for r in rig.client.get('/api/whatsapp').json['reminders'] if r['purpose'] == 'reminder']


def test_setup_preview_and_permissions_never_send_or_expose_token(rig):
    assert not rig.sent
    assert post(rig, '/connection-test', {}).status_code == 200
    assert rig.client.get('/api/whatsapp/templates?name=appointment_reminder').json['templates'][0]['slots']
    preview = post(rig, '/preview', {'appointment': details()})
    assert preview.json['text'] == 'مرحباً مراجع، موعدك يوم 02/10/2026 الساعة 11:00 ص'
    assert preview.json['params']['BODY_{{1}}'] == 'مراجع'
    assert not rig.sent
    assert b'private-test-token' not in rig.client.get('/api/whatsapp').data
    assert b'private-test-token' not in (rig.folder / 'calls.sqlite3').read_bytes()
    assert post(rig, '/enabled', {'enabled': True}).status_code == 400
    assert rig.client.post('/api/whatsapp/settings', json={}).status_code == 403
    assert rig.client.get('/api/whatsapp', headers={'Host': 'public.example.com'}).status_code == 403


@pytest.mark.parametrize('exception, message', [
    (requests.exceptions.ProxyError, 'network proxy'),
    (requests.exceptions.SSLError, 'certificate verification'),
    (requests.Timeout, 'timed out'),
    (requests.ConnectionError, 'DNS, network access'),
    (requests.RequestException, 'connection interrupted'),
])
@pytest.mark.parametrize('sending', [False, True])
def test_provider_network_errors_are_actionable_and_keep_submission_uncertainty(exception, message, sending):
    def unavailable(*args, **kwargs):
        raise exception('secret-token and private provider details')
    client = Karzoun({'endpoint': 'https://clinic.karzoun.chat'}, 'private-test-token', unavailable)
    with pytest.raises(ProviderError) as result:
        client.query('query { currentUser { _id } }', sending=sending)
    assert message in result.value.code
    assert result.value.uncertain is sending
    assert 'secret-token' not in result.value.code
    assert 'private provider details' not in result.value.code


def test_manual_confirmation_persists_and_sends_at_noon_even_before_appointment(rig):
    pilot(rig)
    _, hook, event = confirm(rig)
    reminder = reminders(rig)[0]
    assert reminder['due'] == stamp(clock='12:00')
    assert not rig.sent
    rig.wa.tick()
    assert not rig.sent
    rig.client.post(hook, data=event)
    rig.client.post(hook, data={**event, 'ToState': 'terminated'})
    assert len(reminders(rig)) == 1
    rig.clock[0] = stamp(clock='12:00')
    rig.wa.tick()
    rig.wa.tick()
    assert len(rig.sent) == 1
    assert rig.sent[0]['recipient'] == '+966500000101'
    assert reminders(rig)[0]['delivery_status'] == 'sent'
    history = rig.client.get('/api/workflow/history').json['rows'][0]
    assert history['call']['whatsapp']['id'] == reminder['id']


@pytest.mark.parametrize('key', ['2', '3', '9', ''])
def test_other_results_do_not_enroll(rig, key):
    confirm(rig, key)
    assert not reminders(rig)
    assert not rig.sent


def test_missing_manual_details_do_not_guess_tomorrow(rig):
    identifier = str(uuid.uuid4())
    result = rig.client.post('/api/calls', json={'phone': '+966500000101', 'request_id': identifier,
        'mode': 'appointment', 'menu_reviewed': True}, headers=rig.headers)
    assert result.status_code == 202
    hook = urlparse(rig.calls[-1]['CallbackUrl']).path
    rig.client.post(hook, data={'InquiryId': 'inquiry-1', 'ToState': 'closing', 'Result': '1'})
    assert not reminders(rig)
    rig.clock[0] += 21
    bad = rig.client.post('/api/calls', json={'phone': '+966500000101', 'request_id': str(uuid.uuid4()),
        'mode': 'appointment', 'menu_reviewed': True, 'appointment': details(date='bad')}, headers=rig.headers)
    assert bad.status_code == 400 and len(rig.calls) == 1


def test_other_appointment_dates_and_shared_number_are_distinct(rig):
    confirm(rig, appointment=details(date='2026-10-04'))
    rig.clock[0] += 21
    confirm(rig, appointment=details(patient_name='بديل تجريبي', date='2026-10-06'))
    assert sorted(r['due'] for r in reminders(rig)) == [stamp('2026-10-04', '12:00'), stamp('2026-10-06', '12:00')]


def test_day_one_confirmation_catches_up_before_cutoff_and_same_day_is_excluded(rig):
    pilot(rig)
    confirm(rig)
    rig.clock[0] = stamp(clock='16:30')
    rig.wa.tick()
    assert len(rig.sent) == 1
    rig.clock[0] += 21
    confirm(rig, appointment=details(patient_name='Late confirmation'))
    assert len(reminders(rig)) == 1


def test_staff_cancellation_and_disabled_setting_prevent_sending(rig):
    pilot(rig)
    _, hook, event = confirm(rig)
    row = reminders(rig)[0]
    assert post(rig, '/' + row['id'] + '/cancel', {'note': 'Staff cancellation test'}).status_code == 200
    rig.client.post(hook, data={**event, 'Event': 'hangup', 'ToState': 'terminated'})
    rig.clock[0] = stamp(clock='12:00')
    rig.wa.tick()
    assert not rig.sent and reminders(rig)[0]['state'] == 'cancelled'
    rig.clock[0] += 21
    confirm(rig, appointment=details(patient_name='بديل'))
    post(rig, '/enabled', {'enabled': False})
    rig.wa.tick()
    assert not rig.sent


def add_decision(rig, reference, key, when):
    identifier = str(uuid.uuid4())
    with rig.wa.lock, rig.wa.db() as conn:
        conn.execute("INSERT INTO calls(id,phone,created,status,result,token_hash,callbacks,mode,appointment_ref) VALUES(?,?,?,'terminated',?,'test',1,'appointment',?)",
                     (identifier, '+966500000101', when, key, reference))
        conn.execute('INSERT INTO manual_appointments VALUES(?,?)', (identifier, json.dumps(details())))
        rig.wa.sync_confirmation(conn, identifier)
    return identifier


def test_newer_cancellation_beats_late_older_confirmation(rig):
    pilot(rig)
    identifier, hook, event = confirm(rig)
    reference = rig.client.get('/api/calls').json['calls'][0]['appointment_ref']
    add_decision(rig, reference, '2', rig.clock[0] + 21)
    rig.client.post(hook, data={**event, 'Event': 'late-confirmation'})
    rig.clock[0] = stamp(clock='12:00'); rig.wa.tick()
    assert not rig.sent and reminders(rig)[0]['state'] == 'cancelled'


def test_later_no_response_does_not_erase_confirmation(rig):
    pilot(rig); confirm(rig)
    reference = rig.client.get('/api/calls').json['calls'][0]['appointment_ref']
    add_decision(rig, reference, None, rig.clock[0] + 21)
    rig.clock[0] = stamp(clock='12:00'); rig.wa.tick()
    assert len(rig.sent) == 1


def test_imported_appointment_uses_its_snapshot_and_survives_new_report(rig):
    pilot(rig)
    identifier = str(uuid.uuid4())
    with rig.wa.db() as conn:
        conn.execute("INSERT INTO batches(id,filename,created,target,report_dates,state) VALUES('batch','report.xlsx',?,'2026-10-02','[\"2026-10-02\"]','running')", (rig.clock[0],))
        conn.execute("INSERT INTO appointment_rows(id,batch_id,appointment_id,snapshot,reasons,call_id) VALUES('row','batch','booking-1',?,'[]',?)", (json.dumps(details()), identifier))
    response = rig.client.post('/api/calls', json={'phone': '+966500000101', 'request_id': identifier,
        'mode': 'appointment', 'appointment_ref': 'booking-1', 'menu_reviewed': True}, headers=rig.headers)
    assert response.status_code == 202
    hook = urlparse(rig.calls[-1]['CallbackUrl']).path
    assert rig.client.post(hook, data={'InquiryId': 'inquiry-1', 'ToState': 'closing', 'Result': '1'}).status_code == 204
    row = reminders(rig)[0]
    assert row['appointment']['date'] == '2026-10-02'
    result = rig.client.post('/api/imports', data={'file': (BytesIO(workbook([appointment()])), 'new-report.xlsx')}, headers=rig.headers)
    assert result.status_code == 201
    assert reminders(rig)[0]['id'] == row['id'] and reminders(rig)[0]['state'] == 'scheduled'
    rig.clock[0] = stamp(clock='12:00'); rig.wa.tick()
    assert len(rig.sent) == 1


def test_cancellation_during_preflight_prevents_send(rig):
    pilot(rig); confirm(rig)
    row = reminders(rig)[0]
    # Staff controls refuse to cancel an in-flight submission, but a newer keypad decision
    # can suppress it while the read-only template check is still running.
    def cancel_during_read():
        with rig.wa.lock, rig.wa.db() as conn:
            conn.execute('UPDATE whatsapp_reminders SET suppressed=1 WHERE id=?', (row['id'],))
    rig.provider['on_detail'] = cancel_during_read
    rig.clock[0] = stamp(clock='12:00'); rig.wa.tick()
    assert not rig.sent and reminders(rig)[0]['state'] == 'cancelled'


def test_concurrent_dispatch_claims_submit_only_once(rig):
    pilot(rig); confirm(rig)
    row = reminders(rig)[0]
    rig.clock[0] = stamp(clock='12:00')
    threads = [threading.Thread(target=rig.wa._dispatch, args=(row['id'],)) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive()
    assert len(rig.sent) == 1


def test_midnight_during_preflight_expires_without_sending_next_day(rig):
    pilot(rig); confirm(rig)
    rig.clock[0] = stamp(clock='16:59')
    rig.provider['on_detail'] = lambda: rig.clock.__setitem__(0, stamp(clock='17:00'))
    rig.wa.tick()
    assert not rig.sent and reminders(rig)[0]['state'] == 'expired'


def test_token_change_invalidates_successful_pilot(rig):
    pilot(rig)
    rig.wa.token = 'different-token'
    assert rig.wa.public_config()['pilot_ready']['ar'] is False
    assert post(rig, '/enabled', {'enabled': True}).status_code == 400


def test_restart_recovers_schedule_and_uncertain_submission_without_resend(rig):
    pilot(rig)
    confirm(rig)
    replacement = create_app(rig.folder, transport=rig.phone_post, whatsapp_transport=rig.transport,
                             whatsapp_clock=lambda: rig.clock[0])
    rig.clock[0] = stamp(clock='15:00')
    replacement.extensions['whatsapp'].tick()
    assert len(rig.sent) == 1
    with sqlite3.connect(rig.folder / 'calls.sqlite3') as conn:
        conn.execute("UPDATE whatsapp_reminders SET state='submitting',message_id=NULL WHERE purpose='reminder'")
    again = create_app(rig.folder, whatsapp_transport=rig.transport, whatsapp_clock=lambda: rig.clock[0])
    again.extensions['whatsapp'].tick()
    assert len(rig.sent) == 1
    saved = [r for r in again.test_client().get('/api/whatsapp').json['reminders'] if r['purpose'] == 'reminder']
    assert saved[0]['state'] == 'uncertain'


@pytest.mark.parametrize('failure', [requests.Timeout(), {'http': 500}, {'body': {'data': {'whatsappSendTemplateMessage': []}}},
    {'body': {'errors': [{'message': 'private provider text', 'extensions': {'code': 'INTERNAL_SERVER_ERROR'}}]}}])
def test_uncertain_submissions_never_automatically_retry(rig, failure):
    pilot(rig)
    confirm(rig)
    rig.provider['send_error'] = failure
    rig.clock[0] = stamp(clock='12:00')
    rig.wa.tick(); rig.clock[0] += 600; rig.wa.tick()
    row = reminders(rig)[0]
    assert len(rig.sent) == 1 and row['state'] == 'uncertain'
    assert post(rig, '/' + row['id'] + '/retry', {'note': 'Checked'}).status_code == 400
    assert post(rig, '/' + row['id'] + '/retry', {'note': 'Checked provider: no message created', 'no_message_created': True}).status_code == 200
    assert 'private provider text' not in row['error']


def test_known_rate_limit_retries_are_bounded(rig):
    pilot(rig); confirm(rig)
    rig.provider['send_error'] = {'http': 429}
    rig.clock[0] = stamp(clock='12:00')
    for _ in range(4):
        rig.wa.tick(); rig.clock[0] += 1000
    assert len(rig.sent) == 3
    assert reminders(rig)[0]['state'] == 'blocked'


def test_template_changes_and_cancellation_during_preflight_block_submission(rig):
    pilot(rig); confirm(rig)
    rig.template['components'] = [{'type': 'BODY', 'text': 'Changed'}]
    rig.clock[0] = stamp(clock='12:00')
    rig.wa.tick()
    assert not rig.sent and reminders(rig)[0]['state'] == 'blocked'


def test_test_request_id_is_idempotent_and_failed_pilot_cannot_enable(rig):
    body = {'request_id': str(uuid.uuid4()), 'phone': '+966500000104', 'appointment': details()}
    rig.provider['status'] = 'failed'
    first = post(rig, '/test', body)
    second = post(rig, '/test', body)
    assert first.json['reminder']['id'] == second.json['reminder']['id'] and len(rig.sent) == 1
    assert post(rig, '/enabled', {'enabled': True}).status_code == 400


def test_sending_pilot_requires_sent_status_and_configuration_change_disables(rig):
    rig.provider['status'] = 'sending'
    response = post(rig, '/test', {'request_id': str(uuid.uuid4()), 'phone': '+966500000104', 'appointment': details()})
    assert response.status_code == 202
    assert post(rig, '/enabled', {'enabled': True}).status_code == 400
    rig.provider['status'] = 'sent'
    post(rig, '/' + response.json['reminder']['id'] + '/check', {})
    assert post(rig, '/enabled', {'enabled': True}).status_code == 200
    updated = post(rig, '/settings', {'endpoint': 'https://other-clinic.karzoun.chat', 'integration_id': 'new-integration', 'token': ''})
    assert updated.json['settings']['enabled'] is False
    assert updated.json['settings']['templates'] == {}


def test_existing_confirmation_enrollment_is_explicit_and_rechecked(rig):
    identifier, _, _ = confirm(rig)
    with rig.wa.db() as conn:
        conn.execute("DELETE FROM whatsapp_reminders WHERE purpose='reminder'")
    candidates = rig.client.get('/api/whatsapp/enrollment').json['appointments']
    assert len(candidates) == 1 and candidates[0]['call_id'] == identifier
    assert not reminders(rig)
    assert post(rig, '/enrollment', {'call_ids': [identifier]}).status_code == 200
    assert len(reminders(rig)) == 1
    assert post(rig, '/enrollment', {'call_ids': [identifier]}).status_code == 400
    assert len(reminders(rig)) == 1


def test_greeting_test_with_key_one_never_enrolls(rig):
    response = rig.client.post('/api/calls', json={'phone': '+966500000101', 'request_id': str(uuid.uuid4()),
        'mode': 'test', 'appointment_ref': 'greeting'}, headers=rig.headers)
    assert response.status_code == 202
    hook = urlparse(rig.calls[-1]['CallbackUrl']).path
    assert rig.client.post(hook, data={'InquiryId': 'inquiry-1', 'ToState': 'terminated', 'Result': '1'}).status_code == 204
    assert not reminders(rig)


def start_confirmation_test(rig, **changes):
    payload = {'phone': '+966500000104', 'request_id': str(uuid.uuid4()), 'mode': 'appointment',
               'menu_reviewed': True, 'whatsapp_confirmation_test': True,
               'appointment': details(date='2026-10-04')}
    payload.update(changes)
    response = rig.client.post('/api/calls', json=payload, headers=rig.headers)
    return response, payload


def test_call_confirmation_queues_one_immediate_staff_message_with_automatic_reminders_off(rig):
    response, payload = start_confirmation_test(rig)
    assert response.status_code == 202, response.json
    call = response.json['call']
    assert call['whatsapp_confirmation_test'] is True
    assert call['whatsapp']['state'] == 'waiting_confirmation'
    assert not rig.wa.config()['enabled']
    rig.wa.tick()
    assert not rig.sent
    hook = urlparse(rig.calls[-1]['CallbackUrl']).path
    event = {'InquiryId': 'inquiry-1', 'Event': 'valid-entry', 'ToState': 'closing', 'Result': '1'}
    assert rig.client.post(hook, data=event).status_code == 204
    assert not rig.sent  # Callback commits the outbox; worker performs the network request.
    saved = rig.client.get('/api/calls').json['calls'][0]['whatsapp']
    assert saved['state'] == 'scheduled' and saved['due'] == rig.clock[0]
    assert not reminders(rig)
    rig.wa.tick()
    assert len(rig.sent) == 1 and rig.sent[0]['recipient'] == payload['phone']
    assert rig.client.get('/api/whatsapp/enrollment').json['appointments'] == []
    assert not rig.wa.config()['enabled']
    assert rig.wa.public_config()['pilot_ready']['ar'] is True
    rig.client.post(hook, data=event)
    rig.client.post(hook, data={**event, 'ToState': 'terminated'})
    rig.wa.tick()
    assert len(rig.sent) == 1 and not reminders(rig)
    replay = rig.client.post('/api/calls', json=payload, headers=rig.headers)
    assert replay.status_code == 200 and len(rig.calls) == 1


@pytest.mark.parametrize('key', ['2', '3', None])
def test_call_test_requires_key_one_and_does_not_send_on_other_outcomes(rig, key):
    response, _ = start_confirmation_test(rig)
    assert response.status_code == 202
    hook = urlparse(rig.calls[-1]['CallbackUrl']).path
    event = {'InquiryId': 'inquiry-1', 'ToState': 'terminated', 'Event': 'timeout' if key is None else 'valid-entry'}
    if key:
        event['Result'] = key
    assert rig.client.post(hook, data=event).status_code == 204
    assert rig.client.get('/api/calls').json['calls'][0]['whatsapp']['state'] == 'cancelled'
    rig.wa.tick()
    assert not rig.sent and not reminders(rig)


def test_call_test_cannot_start_without_saved_template_or_menu_review(rig):
    response, _ = start_confirmation_test(rig, menu_reviewed=False)
    assert response.status_code == 400 and not rig.calls
    config = rig.wa.settings()
    config['whatsapp']['templates'] = {}
    rig.wa.save_settings(config)
    response, _ = start_confirmation_test(rig)
    assert response.status_code == 400 and not rig.calls
    response, _ = start_confirmation_test(rig, mode='test')
    assert response.status_code == 400 and not rig.calls


def test_call_test_replay_cannot_change_details_or_turn_into_appointment_reminder(rig):
    response, payload = start_confirmation_test(rig)
    assert response.status_code == 202
    changed = {**payload, 'appointment': details(patient_name='Someone else', date='2026-10-04')}
    assert rig.client.post('/api/calls', json=changed, headers=rig.headers).status_code == 400
    assert rig.client.post('/api/calls', json={**payload, 'whatsapp_confirmation_test': False}, headers=rig.headers).status_code == 400
    assert len(rig.calls) == 1


def test_queued_call_test_survives_restart_and_ambiguous_submission_never_retries(rig):
    response, _ = start_confirmation_test(rig)
    hook = urlparse(rig.calls[-1]['CallbackUrl']).path
    rig.client.post(hook, data={'InquiryId': 'inquiry-1', 'ToState': 'closing', 'Result': '1'})
    rig.provider['send_error'] = requests.Timeout()
    restarted = create_app(rig.folder, transport=rig.phone_post, whatsapp_transport=rig.transport, whatsapp_clock=lambda: rig.clock[0])
    restarted.extensions['whatsapp'].token = 'private-test-token'
    restarted.extensions['whatsapp'].tick()
    row = restarted.test_client().get('/api/calls').json['calls'][0]['whatsapp']
    assert row['state'] == 'uncertain' and len(rig.sent) == 1
    restarted.extensions['whatsapp'].tick()
    assert len(rig.sent) == 1


def test_export_adds_arabic_whatsapp_status_when_reminders_exist(rig):
    from openpyxl import load_workbook
    from response_export import build_response_export
    confirm(rig)
    history = rig.app.extensions['workflow'].call_history()
    sheet = load_workbook(build_response_export(history)).active
    assert sheet['J5'].value == 'حالة واتساب'
    assert 'مجدول' in sheet['J7'].value and '12:00' in sheet['J7'].value


def test_delivery_tracking_errors_never_resend_and_seen_means_read(rig):
    pilot(rig); confirm(rig)
    rig.clock[0] = stamp(clock='12:00'); rig.wa.tick()
    row = reminders(rig)[0]
    rig.provider['query_error'] = requests.Timeout()
    post(rig, '/' + row['id'] + '/check', {})
    assert reminders(rig)[0]['tracking_error']
    assert len(rig.sent) == 1
    rig.provider['query_error'] = None
    rig.provider['status'] = 'seen'
    post(rig, '/' + row['id'] + '/check', {})
    assert reminders(rig)[0]['delivery_status'] == 'seen'
    assert reminders(rig)[0]['next_check'] is None
    assert len(rig.sent) == 1


def test_cleanup_includes_reminders_and_blocks_active_submissions(rig):
    confirm(rig)
    with sqlite3.connect(rig.folder / 'calls.sqlite3') as conn:
        conn.execute("UPDATE calls SET status='terminated'")
        conn.execute("UPDATE whatsapp_reminders SET state='submitting'")
    with pytest.raises(ValueError, match='WhatsApp'):
        clean_database(rig.folder)
    with sqlite3.connect(rig.folder / 'calls.sqlite3') as conn:
        conn.execute("UPDATE whatsapp_reminders SET state='scheduled'")
    backup, counts = clean_database(rig.folder)
    assert counts['whatsapp_reminders'] == 1 and counts['manual_appointments'] == 1
    with sqlite3.connect(backup) as conn:
        assert conn.execute('SELECT count(*) FROM whatsapp_reminders').fetchone()[0] == 1


@pytest.mark.parametrize('url', ['http://clinic.karzoun.chat', 'https://127.0.0.1/graphql',
    'https://clinic.karzoun.chat.evil.com', 'https://user:pass@clinic.karzoun.chat', 'https://clinic.karzoun.chat/other'])
def test_tenant_endpoint_rejects_unsafe_or_wrong_addresses(url):
    with pytest.raises(ValueError):
        endpoint(url)


def test_recipes_expand_only_known_fields_and_support_custom_shapes():
    assert endpoint('https://clinic.api.karzoun.chat/graphql') == 'https://clinic.api.karzoun.chat/graphql'
    assert render_params({'body': ['{{first_name}}', '{{date}}']}, {'first_name': 'Patient', 'date': '03/10/2026'}) == {'body': ['Patient', '03/10/2026']}
    with pytest.raises(ValueError):
        render_params('{{unknown}}', {})


def test_staff_send_uses_karzoun_mapping_keys_not_meta_components(rig):
    rig.template['mapping'] = [{'name': 'BODY_{{' + str(i) + '}}'} for i in range(1, 4)]
    configure(rig)
    response = post(rig, '/test', {'request_id': str(uuid.uuid4()), 'phone': '+966500000104', 'appointment': details()})
    assert response.json['reminder']['state'] == 'accepted'
    assert rig.sent[0]['params'] == {'BODY_{{1}}': 'مراجع', 'BODY_{{2}}': '02/10/2026', 'BODY_{{3}}': '11:00 ص'}


@pytest.mark.parametrize('recipe', [[], {}, None, {'BODY_{{1}}': ''},
    {'BODY_{{1}}': '   ', 'BODY_{{2}}': 'date', 'BODY_{{3}}': 'time'},
    [{'type': 'body', 'parameters': [{'type': 'text'}] * 3}]])
def test_invalid_custom_parameters_are_rejected_before_save_or_send(rig, recipe):
    saved = rig.wa.config()
    response = post(rig, '/template', {'language': 'ar', 'template_id': 'meta-123',
        'custom_recipe': True, 'recipe': recipe})
    assert response.status_code == 400
    assert rig.wa.config() == saved
    assert not rig.sent


def test_legacy_custom_text_recipe_is_converted_and_preview_matches_actual_values(rig):
    recipe = [{'type': 'body', 'parameters': [
        {'type': 'text', 'text': '{{doctor}}'}, {'type': 'text', 'text': '{{weekday}}'},
        {'type': 'text', 'text': '{{date}}'}]}]
    response = post(rig, '/template', {'language': 'ar', 'template_id': 'meta-123',
        'custom_recipe': True, 'recipe': recipe,
        'mappings': {'body:1': 'first_name', 'body:2': 'date', 'body:3': 'time'}})
    assert response.status_code == 200, response.json
    assert rig.wa.config()['templates']['ar']['custom_recipe'] is True
    preview = post(rig, '/preview', {'appointment': details(date='2026-10-07')})
    assert preview.json['params'] == {'BODY_{{1}}': 'د. تجريبي', 'BODY_{{2}}': 'الأربعاء', 'BODY_{{3}}': '07/10/2026'}
    assert preview.json['text'] == 'مرحباً د. تجريبي، موعدك يوم الأربعاء الساعة 07/10/2026'
    assert not rig.sent


def test_template_without_variables_sends_empty_keyed_parameters(rig):
    rig.template['components'] = [{'type': 'BODY', 'text': 'تذكير بموعدك اليوم'}]
    response = post(rig, '/template', {'language': 'ar', 'template_id': 'meta-123', 'mappings': {}})
    assert response.status_code == 200
    assert post(rig, '/preview', {'appointment': details()}).json['params'] == {}
    pilot(rig)
    # pilot clears its send log; run one more explicit staff test.
    response = post(rig, '/test', {'request_id': str(uuid.uuid4()), 'phone': '+966500000104', 'appointment': details()})
    assert response.json['reminder']['state'] == 'accepted'
    assert rig.sent[0]['params'] == {}


def test_arabic_template_registered_with_english_locale_uses_arabic_weekday(rig):
    rig.template.update(language='en', components=[{'type': 'BODY', 'text': 'موعد {{1}} يوم {{2}} بتاريخ {{3}}'}])
    response = post(rig, '/template', {'language': 'en', 'template_id': 'meta-123',
        'mappings': {'body:1': 'patient_name', 'body:2': 'weekday', 'body:3': 'date'}})
    assert response.status_code == 200
    preview = post(rig, '/preview', {'appointment': details(language='en', date='2026-10-07')})
    assert preview.json['locale'] == 'en'
    assert preview.json['text'] == 'موعد مراجع تجريبي يوم الأربعاء بتاريخ 07/10/2026'


@pytest.mark.parametrize('value_language,time,expected', [
    ('ar', '17:00', 'الأربعاء الساعة 5:00 م'),
    ('ar', '00:15', 'الأربعاء الساعة 12:15 ص'),
    ('ar', '12:30', 'الأربعاء الساعة 12:30 م'),
    ('en', '17:00', 'Wednesday at 5:00 PM'),
    ('en', '00:15', 'Wednesday at 12:15 AM'),
    ('en', '12:30', 'Wednesday at 12:30 PM'),
])
def test_weekday_and_time_share_one_of_four_template_parameters(rig, value_language, time, expected):
    rig.template.update(language='en', components=[{'type': 'BODY',
        'text': 'الموعد: {{1}} يوم {{2}} بتاريخ {{3}} مع {{4}}'}],
        mapping=[{'name': 'BODY_{{' + str(i) + '}}'} for i in range(1, 5)])
    response = post(rig, '/template', {'language': 'en', 'template_id': 'meta-123',
        'value_language': value_language,
        'mappings': {'body:1': 'patient_name', 'body:2': 'weekday_time', 'body:3': 'date', 'body:4': 'doctor'}})
    assert response.status_code == 200, response.json
    appointment = details(language='en', date='2026-10-07', time=time)
    preview = post(rig, '/preview', {'appointment': appointment})
    params = preview.json['params']
    assert set(params) == {'BODY_{{' + str(i) + '}}' for i in range(1, 5)}
    assert params['BODY_{{2}}'] == expected
    assert params['BODY_{{1}}'] == 'مراجع تجريبي'
    assert params['BODY_{{3}}'] == '07/10/2026'
    assert params['BODY_{{4}}'] == 'د. تجريبي'
    assert expected in preview.json['text']
    assert not rig.sent
    response = post(rig, '/test', {'request_id': str(uuid.uuid4()), 'phone': '+966500000104', 'appointment': appointment})
    assert response.json['reminder']['state'] == 'accepted'
    assert rig.sent[0]['params'] == params


def test_header_and_named_body_use_provider_mapping_names():
    template = {'parameter_format': 'NAMED', 'components': [
        {'type': 'HEADER', 'format': 'TEXT', 'text': 'Hello {{name}}'},
        {'type': 'BODY', 'text': 'Day {{day}}'}],
        'mapping': [{'name': 'HEADER_TEXT'}, {'name': 'BODY_{{day}}'}]}
    recipe = text_recipe(template, {'header:name': 'first_name', 'body:day': 'weekday'})
    assert template_params(template, recipe, {'first_name': 'Patient', 'weekday': 'Wednesday'}) == {
        'HEADER_TEXT': 'Patient', 'BODY_{{day}}': 'Wednesday'}


def test_missing_text_provider_error_is_actionable_without_exposing_private_text(rig):
    rig.provider['send_error'] = {'body': {'errors': [{'message': '(#131008) Required parameter is missing: private-test-token'}]}}
    response = post(rig, '/test', {'request_id': str(uuid.uuid4()), 'phone': '+966500000104', 'appointment': details()})
    assert response.json['reminder']['state'] == 'uncertain'
    assert 'missing template text (131008)' in response.json['reminder']['error']
    assert 'private-test-token' not in response.json['reminder']['error']
    rig.wa.tick()
    assert len(rig.sent) == 1
