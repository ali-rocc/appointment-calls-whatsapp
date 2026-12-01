"""Explicit callbacks and admin overrides: real calls are always mocked."""
from io import BytesIO
import sqlite3
import time
import uuid
from urllib.parse import urlparse

import openpyxl
import pytest

from helpers import create_app, login, PASSWORD
from test_workflow import rig, upload, prepare, start, finish


def no_response(rig, index=0):
    hook = urlparse(rig.sent[index]['CallbackUrl']).path
    for event, state in [('timeout', 'closing'), ('hangup', 'terminated')]:
        assert rig.client.post(hook, data={'InquiryId':'inquiry-'+str(index+1), 'Event':event, 'ToState':state}).status_code == 204
    rig.worker.tick()


def cooldown(rig):
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        conn.execute('UPDATE calls SET created=?', (time.time()-25,))


def retry(rig, row, kind='no_response', reason='Patient requested another call'):
    return rig.client.post('/api/appointments/'+row['id']+'/retry',
                           json={'kind':kind, 'previous_call_id':row['call_id'], 'reason':reason}, headers=rig.headers)


def admin(rig, action='setup', pin='123456'):
    response = rig.client.post('/api/auth/login', json={'username':'testadmin', 'password':PASSWORD}, headers=rig.headers)
    if response.status_code == 200:
        rig.headers = {'X-CSRF-Token': response.json['csrf']}
    return response


def test_no_response_callback_preserves_history_and_deduplicates(rig):
    batch = prepare(rig, upload(rig)); start(rig, batch); no_response(rig)
    original = rig.worker.view(batch['id'])['rows'][0]
    assert original['can_callback']
    created = retry(rig, original)
    assert created.status_code == 201
    new = created.json['batch']
    assert new['state'] == 'review' and len(rig.sent) == 1
    assert new['rows'][0]['appointment_id'] == original['appointment_id']
    assert new['rows'][0]['audio_state'] == 'ready'
    assert retry(rig, original).json['batch']['id'] == new['id']
    assert not rig.worker.view(batch['id'])['rows'][0]['can_callback']
    start(rig, new)
    assert len(rig.sent) == 1  # Same-number cooldown is preserved.
    cooldown(rig); rig.worker.tick()
    assert len(rig.sent) == 2
    assert rig.sent[1]['InquiryUrl'] == rig.sent[0]['InquiryUrl']
    finish(rig, index=1, key='1'); rig.worker.tick()
    current = rig.worker.view(new['id'])['rows'][0]
    assert current['call']['patient_response'] == 'CONFIRMED'
    assert [a['call']['patient_response'] for a in current['attempts']] == ['NO_RESPONSE','CONFIRMED']
    assert not current['can_callback'] and current['can_admin_retry']
    book = openpyxl.load_workbook(BytesIO(rig.client.get('/api/batches/'+new['id']+'/export').data))
    assert book.sheetnames == ['نتائج الاتصالات']
    assert book.active['G7'].value == 'أكد الحضور'
    assert 'المحاولة 2' in book.active['G7'].comment.text
    original_report = openpyxl.load_workbook(BytesIO(rig.client.get('/api/batches/'+batch['id']+'/export').data))
    assert original_report.active['G7'].value == 'أكد الحضور'
    repeated = upload(rig)
    assert 'already_submitted' in repeated['rows'][0]['reasons']


def test_admin_can_repeat_confirmed_call_but_staff_cannot(rig):
    batch = prepare(rig, upload(rig)); start(rig, batch); finish(rig); rig.worker.tick()
    row = rig.worker.view(batch['id'])['rows'][0]
    assert retry(rig, row).json['error'] == 'retry_response_changed'
    users = rig.client.get('/api/users').json['users']
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        conn.execute("UPDATE operator_users SET role='staff' WHERE id=?", (users[0]['id'],))
    assert retry(rig, row, 'admin').status_code == 403
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        conn.execute("UPDATE operator_users SET role='admin' WHERE id=?", (users[0]['id'],))
    assert admin(rig).status_code == 200
    assert retry(rig, row, 'admin', '').status_code == 400
    new = retry(rig, row, 'admin', '=a literal reason').json['batch']
    assert new['rows'][0]['retry_kind'] == 'admin'
    cooldown(rig); start(rig, new); finish(rig, index=1, key='2'); rig.worker.tick()
    assert len(rig.sent) == 2
    original = rig.worker.view(batch['id'])['rows'][0]
    assert original['call']['patient_response'] == 'CONFIRMED'
    assert original['attempts'][1]['call']['patient_response'] == 'RESCHEDULE_REQUESTED'
    rig.client.post('/api/appointments/'+new['rows'][0]['id']+'/followup',
                    json={'note':'=a literal note', 'done':True}, headers=rig.headers)
    book = openpyxl.load_workbook(BytesIO(rig.client.get('/api/batches/'+batch['id']+'/export').data))
    assert book.active['I7'].value == '=a literal note'
    assert book.active['I7'].data_type == 's'
    assert book.active['H7'].value == 'تمت المتابعة'
    assert original['attempts'][1]['retry_reason'] == '=a literal reason'
    # Public call API cannot bypass duplicate prevention with invented retry flags.
    assert rig.client.post('/api/settings', json={'base_url':'maqsam.com', 'public_url':'https://calls.example.com',
        'source':'url', 'audio_url':rig.sent[0]['InquiryUrl']}, headers=rig.headers).status_code == 200
    response = rig.client.post('/api/calls', json={'phone':row['phone'], 'request_id':str(uuid.uuid4()),
        'mode':'appointment', 'appointment_ref':row['appointment_id'], 'menu_reviewed':True,
        'retry_of':row['call_id'], 'admin':True}, headers=rig.headers)
    assert response.status_code == 400 and 'already been submitted' in response.json['error']
    assert len(rig.sent) == 2


def test_active_and_uncertain_calls_need_completion_or_reconciliation(rig):
    batch = prepare(rig, upload(rig)); start(rig, batch)
    row = rig.worker.view(batch['id'])['rows'][0]
    assert admin(rig).status_code == 200
    assert retry(rig, row, 'admin').json['error'] == 'retry_call_active'
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        conn.execute("UPDATE calls SET status='unknown'")
    assert retry(rig, row, 'admin').json['error'] == 'reconcile_required'
    rig.client.post('/api/appointments/'+row['id']+'/followup',
                    json={'reconciled':True, 'note':'Checked Maqsam: ended'}, headers=rig.headers)
    assert retry(rig, row).json['error'] == 'retry_response_changed'
    assert retry(rig, row, 'admin').status_code == 201
    assert len(rig.sent) == 1


def test_late_confirmation_blocks_staff_retry_and_admin_can_authorize_draft(rig):
    batch = prepare(rig, upload(rig)); start(rig, batch); no_response(rig)
    row = rig.worker.view(batch['id'])['rows'][0]
    draft = retry(rig, row).json['batch']
    finish(rig, key='1')  # Late callback from the original attempt.
    response = rig.client.post('/api/batches/'+draft['id']+'/start',
                               json={'revision':draft['revision'], 'reviewed':True,'start_mode':'now'}, headers=rig.headers)
    assert response.json['error'] == 'retry_response_changed'
    admin(rig)
    approved = retry(rig, row, 'admin').json['batch']
    assert approved['id'] == draft['id'] and approved['revision'] > draft['revision']
    cooldown(rig); start(rig, approved)
    assert len(rig.sent) == 2


def test_late_confirmation_during_dispatch_prevents_submission(rig):
    batch = prepare(rig, upload(rig)); start(rig, batch); no_response(rig)
    row = rig.worker.view(batch['id'])['rows'][0]
    draft = retry(rig, row).json['batch']
    original_submit = rig.worker.submit
    def late_response(*args):
        finish(rig, key='1')
        return original_submit(*args)
    rig.worker.submit = late_response
    cooldown(rig); start(rig, draft)
    view = rig.worker.view(draft['id'])
    assert view['state'] == 'paused' and view['error'] == 'retry_response_changed'
    assert not view['rows'][0]['call_id']
    assert len(rig.sent) == 1
    assert not rig.client.get('/api/workflow').json['unresolved']


def test_retry_drafts_survive_restart_without_automatic_calls(rig):
    batch = prepare(rig, upload(rig)); start(rig, batch); no_response(rig)
    row = rig.worker.view(batch['id'])['rows'][0]
    draft = retry(rig, row).json['batch']
    restarted = create_app(rig.folder, transport=lambda *a, **k:pytest.fail('No automatic retry'))
    worker = restarted.extensions['workflow']; worker.tick()
    assert worker.view(draft['id'])['state'] == 'review'
    rig.headers = login(rig.client)
    # Reuploading archives drafts; the same callback button recovers its draft.
    upload(rig)
    recovered = retry(rig, row).json['batch']
    assert recovered['id'] == draft['id'] and recovered['state'] == 'review'
    assert len(rig.sent) == 1


def test_legacy_pin_route_no_longer_grants_privileges(rig):
    response = rig.client.post('/api/workflow/admin', json={'action':'unlock','pin':'123456'}, headers=rig.headers)
    assert response.status_code == 409
    assert rig.client.get('/api/workflow').json['admin_unlocked']


def test_rejected_request_is_not_a_staff_no_response_callback(rig):
    rig.provider['status_code'] = 429
    batch = prepare(rig, upload(rig)); start(rig, batch)
    row = rig.worker.view(batch['id'])['rows'][0]
    assert not row['can_callback']
    assert retry(rig, row).json['error'] == 'retry_response_changed'
    assert rig.client.post('/api/appointments/'+row['id']+'/retry',
                           json={'previous_call_id':row['call_id']}).status_code == 403


def test_callback_uses_current_message_settings_not_old_call_audio(rig):
    batch = prepare(rig, upload(rig)); start(rig, batch); no_response(rig)
    row = rig.worker.view(batch['id'])['rows'][0]
    assert rig.client.post('/api/workflow/profile', json={'clinic_ar':'New clinic', 'clinic_en':'New clinic'},
                           headers=rig.headers).status_code == 200
    draft = retry(rig, row).json['batch']
    assert draft['rows'][0]['audio_state'] == 'not_prepared'
    assert not draft['can_start']
    ready = prepare(rig, draft)
    cooldown(rig); start(rig, ready)
    assert len(rig.sent) == 2
    assert rig.sent[1]['InquiryUrl'] != rig.sent[0]['InquiryUrl']
