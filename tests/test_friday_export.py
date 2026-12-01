"""Friday Excel exports round-trip through the real Confirmed WhatsApp importer."""
from io import BytesIO
import json

from flask import Flask
from openpyxl import load_workbook

from appointments import parse_report
from helpers import login, PASSWORD
from test_confirmed_whatsapp import view, send
from test_whatsapp import rig, pilot, stamp
from whatsapp_reminders import appointment_details


def seed(rig, index, result='', state='complete', call_status='terminated', staff=False, done=False, name=None):
    details = {'patient_name':name or f'Patient {index}', 'doctor':'Doctor A', 'date':'2026-10-03',
               'time':'14:30', 'phone':'+966500000101', 'language':'ar', 'status':'Unconfirmed', 'file_number':'00123'}
    key = appointment_details(details, details['phone'])['appointment_id']
    details['appointment_id'] = key
    snapshot = json.dumps(details)
    call_id = f'friday-call-{index}' if call_status else None
    with rig.wa.db() as conn:
        conn.execute("INSERT INTO batches(id,filename,created,target,report_dates,state) VALUES(?,?,1,'2026-10-03','[]','complete')", (f'report-{index}','report.xlsx'))
        conn.execute("INSERT INTO batches(id,filename,created,target,report_dates,state) VALUES(?,?,2,'2026-10-03','[]','complete')", (f'friday-{index}','Friday reminder'))
        conn.execute("INSERT INTO appointment_rows(id,batch_id,appointment_id,snapshot,reasons) VALUES(?,?,?,?,'[]')", (f'source-{index}',f'report-{index}',key,snapshot))
        if call_id:
            conn.execute('''INSERT INTO calls(id,phone,created,status,mode,appointment_ref,result,token_hash,callbacks)
                VALUES(?,?,?,?, 'appointment',?,?,'test',1)''', (call_id,details['phone'],rig.clock[0],call_status,key,result))
        conn.execute('''INSERT INTO appointment_rows(id,batch_id,appointment_id,snapshot,reasons,retry_kind,call_id,followup_done,followup_note)
            VALUES(?,?,?,?,'[]','saturday_reminder',?,?,?)''', (f'friday-row-{index}',f'friday-{index}',key,snapshot,call_id,int(done),'=staff note' if done else ''))
        conn.execute('''INSERT INTO saturday_call_plans(id,appointment_key,snapshot,due,state,batch_id,row_id,created,updated)
            VALUES(?,?,?,?,?,?,?,2,2)''', (f'plan-{index}',key,snapshot,stamp('2026-10-02','14:00'),state,f'friday-{index}',f'friday-row-{index}'))
        if staff:
            conn.execute('''INSERT INTO whatsapp_reminders(id,appointment_key,snapshot,due,created,updated,staff_confirmation)
                VALUES(?,?,?,?,1,1,?)''', (f'manual-{index}',key,snapshot,stamp('2026-10-02','12:00'),json.dumps({'source':'patient_message','last_call_sequence':999,'at':rig.clock[0]+1})))
    return details


def export(rig, **filters):
    response = rig.client.get('/api/saturday-calls/export', query_string=filters)
    assert response.status_code == 200, response.json
    assert 'attachment;' in response.headers['Content-Disposition']
    assert response.mimetype == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    return response.data


def upload_export(rig, content):
    response = rig.client.post('/api/confirmed-whatsapp/imports',headers=rig.headers,
        data={'file':(BytesIO(content),'friday-calls.xlsx')})
    assert response.status_code == 201, response.json
    return view(rig, response.json['id'])


def test_export_upload_preserves_names_details_and_only_allows_confirmed_patients(rig):
    pilot(rig)
    expected = [seed(rig,0,result='1'), seed(rig,1,result='2'), seed(rig,2,result='3'),
                seed(rig,3), seed(rig,4,staff=True,done=True), seed(rig,5,done=True),
                seed(rig,6,state='scheduled',call_status=None), seed(rig,7,state='cancelled',call_status=None),
                seed(rig,8,state='uncertain',call_status='unknown'), seed(rig,9,state='failed',call_status='rejected')]
    with rig.wa.db() as conn:
        before = {table:[tuple(r) for r in conn.execute('SELECT * FROM '+table+' ORDER BY rowid')]
                  for table in ('calls','appointment_rows','saturday_call_plans','whatsapp_reminders','batches')}
    content = export(rig)
    sheet = load_workbook(BytesIO(content)).active
    assert sheet.sheet_view.rightToLeft and sheet.freeze_panes == 'A5'
    assert sheet.max_row == len(expected) + 4
    exported = {row[0]:row for row in sheet.iter_rows(min_row=5,values_only=True)}
    assert exported['Patient 0'][5] == exported['Patient 4'][5] == 'مؤكد'
    assert exported['Patient 1'][5] == exported['Patient 1'][8] == 'طلب تغيير الموعد'
    assert exported['Patient 2'][5] == exported['Patient 2'][8] == 'طلب إلغاء الموعد'
    assert exported['Patient 4'][8:10] == ('لم يرد / لم يختر','أكد الموعد بواسطة الموظف')
    assert exported['Patient 5'][5] == exported['Patient 7'][5] == 'غير مؤكد'
    assert exported['Patient 7'][7:9] == ('أُلغي اتصال الجمعة','لم يتم الاتصال')
    assert exported['Patient 8'][8] == 'نتيجة غير محسومة'
    assert exported['Patient 9'][8] == 'تعذر بدء الاتصال'
    batch = upload_export(rig, content)
    assert batch['eligible'] == 2 and len(batch['rows']) == len(expected)
    actual = {r['appointment']['patient_name']:r for r in batch['rows']}
    for details in expected:
        parsed = actual[details['patient_name']]['appointment']
        assert all(parsed[key] == details[key] for key in ('patient_name','doctor','date','time','phone','appointment_id','file_number'))
    assert {r['appointment']['patient_name'] for r in batch['rows'] if not r['reasons']} == {'Patient 0','Patient 4'}
    with rig.wa.db() as conn:
        for table, rows in before.items():
            assert [tuple(r) for r in conn.execute('SELECT * FROM '+table+' ORDER BY rowid')] == rows
    assert not rig.sent and not rig.calls
    assert send(rig,batch,reviewed=False).status_code == 400
    assert send(rig,batch,row_ids=[actual['Patient 1']['id']]).status_code == 400
    response = send(rig,batch)
    assert response.status_code == 202 and response.json['queued'] == 2
    assert not rig.sent and not rig.calls
    rig.wa.tick()
    assert len(rig.sent) == 2 and not rig.calls
    repeat = upload_export(rig,content)
    assert repeat['eligible'] == 0
    assert 'already_registered' in next(r for r in repeat['rows'] if r['appointment']['patient_name']=='Patient 0')['reasons']


def test_export_covers_all_pages_and_respects_search_and_status_filters(rig):
    for index in range(125):
        seed(rig,index,result='1' if index % 2 == 0 else '')
    overview = rig.client.get('/api/whatsapp?friday_limit=10').json['saturday_calls']
    assert overview['total'] == 125 and len(overview['plans']) == 10
    assert len(parse_report(export(rig), 'friday.xlsx')['rows']) == 125
    filtered = parse_report(export(rig,search='Patient 12',group='finished'), 'friday.xlsx')['rows']
    assert {row['patient_name'] for row in filtered} == {'Patient 12','Patient 120','Patient 122','Patient 124'}
    assert parse_report(export(rig,search='no matches'), 'friday.xlsx')['rows'] == []
    assert not rig.sent and not rig.calls


def test_export_uses_latest_decision_and_does_not_confirm_changed_details(rig):
    first = seed(rig,0,result='1')
    second = seed(rig,1,result='1')
    third = seed(rig,2,result='1')
    with rig.wa.db() as conn:
        conn.execute("INSERT INTO calls(id,phone,created,status,mode,appointment_ref,result,token_hash,callbacks) VALUES('later',?,?,'terminated','appointment',?,'2','test',1)", (first['phone'],rig.clock[0]+1,first['appointment_id']))
        changed = dict(second,time='16:00')
        conn.execute('UPDATE appointment_rows SET snapshot=? WHERE id=?', (json.dumps(changed),'source-1'))
        conn.execute('UPDATE appointment_rows SET snapshot=? WHERE id=?', (json.dumps(dict(third,status='Cancelled')),'source-2'))
        conn.execute('UPDATE batches SET created=? WHERE id=?', (rig.clock[0]+2,'report-2'))
    batch = upload_export(rig,export(rig))
    assert batch['eligible'] == 0
    assert {row['appointment']['status'] for row in batch['rows']} == {'طلب تغيير الموعد','تحتاج مراجعة','ملغي'}


def test_friday_date_export_matches_list_across_pages_and_combines_filters(rig):
    for index in range(15):
        seed(rig,index,result='1')
    with rig.wa.db() as conn:
        conn.execute("UPDATE saturday_call_plans SET due=? WHERE id IN ('plan-12','plan-13','plan-14')",
                     (stamp('2026-10-09','14:00'),))
        before = [tuple(row) for row in conn.execute('SELECT * FROM saturday_call_plans ORDER BY id')]
    filters = {'date_from':'2026-10-02', 'date_to':'2026-10-02'}
    listing = rig.client.get('/api/whatsapp', query_string={
        'friday_date_from':filters['date_from'], 'friday_date_to':filters['date_to'], 'friday_limit':10}).json['saturday_calls']
    exported = parse_report(export(rig, **filters), 'friday.xlsx')['rows']
    assert listing['total'] == 12 and len(listing['plans']) == 10
    assert {row['patient_name'] for row in exported} == {f'Patient {i}' for i in range(12)}
    narrowed = parse_report(export(rig, **filters, search='Patient 1', group='finished'), 'friday.xlsx')['rows']
    assert {row['patient_name'] for row in narrowed} == {'Patient 1','Patient 10','Patient 11'}
    assert parse_report(export(rig,date_from='2026-10-10'), 'friday.xlsx')['rows'] == []
    with rig.wa.db() as conn:
        assert before == [tuple(row) for row in conn.execute('SELECT * FROM saturday_call_plans ORDER BY id')]
    assert not rig.sent and not rig.calls


def test_friday_history_and_export_keep_both_menu_versions(rig):
    for index, key in enumerate(('2', '3', '2', '3')):
        seed(rig, index, result=key)
    with rig.wa.db() as conn:
        conn.execute("UPDATE calls SET menu_version=1 WHERE id IN ('friday-call-0','friday-call-1')")
    plans = rig.client.get('/api/whatsapp').json['saturday_calls']['plans']
    responses = {p['appointment']['patient_name']:p['patient_response'] for p in plans}
    assert responses == {'Patient 0':'CANCELLATION_REQUESTED', 'Patient 1':'RESCHEDULE_REQUESTED',
                         'Patient 2':'RESCHEDULE_REQUESTED', 'Patient 3':'CANCELLATION_REQUESTED'}
    sheet = load_workbook(BytesIO(export(rig))).active
    exported = {row[0]:row for row in sheet.iter_rows(min_row=5,values_only=True)}
    for name, label in (('Patient 0','طلب إلغاء الموعد'), ('Patient 1','طلب تغيير الموعد'),
                        ('Patient 2','طلب تغيير الموعد'), ('Patient 3','طلب إلغاء الموعد')):
        assert exported[name][5] == exported[name][8] == label


def test_export_keeps_spreadsheet_text_literal_and_requires_sign_in(rig):
    seed(rig,0,result='1',done=True,name='=1+1')
    content = export(rig)
    sheet = load_workbook(BytesIO(content)).active
    for column in (1,2,11,12,13):
        assert sheet.cell(5,column).data_type == 's'
    parsed = parse_report(content, 'friday.xlsx')['rows'][0]
    assert parsed['patient_name'] == '=1+1' and parsed['file_number'] == '00123'
    assert Flask.test_client(rig.app).get('/api/saturday-calls/export').status_code == 401
    response = rig.client.post('/api/users',json={'username':'reception','display_name':'Reception','password':PASSWORD,'role':'staff'},headers=rig.headers)
    assert response.status_code == 201
    with rig.wa.db() as conn:
        conn.execute("UPDATE operator_users SET must_change=0 WHERE username='reception'")
    login(rig.client,'reception')
    assert rig.client.get('/api/saturday-calls/export').status_code == 200
