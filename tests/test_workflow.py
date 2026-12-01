from datetime import datetime, time as clock_time
from io import BytesIO
import sqlite3
import subprocess
import threading
import time
from types import SimpleNamespace
from urllib.parse import urlparse

import imageio_ffmpeg
import openpyxl
import pytest

from helpers import create_app
from test_importer import HEADERS, appointment, workbook


@pytest.fixture
def rig(tmp_path):
    sample=tmp_path/'sample.mp3'
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-hide_banner','-loglevel','error','-f','lavfi','-i',
                    'anullsrc=r=24000:cl=mono','-t','0.2',str(sample)],check=True)
    sent=[];spoken=[];provider={'status_code':200}
    def speech(text,voice,rate,destination):
        spoken.append(text)
        destination.write_bytes(sample.read_bytes())
    def transport(url,**kwargs):
        sent.append(kwargs['data'])
        return SimpleNamespace(status_code=provider['status_code'],text='inquiry-'+str(len(sent)))
    app=create_app(tmp_path/'app',transport=transport,speech_generator=speech,tomorrow_provider=lambda:'2026-10-01')
    app.config['TESTING']=True
    client=app.test_client()
    headers={'X-CSRF-Token':client.get('/api/state').json['csrf']}
    client.post('/api/settings',json={'base_url':'maqsam.com','public_url':'https://calls.example.com',
        'source':'upload','access_key':'test','access_secret':'secret'},headers=headers)
    client.post('/api/workflow/profile',json={'clinic_ar':'عيادة الاختبار','clinic_en':'Test Clinic',
        'doctor_english':{'د. تجريبي':'Example'}},headers=headers)
    assert client.get('/api/workflow').json['max_active_calls']==1
    # Legacy sequence tests deliberately exercise the optional one-at-a-time mode.
    client.post('/api/workflow/calling',json={'max_active_calls':1},headers=headers)
    return SimpleNamespace(app=app,client=client,headers=headers,sent=sent,spoken=spoken,
                           worker=app.extensions['workflow'],folder=tmp_path/'app',provider=provider)


def upload(rig,rows=None):
    response=rig.client.post('/api/imports',data={'file':(BytesIO(workbook(rows or [appointment()])),'report.xlsx')},headers=rig.headers)
    assert response.status_code==201,response.json
    return response.json['batch']


def prepare(rig,batch):
    response=rig.client.post('/api/batches/'+batch['id']+'/prepare',json={'revision':batch['revision'],'approved':True},headers=rig.headers)
    assert response.status_code==202,response.json
    for _ in range(50):
        rig.worker.tick()
        if rig.worker.view(batch['id'])['state'] != 'preparing':
            break
    return rig.worker.view(batch['id'])


def start(rig,batch):
    response=rig.client.post('/api/batches/'+batch['id']+'/start',json={'revision':batch['revision'],'reviewed':True,'start_mode':'now'},headers=rig.headers)
    assert response.status_code==202,response.json
    rig.worker.tick()


def finish(rig,index=0,key='1'):
    hook=urlparse(rig.sent[index]['CallbackUrl']).path
    rig.client.post(hook,data={'InquiryId':'inquiry-'+str(index+1),'ToState':'closing','Event':'valid-entry','Result':key})
    rig.client.post(hook,data={'InquiryId':'inquiry-'+str(index+1),'ToState':'terminated','Event':'hangup'})


def test_daily_flow_personalized_calls_closings_followup_export(rig):
    batch=upload(rig,[appointment(Notes='private note that must never be spoken'),appointment('A-2',Patient='بديل افتراضي',Mobile='0550000102')])
    assert batch['counts']['eligible']==2
    assert not rig.sent
    batch=prepare(rig,batch)
    assert batch['counts']['audio_ready']==2
    assert len(rig.spoken)==12 # Ten shared response messages plus two personal recordings.
    assert not any('private note' in s for s in rig.spoken)
    start(rig,batch)
    assert len(rig.sent)==1
    rig.worker.tick()
    assert len(rig.sent)==1 # Wait for completion before the next call.
    assert len(rig.sent[0]['ValidEntriesUrls'].split(','))==3
    assert rig.sent[0]['MaxTrials']=='0'
    assert rig.sent[0]['TimeoutPeriod']=='60'
    finish(rig,key='2');rig.worker.tick()
    assert len(rig.sent)==2
    assert rig.sent[0]['InquiryUrl']!=rig.sent[1]['InquiryUrl']
    finish(rig,index=1);rig.worker.tick()
    view=rig.worker.view(batch['id'])
    assert view['state']=='complete'
    assert view['counts']['followup']==1
    row=view['rows'][0]
    assert row['call']['patient_response']=='RESCHEDULE_REQUESTED'
    assert row['call']['booking_update']=='NOT_ATTEMPTED'
    result=rig.client.get('/api/batches/'+batch['id']+'/export')
    book=openpyxl.load_workbook(BytesIO(result.data))
    assert book.sheetnames==['نتائج الاتصالات']
    assert book.active['G7'].value=='طلب تغيير الموعد'
    assert book.active['H7'].value=='تواصل مع المريض لتحديد موعد'


def test_name_based_appointments_can_proceed_without_booking_ids(rig):
    batch=upload(rig,[appointment('')])
    assert batch['counts']['eligible']==1
    assert not batch['rows'][0]['reasons']
    assert batch['rows'][0]['reference_source']=='name'
    assert not rig.sent
    batch=prepare(rig,batch)
    start(rig,batch)
    assert len(rig.sent)==1
    finish(rig)
    assert rig.worker.view(batch['id'])['rows'][0]['call']['appointment_ref'].startswith('NAME-')
    repeated=upload(rig,[appointment('',Mobile='0550000102')])
    assert 'already_submitted' in repeated['rows'][0]['reasons']
    changed=upload(rig,[appointment('',Time=clock_time(15))])
    assert 'changed_named_appointment' in changed['rows'][0]['reasons']


def test_waiting_list_appointments_cannot_enter_call_queue(rig):
    content = workbook([
        appointment('WAITING', Time='00:00am') + ['12:00am'],
        appointment('REGULAR') + [clock_time(12, 30)],
    ], HEADERS + ['End'])
    response = rig.client.post('/api/imports', data={'file': (BytesIO(content), 'report.xlsx')}, headers=rig.headers)
    assert response.status_code == 201, response.json
    batch = response.json['batch']
    assert batch['counts']['eligible'] == 1
    assert batch['counts']['excluded'] == 1
    assert batch['rows'][0]['reasons'] == ['waiting_list']
    batch = prepare(rig, batch)
    assert batch['rows'][0]['audio_state'] == 'not_prepared'
    start(rig, batch)
    finish(rig)
    rig.worker.tick()
    assert len(rig.sent) == 1
    rows = rig.worker.view(batch['id'])['rows']
    assert rows[0]['call_id'] is None
    assert rows[1]['call_id'] is not None


def test_reupload_cache_changes_and_dedup(rig):
    first=prepare(rig,upload(rig))
    second=prepare(rig,upload(rig))
    assert len(rig.spoken)==11 # Identical recording reused.
    assert rig.worker.view(first['id'])['state']=='archived'
    third=upload(rig,[appointment(Time=clock_time(16,30))])
    assert third['rows'][0]['audio_state']=='not_prepared'
    third=prepare(rig,third)
    assert len(rig.spoken)==12
    start(rig,third);finish(rig)
    fourth=upload(rig,[appointment(Time=clock_time(17))])
    assert 'already_submitted' in fourth['rows'][0]['reasons']
    assert fourth['counts']['eligible']==0
    assert len(rig.sent)==1


def test_new_day_requires_fresh_audio_before_start(rig):
    batch = prepare(rig, upload(rig))
    assert 'غداً، يوم الخميس' in batch['rows'][0]['script']
    rig.worker.tomorrow = lambda: '2026-10-02'
    changed = rig.worker.view(batch['id'])
    assert 'اليوم، يوم الخميس' in changed['rows'][0]['script']
    assert changed['rows'][0]['audio_state'] == 'not_prepared'
    assert changed['rows'][0]['preview_url'] is None
    assert not changed['can_start']
    response = rig.client.post('/api/batches/' + batch['id'] + '/start',
        json={'revision': batch['revision'], 'reviewed': True, 'start_mode': 'now'}, headers=rig.headers)
    assert response.status_code == 400 and response.json['error'] == 'audio_not_ready'
    refreshed = prepare(rig, changed)
    assert refreshed['can_start']
    assert len(rig.spoken) == 12  # Only the personal recording changes.
    start(rig, refreshed)
    assert len(rig.sent) == 1
    rig.worker.tomorrow = lambda: '2026-10-03'
    assert 'اليوم، يوم الخميس' in rig.worker.view(batch['id'])['rows'][0]['script']


def test_new_day_pauses_running_queue_before_stale_audio_is_sent(rig):
    batch = prepare(rig, upload(rig))
    response = rig.client.post('/api/batches/' + batch['id'] + '/start',
        json={'revision': batch['revision'], 'reviewed': True, 'start_mode': 'now'}, headers=rig.headers)
    assert response.status_code == 202
    rig.worker.tomorrow = lambda: '2026-10-02'
    rig.worker.tick()
    assert not rig.sent
    changed = rig.worker.view(batch['id'])
    assert changed['state'] == 'paused' and changed['error'] == 'audio_not_ready'


def test_language_alias_validation_and_profile_invalidation(rig):
    batch=prepare(rig,upload(rig))
    row=batch['rows'][0]
    rig.client.post('/api/appointments/'+row['id']+'/language',json={'language':'en'},headers=rig.headers)
    changed=rig.worker.view(batch['id'])
    assert changed['revision']>batch['revision'] and changed['rows'][0]['audio_state']=='not_prepared'
    response=rig.client.post('/api/batches/'+batch['id']+'/start',json={'revision':batch['revision'],'reviewed':True,'start_mode':'now'},headers=rig.headers)
    assert response.json['error']=='review_changed'
    changed=prepare(rig,changed)
    assert 'Doctor Example' in changed['rows'][0]['script']
    rig.client.post('/api/workflow/profile',json={'clinic_ar':'New clinic','clinic_en':'New Clinic'},headers=rig.headers)
    changed=rig.worker.view(batch['id'])
    assert changed['rows'][0]['script_error']=='missing_doctor_english'
    assert changed['rows'][0]['audio_state']=='not_prepared'


def test_pause_shared_numbers_and_repeat_clicks(rig):
    batch=prepare(rig,upload(rig,[appointment(),appointment('A-2',Time=clock_time(14))]))
    start(rig,batch)
    start(rig,batch)
    assert len(rig.sent)==1
    rig.client.post('/api/batches/'+batch['id']+'/pause',json={},headers=rig.headers)
    finish(rig)
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        conn.execute('UPDATE calls SET created=?',(time.time()-25,))
    rig.worker.tick();assert len(rig.sent)==1
    start(rig,rig.worker.view(batch['id']))
    assert len(rig.sent)==2


def test_restart_pauses_and_does_not_redial_reserved_attempt(rig):
    batch=prepare(rig,upload(rig));start(rig,batch)
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        conn.execute("UPDATE calls SET status='submitting'")
        conn.execute("UPDATE audio_jobs SET state='generating' WHERE rowid=1")
    restarted=create_app(rig.folder,transport=lambda *a,**kw:pytest.fail('Must not redial'),tomorrow_provider=lambda:'2026-10-01')
    worker=restarted.extensions['workflow']
    view=worker.view(batch['id'])
    assert view['state']=='paused'
    assert view['rows'][0]['call']['status']=='unknown'
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        assert conn.execute('SELECT state FROM audio_jobs WHERE rowid=1').fetchone()[0]=='queued'


def test_timeout_requires_explicit_reconciliation_no_redial(rig):
    batch=prepare(rig,upload(rig,[appointment(),appointment('A-2',Mobile='0550000102')]))
    start(rig,batch)
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        conn.execute('UPDATE calls SET created=?',(time.time()-301,))
    rig.worker.tick()
    view=rig.worker.view(batch['id'])
    assert view['state']=='paused'
    row=view['rows'][0]
    assert row['call']['status']=='unknown'
    assert len(rig.sent)==1
    path='/api/appointments/'+row['id']+'/followup'
    assert rig.client.post(path,json={'reconciled':True},headers=rig.headers).status_code==400
    assert rig.client.post(path,json={'reconciled':True,'note':'Verified ended in Maqsam'},headers=rig.headers).status_code==200
    start(rig,view)
    assert len(rig.sent)==2


def test_audio_failure_retry_and_calendar_change_keeps_appointment_eligible(rig):
    synthesize=rig.worker.synthesize
    def fail(*args):
        args[-1].write_bytes(b'partial')
        raise RuntimeError('provider failure')
    rig.worker.synthesize=fail
    batch=prepare(rig,upload(rig))
    assert batch['rows'][0]['audio_state']=='failed' and not batch['can_start']
    assert not list((rig.folder/'media').glob('*.part'))
    rig.worker.synthesize=synthesize
    batch=prepare(rig,batch)
    assert batch['can_start']
    rig.worker.tomorrow=lambda:'2026-10-02'
    changed = rig.worker.view(batch['id'])
    assert changed['counts']['eligible'] == 1
    batch = prepare(rig, changed)
    start(rig,batch)
    assert len(rig.sent)==1


def test_routes_protected_and_export_does_not_execute_formulas(rig):
    assert rig.client.post('/api/imports',data={}).status_code==403
    assert rig.client.get('/api/workflow',headers={'Host':'public.example.com'}).status_code==403
    batch=upload(rig,[appointment(Patient='+Danger')])
    response=rig.client.get('/api/batches/'+batch['id']+'/export')
    book=openpyxl.load_workbook(BytesIO(response.data))
    assert book.active['D7'].value=='+Danger'
    assert book.active['D7'].data_type=='s'


def test_concurrent_worker_ticks_reserve_only_once(rig):
    batch=prepare(rig,upload(rig))
    response=rig.client.post('/api/batches/'+batch['id']+'/start',json={'revision':batch['revision'],'reviewed':True,'start_mode':'now'},headers=rig.headers)
    assert response.status_code==202
    threads=[threading.Thread(target=rig.worker.tick) for _ in range(5)]
    for thread in threads: thread.start()
    for thread in threads: thread.join()
    assert len(rig.sent)==1
    assert rig.worker.view(batch['id'])['counts']['called']==1


def test_new_import_blocks_unsent_rows_even_when_ineligible(rig):
    batch=prepare(rig,upload(rig))
    rig.client.post('/api/batches/'+batch['id']+'/start',json={'revision':batch['revision'],'reviewed':True,'start_mode':'now'},headers=rig.headers)
    new=upload(rig,[appointment(Statu='مؤكد')])
    rig.worker.tick()
    assert not rig.sent
    assert rig.worker.view(batch['id'])['state']=='archived'
    assert new['counts']['eligible']==0


def test_endpoints_and_saved_windows_credentials(rig):
    import os
    assert rig.client.get('/').status_code==200
    assert b'workflow.js' in rig.client.get('/').data
    assert rig.client.get('/setup').status_code==200
    if os.name=='nt':
        from credential_store import load_credentials
        assert load_credentials(rig.folder)=={'key':'test','secret':'secret'}
        assert b'secret' not in (rig.folder/'credentials.bin').read_bytes()


def test_call_finishing_during_submission_preserves_callback(rig):
    # The existing transport layer is already covered for callback races. This checks
    # the batch association remains usable when results arrive before the next tick.
    batch=prepare(rig,upload(rig))
    start(rig,batch)
    finish(rig,key='3')
    hook=urlparse(rig.sent[0]['CallbackUrl']).path
    rig.client.post(hook,data={'InquiryId':'inquiry-1','ToState':'awaiting-entry','Event':'connect'})
    rig.worker.tick()
    row=rig.worker.view(batch['id'])['rows'][0]
    assert row['call']['status']=='terminated'
    assert row['call']['patient_response']=='CANCELLATION_REQUESTED'
    assert row['appointment_id']=='A-1'


def test_staff_selection_controls_audio_and_calls(rig):
    batch=upload(rig,[appointment(),appointment('A-2',Patient='Sample',Mobile='0550000102')])
    response=rig.client.post('/api/batches/'+batch['id']+'/selection',json={
        'revision':batch['revision'],'mode':'row','row_id':batch['rows'][0]['id'],'selected':False},headers=rig.headers)
    assert response.status_code==200
    selected=response.json['batch']
    assert selected['counts']['available']==2 and selected['counts']['eligible']==1
    assert selected['counts']['excluded']==1
    assert selected['rows'][0]['selected']==0
    assert selected['revision']>batch['revision']
    prepared=prepare(rig,selected)
    assert len(rig.spoken)==11
    assert prepared['rows'][0]['audio_state']=='not_prepared'
    start(rig,prepared)
    assert len(rig.sent)==1 and rig.sent[0]['To']=='+966550000102'
    finish(rig);rig.worker.tick()
    assert rig.worker.view(batch['id'])['state']=='complete'
    book=openpyxl.load_workbook(BytesIO(rig.client.get('/api/batches/'+batch['id']+'/export').data))
    assert book.sheetnames==['نتائج الاتصالات']
    assert book.active['H7'].value=='استبعده الموظف من الاتصال'


def test_auto_selection_and_ineligible_rows(rig):
    batch=upload(rig,[appointment(),appointment('A-2',Statu='Confirmed')])
    path='/api/batches/'+batch['id']+'/selection'
    response=rig.client.post(path,json={'mode':'none','revision':batch['revision']},headers=rig.headers)
    batch=response.json['batch']
    assert batch['counts']['eligible']==0
    rejected=rig.client.post(path,json={'mode':'row','revision':batch['revision'],'row_id':batch['rows'][1]['id'],'selected':True},headers=rig.headers)
    assert rejected.json['error']=='ineligible_selection'
    response=rig.client.post(path,json={'mode':'automatic','revision':batch['revision']},headers=rig.headers)
    batch=response.json['batch']
    assert batch['counts']['eligible']==1 and batch['rows'][1]['selected']==0
    assert rig.client.post(path,json={'mode':'none','revision':1},headers=rig.headers).json['error']=='review_changed'


def test_filtered_selection_replaces_hidden_selections_and_only_calls_matches(rig):
    batch=upload(rig,[appointment(),appointment('A-2',Patient='Sample',Mobile='0550000102')])
    path='/api/batches/'+batch['id']+'/selection'
    response=rig.client.post(path,json={'mode':'filtered','row_ids':[batch['rows'][1]['id']],
                                       'revision':batch['revision']},headers=rig.headers)
    assert response.status_code==200,response.json
    selected=response.json['batch']
    assert [row['selected'] for row in selected['rows']]==[0,1]
    assert selected['counts']['eligible']==1 and selected['counts']['available']==2
    assert selected['revision']==batch['revision']+1 and selected['state']=='review'
    saved=rig.client.get('/api/batches/'+batch['id']).json['batch']
    assert [row['selected'] for row in saved['rows']]==[0,1]
    assert rig.client.post(path,json={'mode':'filtered','row_ids':[],'revision':batch['revision']},
                           headers=rig.headers).json['error']=='review_changed'
    assert not rig.sent
    prepared=prepare(rig,selected)
    assert prepared['rows'][0]['audio_state']=='not_prepared'
    start(rig,prepared)
    assert len(rig.sent)==1 and rig.sent[0]['To']=='+966550000102'
    finish(rig);rig.worker.tick()
    completed=rig.worker.view(batch['id'])
    # Already submitted appointments cannot be included in another filtered selection.
    rejected=rig.client.post(path,json={'mode':'filtered','row_ids':[completed['rows'][1]['id']],
                                       'revision':completed['revision']},headers=rig.headers)
    assert rejected.json['error']=='invalid_selection'
    cleared=rig.client.post(path,json={'mode':'filtered','row_ids':[],
                                      'revision':completed['revision']},headers=rig.headers).json['batch']
    assert cleared['counts']['eligible']==0 and cleared['counts']['called']==1
    assert cleared['rows'][1]['call_id']==completed['rows'][1]['call_id']
    assert cleared['rows'][1]['selected']==completed['rows'][1]['selected']


def test_filtered_selection_validates_every_row_before_changing_any_selection(rig):
    batch=upload(rig,[appointment(),appointment('A-2',Statu='Confirmed')])
    path='/api/batches/'+batch['id']+'/selection'
    eligible,excluded=[row['id'] for row in batch['rows']]
    original_selection=[row['selected'] for row in batch['rows']]
    invalid=[(None,'invalid_selection'),(eligible,'invalid_selection'),([{}],'invalid_selection'),
             ([eligible,'unknown-row'],'invalid_selection'),([eligible,excluded],'ineligible_selection')]
    for row_ids,error in invalid:
        response=rig.client.post(path,json={'mode':'filtered','row_ids':row_ids,'revision':batch['revision']},headers=rig.headers)
        assert response.status_code==400 and response.json['error']==error
        unchanged=rig.worker.view(batch['id'])
        assert unchanged['revision']==batch['revision']
        assert [row['selected'] for row in unchanged['rows']]==original_selection
    response=rig.client.post(path,json={'mode':'filtered','row_ids':[],'revision':batch['revision']},headers=rig.headers)
    assert response.status_code==200 and response.json['batch']['counts']['eligible']==0
    assert [row['selected'] for row in response.json['batch']['rows']]==[0,0]
    assert not rig.sent


def test_existing_imports_migrate_without_reupload_or_starting_calls(rig):
    import json
    batch=upload(rig,[appointment('')])
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        row=conn.execute('SELECT id,snapshot FROM appointment_rows WHERE batch_id=?',(batch['id'],)).fetchone()
        snapshot=json.loads(row[1]);snapshot['appointment_id']='';snapshot.pop('reference_source',None)
        conn.execute("UPDATE appointment_rows SET appointment_id='',snapshot=?,reasons=?,selected=0 WHERE id=?",
                     (json.dumps(snapshot),json.dumps(['missing_appointment_id']),row[0]))
    app=create_app(rig.folder,tomorrow_provider=lambda:'2026-10-01')
    view=app.extensions['workflow'].view(batch['id'])
    assert view['counts']['eligible']==1 and view['rows'][0]['selected']==1
    assert view['state']=='review' and not view['rows'][0]['call_id']
    assert view['rows'][0]['appointment_id'].startswith('NAME-')
    assert view['revision']>batch['revision']
    # Migration is idempotent: staff selections survive subsequent restarts.
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        conn.execute('UPDATE appointment_rows SET selected=0 WHERE id=?',(row[0],))
    second=create_app(rig.folder,tomorrow_provider=lambda:'2026-10-01').extensions['workflow'].view(batch['id'])
    assert second['counts']['eligible']==0 and second['revision']==view['revision']
    assert not rig.sent


def test_multi_date_batch_can_prepare_and_dispatch(rig):
    batch=upload(rig,[appointment('OLD',Date=datetime(2026,9,1)),appointment('LATER',Date=datetime(2026,12,1),Mobile='0550000102')])
    assert batch['counts']['eligible']==2
    assert batch['report_dates']==['2026-09-01','2026-12-01']
    batch=prepare(rig,batch)
    assert batch['can_start']
    start(rig,batch);finish(rig);rig.worker.tick()
    assert len(rig.sent)==2


def test_existing_wrong_date_exclusions_are_migrated(rig):
    import json
    batch=upload(rig,[appointment(Date=datetime(2026,12,1)),appointment('NO-PHONE',Date=datetime(2026,12,2),Mobile='')])
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        for row in conn.execute('SELECT id,reasons FROM appointment_rows WHERE batch_id=?',(batch['id'],)).fetchall():
            reasons=json.loads(row[1])+['wrong_date']
            conn.execute('UPDATE appointment_rows SET reasons=?,selected=0 WHERE id=?',(json.dumps(reasons),row[0]))
        conn.execute("UPDATE batches SET target='2026-10-01',error='stale_batch',state='paused' WHERE id=?",(batch['id'],))
    worker=create_app(rig.folder,tomorrow_provider=lambda:'2026-10-01').extensions['workflow']
    view=worker.view(batch['id'])
    assert view['state']=='review' and not view['error']
    assert view['target']=='2026-12-01'
    assert view['counts']['eligible']==1
    assert 'missing_phone' in view['rows'][1]['reasons']
    assert all('wrong_date' not in r['reasons'] for r in view['rows'])
    assert view['revision']>batch['revision'] and not rig.sent


def set_call_limit(rig,limit):
    result=rig.client.post('/api/workflow/calling',json={'max_active_calls':limit},headers=rig.headers)
    assert result.status_code==200,result.json


def test_all_calls_submitted_before_any_completion_callback(rig):
    set_call_limit(rig,0)
    batch=prepare(rig,upload(rig,[appointment(f'A{i}',Patient=f'Patient {i}',Mobile=f'050123456{i}') for i in range(4)]))
    start(rig,batch)
    assert len(rig.sent)==4
    view=rig.worker.view(batch['id'])
    assert view['counts']['active']==4 and view['counts']['eligible']==0
    assert view['state']=='running' # Submission alone must not mean completed.
    rig.worker.tick();assert len(rig.sent)==4
    # Results can arrive in any order without being attached to another patient.
    finish(rig,index=2,key='2');finish(rig,index=0,key='3');rig.worker.tick()
    view=rig.worker.view(batch['id'])
    assert view['counts']['active']==2 and view['state']=='running'
    assert view['rows'][2]['call']['patient_response']=='RESCHEDULE_REQUESTED'
    assert view['rows'][0]['call']['patient_response']=='CANCELLATION_REQUESTED'
    finish(rig,index=3);finish(rig,index=1);rig.worker.tick()
    assert rig.worker.view(batch['id'])['state']=='complete'


def test_same_phone_waits_but_other_numbers_proceed(rig):
    set_call_limit(rig,0)
    batch=prepare(rig,upload(rig,[appointment(),appointment('SHARED',Time=clock_time(15)),appointment('OTHER',Mobile='0550000102')]))
    start(rig,batch)
    assert [call['To'] for call in rig.sent]==['+966500000101','+966550000102']
    # The same number remains blocked even after its 20-second cooldown expires.
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        conn.execute('UPDATE calls SET created=?',(time.time()-25,))
    rig.worker.tick();assert len(rig.sent)==2
    finish(rig,index=0);rig.worker.tick()
    assert len(rig.sent)==3 and rig.sent[2]['To']=='+966500000101'


def test_parallel_limit_releases_slots_and_pause_stops_new_submissions(rig):
    set_call_limit(rig,5)
    batch=prepare(rig,upload(rig,[appointment(f'A{i}',Mobile=f'050123456{i}') for i in range(6)]))
    start(rig,batch)
    assert len(rig.sent)==5
    rig.client.post('/api/batches/'+batch['id']+'/pause',json={},headers=rig.headers)
    finish(rig,index=1);rig.worker.tick()
    assert len(rig.sent)==5
    start(rig,rig.worker.view(batch['id']))
    assert len(rig.sent)==6


def test_pause_during_submission_stops_the_rest_of_an_all_batch(rig):
    set_call_limit(rig,0)
    batch=prepare(rig,upload(rig,[appointment(),appointment('A2',Mobile='0550000102')]))
    original=rig.worker.submit
    def pause_after_acceptance(*args):
        result=original(*args)
        rig.client.post('/api/batches/'+batch['id']+'/pause',json={},headers=rig.headers)
        return result
    rig.worker.submit=pause_after_acceptance
    start(rig,batch)
    assert len(rig.sent)==1
    assert rig.worker.view(batch['id'])['state']=='paused'


def test_rate_limit_pauses_all_batch_without_retrying(rig):
    set_call_limit(rig,0)
    batch=prepare(rig,upload(rig,[appointment(),appointment('A2',Mobile='0550000102')]))
    rig.provider['status_code']=429
    start(rig,batch)
    assert len(rig.sent)==1
    view=rig.worker.view(batch['id'])
    assert view['state']=='paused' and view['error']=='rate_limited'
    assert view['rows'][0]['call']['provider_http_status']==429
    rig.worker.tick();assert len(rig.sent)==1


def test_call_limit_validation_and_persistence(rig):
    for invalid in (-1,True,1.5,'all',999):
        assert rig.client.post('/api/workflow/calling',json={'max_active_calls':invalid},headers=rig.headers).status_code==400
    assert rig.client.post('/api/workflow/calling',json={'max_active_calls':0}).status_code==403
    set_call_limit(rig,0)
    restarted=create_app(rig.folder)
    assert restarted.test_client().get('/api/workflow').json['max_active_calls']==0


@pytest.mark.parametrize('language', ['ar', 'en'])
def test_all_response_recordings_are_generated_previewable_and_sent(rig, language):
    from call_scripts import CLOSINGS, CLOSING_ROLES
    batch = upload(rig)
    if language == 'en':
        rig.client.post('/api/appointments/'+batch['rows'][0]['id']+'/language',
                        json={'language':'en'}, headers=rig.headers)
        batch = rig.worker.view(batch['id'])
    batch = prepare(rig, batch)
    recordings = batch['rows'][0]['response_recordings']
    assert [r['role'] for r in recordings] == list(CLOSING_ROLES)
    assert [r['script'] for r in recordings] == CLOSINGS[language]
    for recording in recordings:
        assert rig.client.get(recording['url']).status_code == 200
    farewell = 'مع السلامة' if language == 'ar' else 'Goodbye.'
    assert all(farewell in recordings[i]['script'] for i in (0, 1, 2, 4))
    start(rig, batch)
    fields = rig.sent[0]
    expected = ['https://calls.example.com/media/'+r['url'].rsplit('/',1)[1]+'.mp3' for r in recordings]
    assert fields['ValidEntriesUrls'].split(',') == expected[:3]
    assert fields['InvalidEntryUrl'] == expected[3]
    assert fields['TimeoutUrl'] == expected[4]
    assert fields['ValidEntries'] == '1,2,3'
    hook = urlparse(fields['CallbackUrl']).path
    rig.client.post(hook, data={'InquiryId':'inquiry-1','Event':'invalid-entry','ToState':'awaiting-entry','Result':'9'})
    rig.client.post(hook, data={'InquiryId':'inquiry-1','Event':'timeout','ToState':'closing'})
    during = rig.worker.view(batch['id'])
    assert during['counts']['active'] == 1
    assert during['rows'][0]['call']['patient_response'] != 'CONFIRMED'
    rig.client.post(hook, data={'InquiryId':'inquiry-1','Event':'hangup','ToState':'terminated'})
    rig.worker.tick()
    ended = rig.worker.view(batch['id'])
    assert ended['rows'][0]['call']['patient_response'] == 'NO_RESPONSE'
    assert ended['rows'][0]['needs_followup']
    assert ended['state'] == 'complete'


@pytest.mark.parametrize('role', ['invalid', 'timeout'])
def test_missing_response_audio_blocks_calls_until_regenerated(rig, role):
    batch = prepare(rig, upload(rig))
    recording = next(r for r in batch['rows'][0]['response_recordings'] if r['role'] == role)
    (rig.folder/'media'/(recording['url'].rsplit('/',1)[1]+'.mp3')).unlink()
    assert not rig.worker.view(batch['id'])['can_start']
    result = rig.client.post('/api/batches/'+batch['id']+'/start',
                             json={'revision':batch['revision'],'reviewed':True,'start_mode':'now'}, headers=rig.headers)
    assert result.status_code == 400 and result.json['error'] == 'audio_not_ready'
    assert not rig.sent
    fixed = prepare(rig, batch)
    assert fixed['can_start']
    start(rig, fixed)
    assert len(rig.sent) == 1


def test_old_response_templates_require_new_review_without_recalling(rig):
    import json
    batch = prepare(rig, upload(rig, [appointment(), appointment('A2',Mobile='0550000102')]))
    start(rig, batch)
    called_id = batch['rows'][0]['id']
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        for key, payload in conn.execute('SELECT hash,payload FROM audio_jobs').fetchall():
            old = json.loads(payload); old['version'] = 'appointment-v5'
            conn.execute('UPDATE audio_jobs SET payload=? WHERE hash=?', (json.dumps(old), key))
        original_audio = conn.execute('SELECT audio FROM appointment_rows WHERE id=?', (called_id,)).fetchone()[0]
    worker = create_app(rig.folder).extensions['workflow']
    changed = worker.view(batch['id'])
    assert changed['state'] == 'review' and changed['error'] == 'audio_updated'
    assert changed['revision'] > batch['revision']
    assert changed['rows'][1]['audio_state'] == 'not_prepared'
    assert not changed['can_start']
    with sqlite3.connect(rig.folder/'calls.sqlite3') as conn:
        assert conn.execute('SELECT audio FROM appointment_rows WHERE id=?', (called_id,)).fetchone()[0] == original_audio
    again = create_app(rig.folder).extensions['workflow'].view(batch['id'])
    assert again['revision'] == changed['revision']
    assert len(rig.sent) == 1
