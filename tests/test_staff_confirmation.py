from datetime import datetime
from io import BytesIO
import json
import uuid

import pytest

from helpers import create_app, login, PASSWORD
from test_whatsapp import rig, pilot, stamp
from test_importer import appointment, workbook
from test_workflow import rig as workflow_rig
from test_retry_scheduler import begin
from test_retries import no_response


def source_row(rig, day='2026-10-02'):
    report = rig.client.post('/api/imports', data={'file': (BytesIO(workbook([
        appointment('', Date=datetime.fromisoformat(day))])), 'appointments.xlsx')}, headers=rig.headers)
    assert report.status_code == 201, report.json
    row = report.json['batch']['rows'][0]
    identifier = str(uuid.uuid4())
    result = rig.client.post('/api/calls', json={'phone': row['phone'], 'request_id': identifier,
        'mode': 'appointment', 'menu_reviewed': True, 'appointment_ref': row['appointment_id'],
        'appointment': {key: row[key] for key in ('patient_name','doctor','date','time','language')}}, headers=rig.headers)
    assert result.status_code == 202, result.json
    with rig.wa.db() as conn:
        conn.execute('UPDATE appointment_rows SET call_id=? WHERE id=?', (identifier, row['id']))
        conn.execute("UPDATE calls SET status='terminated',ended_at=? WHERE id=?", (rig.clock[0], identifier))
    return rig.app.extensions['workflow'].view(row['batch_id'])['rows'][0]


def path(row):
    return '/api/appointments/' + row['id'] + '/confirm-whatsapp'


def schedule(rig, row, **changes):
    preview = rig.client.get(path(row))
    assert preview.status_code == 200, preview.json
    payload = {'source': 'patient_message', 'note': 'Patient confirmed by text',
               'confirmed': True, 'revision': preview.json['revision']}
    payload.update(changes)
    return rig.client.post(path(row), json=payload, headers=rig.headers), payload


def test_external_confirmation_schedules_once_preserves_calls_and_survives_restart(rig):
    pilot(rig)
    row = source_row(rig)
    with rig.wa.db() as conn:
        before_calls = [tuple(c) for c in conn.execute('SELECT * FROM calls')]
    response, payload = schedule(rig, row)
    assert response.status_code == 201, response.json
    reminder = response.json['reminder']
    assert reminder['due'] == stamp('2026-10-02','12:00')
    assert reminder['state'] == 'scheduled'
    assert reminder['staff_confirmation']['source'] == 'patient_message'
    assert reminder['staff_confirmation']['staff_name'] == 'Test Administrator'
    assert not rig.sent
    assert rig.client.post(path(row), json=payload, headers=rig.headers).json['reminder']['id'] == reminder['id']
    current = rig.app.extensions['workflow'].view(row['batch_id'])['rows'][0]
    assert current['followup_done'] == 1 and current['can_callback'] is False
    assert current['call']['patient_response'] == 'NO_RESPONSE'
    with rig.wa.db() as conn:
        assert [tuple(c) for c in conn.execute('SELECT * FROM calls')] == before_calls
    restarted = create_app(rig.folder, transport=rig.phone_post, whatsapp_transport=rig.transport,
                           whatsapp_clock=lambda: rig.clock[0])
    rig.clock[0] = stamp('2026-10-02','12:00')
    restarted.extensions['whatsapp'].tick()
    restarted.extensions['whatsapp'].tick()
    assert len(rig.sent) == 1


def test_explicit_confirmation_and_current_preview_are_required(rig):
    row = source_row(rig)
    response, payload = schedule(rig, row, confirmed=False)
    assert response.status_code == 400
    payload.update(confirmed=True, revision='stale')
    assert rig.client.post(path(row), json=payload, headers=rig.headers).status_code == 400
    payload['source'] = 'untrusted'
    assert rig.client.post(path(row), json=payload, headers=rig.headers).status_code == 400
    assert rig.client.post(path(row), json=payload).status_code == 403
    assert not rig.sent
    with rig.wa.db() as conn:
        assert conn.execute("SELECT count(*) FROM whatsapp_reminders WHERE purpose='reminder'").fetchone()[0] == 0


@pytest.mark.parametrize('day,now,due,allowed', [
    ('2026-10-02','2026-10-02T11:59','2026-10-02T12:00',True),
    ('2026-10-02','2026-10-02T16:59','2026-10-02T12:00',True),
    ('2026-10-02','2026-10-02T17:00',None,False),
    ('2026-10-03','2026-10-02T10:00','2026-10-02T12:00',True),
    ('2026-10-03','2026-10-03T09:00',None,False),
])
def test_manual_confirmation_uses_existing_noon_saturday_and_cutoff_rules(rig, day, now, due, allowed):
    row = source_row(rig, day)
    rig.clock[0] = stamp(*now.split('T'))
    preview = rig.client.get(path(row))
    assert preview.status_code == (200 if allowed else 400)
    if allowed:
        response, _ = schedule(rig, row)
        assert response.status_code == 201
        assert response.json['reminder']['due'] == stamp(*due.split('T'))
        assert rig.wa.config()['enabled'] is False
    else:
        assert preview.json['error'] == 'staff_whatsapp_window_closed'
    assert not rig.sent


def test_old_late_callback_cannot_undo_staff_confirmation_but_new_call_can(rig):
    row = source_row(rig)
    assert schedule(rig, row)[0].status_code == 201
    with rig.wa.db() as conn:
        conn.execute("UPDATE calls SET result='2',decision_at=? WHERE id=?", (rig.clock[0]+1,row['call_id']))
        rig.wa.sync_confirmation(conn, row['call_id'])
        existing = conn.execute("SELECT * FROM whatsapp_reminders WHERE purpose='reminder'").fetchone()
        assert existing['state'] == 'scheduled' and not existing['suppressed']
        newer = str(uuid.uuid4())
        conn.execute("INSERT INTO calls(id,phone,created,status,mode,appointment_ref,result,decision_at,token_hash,callbacks) VALUES(?,?,?,'terminated','appointment',?,'3',?,'test',1)",
                     (newer,row['phone'],rig.clock[0]+2,row['appointment_id'],rig.clock[0]+3))
        rig.wa.sync_confirmation(conn, newer)
        existing = conn.execute("SELECT * FROM whatsapp_reminders WHERE purpose='reminder'").fetchone()
        assert existing['state'] == 'cancelled' and existing['suppressed']
        assert json.loads(existing['staff_confirmation'])['superseded_by'] == newer
    assert not rig.sent


@pytest.mark.parametrize('state', ['submitting','submitted','awaiting-entry','closing','unknown'])
def test_active_and_unreconciled_calls_cannot_be_manually_scheduled(rig,state):
    row = source_row(rig)
    with rig.wa.db() as conn:
        conn.execute('UPDATE calls SET status=? WHERE id=?',(state,row['call_id']))
    assert rig.client.get(path(row)).status_code == 400


def test_existing_sent_or_uncertain_message_cannot_be_duplicated(rig):
    pilot(rig)
    row = source_row(rig)
    response,payload = schedule(rig,row)
    rig.clock[0] = stamp('2026-10-02','12:00')
    rig.wa.tick()
    assert len(rig.sent) == 1
    assert rig.client.get(path(row)).status_code == 400
    repeated=rig.client.post(path(row),json=payload,headers=rig.headers)
    assert repeated.status_code == 200
    assert repeated.json['reminder']['id'] == response.json['reminder']['id']
    assert len(rig.sent) == 1


def test_reception_can_confirm(rig):
    row = source_row(rig)
    created=rig.client.post('/api/users',json={'username':'reception','display_name':'Reception',
        'password':PASSWORD,'role':'staff'},headers=rig.headers)
    assert created.status_code == 201,created.json
    with rig.wa.db() as conn:
        conn.execute("UPDATE operator_users SET must_change=0 WHERE username='reception'")
    rig.headers=login(rig.client,'reception')
    response,_=schedule(rig,row)
    assert response.status_code == 201,response.json
    assert response.json['reminder']['staff_confirmation']['staff_name'] == 'Reception'


def test_confirmation_after_three_retries_keeps_all_four_attempts(workflow_rig,monkeypatch):
    rig=workflow_rig
    # Exercise legacy retry history using the retained, explicitly enabled implementation.
    monkeypatch.setattr(rig.worker.scheduler, 'enabled', True)
    clock=[stamp('2026-09-30','14:00')]
    monkeypatch.setattr('time.time',lambda:clock[0])
    rig.client=rig.app.test_client()
    rig.headers={'X-CSRF-Token':rig.client.get('/api/state').json['csrf']}
    rig.app.extensions['whatsapp'].now=lambda:clock[0]
    batch=begin(rig)
    for attempt in range(4):
        no_response(rig,attempt)
        if attempt<3:
            clock[0]+=3600
            rig.worker.tick()
    assert len(rig.sent)==4
    wa=rig.app.extensions['whatsapp']
    settings=wa.settings()
    settings['whatsapp']={'enabled':False,'endpoint':'https://clinic.karzoun.chat','integration_id':'test',
        'templates':{'ar':{'template_id':'template','name':'reminder','language':'ar',
            'components':[{'type':'BODY','text':'Appointment reminder'}],'recipe':{}}}}
    wa.save_settings(settings)
    row=rig.worker.view(batch['id'])['rows'][0]
    response,_=schedule(rig,row)
    assert response.status_code==201,response.json
    assert len(rig.worker.view(batch['id'])['rows'][0]['attempts'])==4
    assert rig.client.get('/api/workflow/history?attention=1').json['total']==0
    clock[0]+=3600
    rig.worker.tick()
    assert len(rig.sent)==4


def test_confirmation_cancels_remaining_hourly_retries(rig):
    row=source_row(rig)
    with rig.wa.db() as conn:
        conn.execute("INSERT INTO retry_plans(root_id,last_id,max_retries,state,due) VALUES(?,?,3,'scheduled',?)",
                     (row['id'],row['id'],rig.clock[0]+3600))
    assert schedule(rig,row)[0].status_code==201
    with rig.wa.db() as conn:
        assert conn.execute('SELECT state FROM retry_plans').fetchone()[0]=='cancelled'
    assert not rig.app.extensions['workflow'].scheduler.view()
    assert not rig.sent


def test_pilot_destination_and_changed_template_block_confirmation(rig):
    row=source_row(rig)
    preview=rig.client.get(path(row)).json
    rig.template['components'][0]['text']+=' Changed'
    from test_whatsapp_verification import save_template
    assert save_template(rig).status_code==200
    payload={'confirmed':True,'source':'staff_call','revision':preview['revision']}
    assert rig.client.post(path(row),json=payload,headers=rig.headers).json['error']=='staff_whatsapp_preview_changed'
    result=rig.client.post('/api/operator/settings',json={'mode':'pilot','phones':['+966500000104'],'reviewed':True},headers=rig.headers)
    assert result.status_code==200
    assert rig.client.get(path(row)).json['error']=='pilot_number_required'
    assert not rig.sent


def test_preview_rejects_an_old_report_when_latest_appointment_details_changed(rig):
    row=source_row(rig)
    with rig.wa.db() as conn:
        # A newer attempt under a booking ID can contain corrected details.
        newer=str(uuid.uuid4())
        changed={key:row[key] for key in ('patient_name','doctor','date','time','language','phone')}
        changed['time']='16:00'
        conn.execute("INSERT INTO calls(id,phone,created,status,mode,appointment_ref,token_hash,callbacks) VALUES(?,?,?,'terminated','appointment',?,'test',1)",
                     (newer,row['phone'],rig.clock[0]+1,row['appointment_id']))
        conn.execute('INSERT INTO manual_appointments VALUES(?,?)',(newer,json.dumps(changed)))
    assert rig.client.get(path(row)).json['error']=='staff_whatsapp_details_changed'


def test_replaying_confirmation_after_cancellation_does_not_reactivate_it(rig):
    row=source_row(rig)
    response,payload=schedule(rig,row)
    identifier=response.json['reminder']['id']
    cancelled=rig.client.post('/api/whatsapp/'+identifier+'/cancel',json={'note':'Patient cancelled'},headers=rig.headers)
    assert cancelled.status_code==200
    repeated=rig.client.post(path(row),json=payload,headers=rig.headers)
    assert repeated.status_code==400
    with rig.wa.db() as conn:
        assert conn.execute('SELECT state FROM whatsapp_reminders WHERE id=?',(identifier,)).fetchone()[0]=='cancelled'


def test_recorded_confirmation_note_appears_in_patient_history_and_export(rig):
    row=source_row(rig)
    assert schedule(rig,row)[0].status_code==201
    history=rig.client.get('/api/workflow/history').json['rows'][0]
    assert history['call']['whatsapp']['staff_confirmation']['note']=='Patient confirmed by text'
    from openpyxl import load_workbook
    export=rig.client.get('/api/batches/'+row['batch_id']+'/export')
    sheet=load_workbook(BytesIO(export.data)).active
    assert any('تم تأكيد الموعد بواسطة الموظف' in str(c.value) for cells in sheet for c in cells)
