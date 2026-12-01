import json
import sqlite3
from io import BytesIO

import openpyxl

from helpers import create_app
from test_importer import appointment
from test_workflow import rig, upload, prepare, start, finish


def test_history_survives_export_reload_new_report_and_restart(rig):
    batch = prepare(rig, upload(rig, [appointment(), appointment('A2', Mobile='0550000102')]))
    start(rig, batch)
    finish(rig, key='2')
    rig.worker.tick()
    finish(rig, index=1, key='1')
    first = rig.client.get('/api/workflow/history').json
    assert first['total'] == 2
    ids = {row['call_id'] for row in first['rows']}
    assert {r['call']['patient_response'] for r in first['rows']} == {'CONFIRMED', 'RESCHEDULE_REQUESTED'}
    for url in ('/api/batches/' + batch['id'] + '/export', '/api/workflow/history/export'):
        assert rig.client.get(url).status_code == 200
        reloaded = rig.app.test_client().get('/api/workflow/history').json
        assert {row['call_id'] for row in reloaded['rows']} == ids
    newer = upload(rig, [appointment('NEW')])
    assert newer['counts']['called'] == 0
    assert rig.worker.view(batch['id'])['state'] == 'archived'
    restarted = create_app(rig.folder).test_client()
    assert {row['call_id'] for row in restarted.get('/api/workflow/history').json['rows']} == ids
    assert restarted.get('/api/workflow/history?batch_id=' + newer['id']).json['total'] == 0
    assert restarted.get('/api/workflow/history?batch_id=' + batch['id']).json['total'] == 2


def test_history_keeps_saved_followup_on_older_report(rig):
    batch = prepare(rig, upload(rig))
    start(rig, batch)
    finish(rig, key='2')
    row = rig.client.get('/api/workflow/history').json['rows'][0]
    response = rig.client.post('/api/appointments/' + row['id'] + '/followup',
        json={'note': 'Patient requested an evening appointment', 'done': True}, headers=rig.headers)
    assert response.status_code == 200
    upload(rig, [appointment('NEW')])
    saved = rig.app.test_client().get('/api/workflow/history').json['rows'][0]
    assert saved['followup_done'] == 1
    assert saved['followup_note'] == 'Patient requested an evening appointment'


def test_history_includes_manual_calls_and_paginates_without_30_call_cutoff(rig):
    with sqlite3.connect(rig.folder / 'calls.sqlite3') as conn:
        for index in range(55):
            conn.execute("INSERT INTO calls (id,phone,created,status,token_hash,callbacks,mode) VALUES (?,?,?,'terminated','private',0,'test')",
                         (f'manual-{index:02}', '+966500000100', 100 + index))
    first = rig.client.get('/api/workflow/history').json
    second = rig.client.get('/api/workflow/history?offset=50').json
    assert first['total'] == second['total'] == 55
    assert len(first['rows']) == 50 and len(second['rows']) == 5
    assert first['rows'][0]['call_id'] == 'manual-54'
    assert len({row['call_id'] for row in first['rows'] + second['rows']}) == 55
    assert all('token_hash' not in row['call'] for row in first['rows'])
    assert all(not row['can_callback'] and not row['id'] for row in first['rows'])
    compact = rig.client.get('/api/workflow/history?limit=10&offset=10').json
    assert compact['limit'] == 10 and len(compact['rows']) == 10 and compact['total'] == 55
    assert compact['rows'][0]['call_id'] == 'manual-44'
    exported = openpyxl.load_workbook(BytesIO(rig.client.get('/api/workflow/history/export').data))
    assert '55' in exported.active['A3'].value


def test_history_export_keeps_each_retry_outcome(rig):
    batch = prepare(rig, upload(rig))
    start(rig, batch)
    finish(rig, key='')
    rig.worker.tick()
    source = rig.client.get('/api/workflow/history').json['rows'][0]
    retry = rig.client.post('/api/appointments/' + source['id'] + '/retry',
        json={'kind': 'no_response', 'previous_call_id': source['call_id']}, headers=rig.headers)
    assert retry.status_code == 201
    with sqlite3.connect(rig.folder / 'calls.sqlite3') as conn:
        conn.execute('UPDATE calls SET created=created-30')
    start(rig, retry.json['batch'])
    finish(rig, index=1, key='1')
    rows = rig.client.get('/api/workflow/history').json['rows']
    assert len(rows) == 2
    assert {row['call']['patient_response'] for row in rows} == {'NO_RESPONSE', 'CONFIRMED'}
    assert all(len(row['attempts']) == 2 for row in rows)
    book = openpyxl.load_workbook(BytesIO(rig.client.get('/api/workflow/history/export').data))
    assert {book.active['G7'].value, book.active['G8'].value} == {'لم يرد / لم يختر', 'أكد الحضور'}
    assert book.active['G7'].comment and book.active['G8'].comment


def test_history_access_and_invalid_offset(rig):
    assert rig.client.get('/api/workflow/history?offset=bad').status_code == 400
    for path in ('/api/workflow/history', '/api/workflow/history/export'):
        assert rig.client.get(path, environ_base={'REMOTE_ADDR': '203.0.113.8'}).status_code == 403


def test_history_doctor_and_name_filters_count_all_pages_and_scope_exports(rig):
    doctor = "د. تجريبي & Test'Fixture"
    report = upload(rig, [appointment(f'A-{index}', Patient=f'Patient {index}',
        Doctor=doctor if index < 12 else 'Doctor B') for index in range(14)] +
        [appointment('uncalled', Doctor='Uncalled doctor')])
    other_report = upload(rig, [appointment('elsewhere', Doctor='Doctor C')])
    with rig.worker.db() as conn:
        for index, row in enumerate(report['rows'] + other_report['rows']):
            if row['appointment_id'] == 'uncalled':
                continue
            call_id = f'doctor-call-{index}'
            conn.execute("INSERT INTO calls(id,phone,created,status,mode,appointment_ref,result,token_hash,callbacks) "
                         "VALUES(?,?,?,'terminated','appointment',?,?,'test',0)",
                         (call_id, row['phone'], index + 100, row['appointment_id'], '2' if index == 0 else '1'))
            conn.execute('UPDATE appointment_rows SET call_id=? WHERE id=?', (call_id, row['id']))

    catalog = rig.client.get('/api/workflow/history', query_string={'limit': 1}).json
    assert catalog['rows'][0]['doctor'] == 'Doctor C'
    assert set(catalog['doctors']) == {doctor, 'Doctor B', 'Doctor C'}
    for view in ('appointments', 'attempts'):
        filters = {'doctor': doctor, 'batch_id': report['id'], 'view': view, 'limit': 10}
        first = rig.client.get('/api/workflow/history', query_string=filters).json
        second = rig.client.get('/api/workflow/history', query_string={**filters, 'offset': 10}).json
        assert first['total'] == second['total'] == 12
        assert len(first['rows']) == 10 and len(second['rows']) == 2
        assert set(first['doctors']) == set(second['doctors']) == {doctor, 'Doctor B'}
        assert {row['doctor'] for row in first['rows'] + second['rows']} == {doctor}
        assert len({row['call_id'] for row in first['rows'] + second['rows']}) == 12
        attention = rig.client.get('/api/workflow/history', query_string={**filters, 'attention': '1'}).json
        assert attention['total'] == 1 and attention['rows'][0]['patient_name'] == 'Patient 0'
        patient = rig.client.get('/api/workflow/history', query_string={**filters, 'appointment_id': 'A-3'}).json
        assert patient['total'] == 1 and patient['rows'][0]['patient_name'] == 'Patient 3'

    missing = rig.client.get('/api/workflow/history', query_string={'doctor': "' OR 1=1 --"}).json
    assert missing['total'] == 0 and missing['rows'] == []
    assert set(missing['doctors']) == {doctor, 'Doctor B', 'Doctor C'}
    export = rig.client.get('/api/workflow/history/export', query_string={'doctor': doctor, 'batch_id': report['id']})
    assert export.status_code == 200
    sheet = openpyxl.load_workbook(BytesIO(export.data)).active
    assert {sheet.cell(row, 4).value for row in range(6, sheet.max_row + 1) if sheet.cell(row, 4).value} == {
        f'Patient {index}' for index in range(12)}
    assert sheet['A6'].value == 'اسم الطبيب: ' + doctor

    # Name filtering applies before the page limit and combines with the other filters.
    for view in ('appointments', 'attempts'):
        filters = {'search': ' pATient 1 ', 'batch_id': report['id'], 'view': view, 'limit': 2}
        assert rig.client.get('/api/workflow/history', query_string=filters).json['total'] == 5
        filters['doctor'] = doctor
        first = rig.client.get('/api/workflow/history', query_string=filters).json
        second = rig.client.get('/api/workflow/history', query_string={**filters, 'offset': 2}).json
        assert first['total'] == second['total'] == 3
        assert len(first['rows']) == 2 and len(second['rows']) == 1
        assert {row['patient_name'] for row in first['rows'] + second['rows']} == {'Patient 1', 'Patient 10', 'Patient 11'}
        assert set(first['doctors']) == {doctor, 'Doctor B'}
        assert rig.client.get('/api/workflow/history', query_string={**filters, 'attention': '1'}).json['total'] == 0
        assert rig.client.get('/api/workflow/history', query_string={**filters, 'batch_id': other_report['id']}).json['total'] == 0
    filters = {'search': 'pATient 1', 'doctor': doctor, 'batch_id': report['id']}
    sheet = openpyxl.load_workbook(BytesIO(rig.client.get('/api/workflow/history/export', query_string=filters).data)).active
    assert {sheet.cell(row, 4).value for row in range(6, sheet.max_row + 1) if sheet.cell(row, 4).value} == {
        'Patient 1', 'Patient 10', 'Patient 11'}


def test_history_name_search_matches_manual_names_literally_and_keeps_latest_attempt(rig):
    names = ['Earlier name', 'مراجع تجريبي', "Patient Test'Fixture", r'Name%_\Test']
    with rig.worker.db() as conn:
        for index, name in enumerate(names):
            call_id = f'name-search-{index}'
            conn.execute("INSERT INTO calls(id,phone,created,status,mode,appointment_ref,result,token_hash,callbacks) "
                         "VALUES(?,?,?,'terminated','appointment',?,'1','test',0)",
                         (call_id, '+966500000104', index + 100, 'same-appointment' if index < 2 else call_id))
            conn.execute('INSERT INTO manual_appointments(call_id,snapshot) VALUES(?,?)',
                         (call_id, json.dumps({'patient_name': name, 'doctor': 'Only doctor name'})))
        conn.execute("INSERT INTO calls(id,phone,created,status,mode,token_hash,callbacks) "
                     "VALUES('greeting','+966500000104',200,'terminated','test','test',0)")
    for search, expected in [(' تجريبي ', [names[1]]), ("test'FIXTURE", [names[2]]), ('%', [names[3]]),
                             ('_', [names[3]]), ('\\', [names[3]]), ("' OR 1=1 --", []), ('Only doctor name', [])]:
        history = rig.client.get('/api/workflow/history', query_string={'search': search}).json
        assert history['total'] == len(expected)
        assert [row['patient_name'] for row in history['rows']] == expected
    assert rig.client.get('/api/workflow/history', query_string={'search': '  '}).json['total'] == 5
    assert rig.client.get('/api/workflow/history', query_string={'search': 'Earlier'}).json['total'] == 1
    assert rig.client.get('/api/workflow/history', query_string={'search': 'Earlier', 'view': 'appointments'}).json['total'] == 0
    exported = rig.client.get('/api/workflow/history/export', query_string={'search': 'تجريبي'})
    sheet = openpyxl.load_workbook(BytesIO(exported.data)).active
    assert sheet.max_row == 7 and sheet['D7'].value == names[1]


def test_history_doctor_filter_includes_manual_appointments_and_keeps_latest_attempt(rig):
    with rig.worker.db() as conn:
        for index, doctor in enumerate(('Earlier doctor', 'Latest doctor', '')):
            call_id = f'manual-doctor-{index}'
            conn.execute("INSERT INTO calls(id,phone,created,status,mode,appointment_ref,result,token_hash,callbacks) "
                         "VALUES(?,?,?,'terminated','appointment',?,'1','test',0)",
                         (call_id, '+966500000104', index + 100, 'same-appointment' if index < 2 else 'no-doctor'))
            conn.execute('INSERT INTO manual_appointments(call_id,snapshot) VALUES(?,?)',
                         (call_id, json.dumps({'patient_name': 'Manual patient', 'doctor': doctor})))
    attempts = rig.client.get('/api/workflow/history', query_string={'doctor': 'Earlier doctor'}).json
    assert attempts['total'] == 1 and attempts['rows'][0]['doctor'] == 'Earlier doctor'
    assert set(attempts['doctors']) == {'Earlier doctor', 'Latest doctor'}
    grouped = rig.client.get('/api/workflow/history', query_string={'view': 'appointments', 'doctor': 'Earlier doctor'}).json
    assert grouped['total'] == 0  # A filter must not bring an older attempt back as the latest result.
    assert grouped['doctors'] == ['Latest doctor']
    latest = rig.client.get('/api/workflow/history', query_string={'view': 'appointments', 'doctor': 'Latest doctor'}).json
    assert latest['total'] == 1 and latest['rows'][0]['call_id'] == 'manual-doctor-1'
    assert latest['rows'][0]['patient_name'] == 'Manual patient'


def test_report_and_history_reuse_connections_for_nested_call_results(rig, monkeypatch):
    batch = prepare(rig, upload(rig, [appointment(), appointment('A2', Mobile='0550000102')]))
    start(rig, batch)
    finish(rig, key='1')
    rig.worker.tick()
    finish(rig, index=1, key='2')
    original_connect = sqlite3.connect
    opened = []

    def counted_connect(*args, **kwargs):
        opened.append(1)
        return original_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, 'connect', counted_connect)
    for path in ('/api/batches/' + batch['id'], '/api/workflow/history?view=appointments'):
        opened.clear()
        response = rig.client.get(path)
        assert response.status_code == 200
        rows = response.json.get('batch', response.json)['rows']
        assert len(rows) == 2
        assert {row['call']['patient_response'] for row in rows} == {'CONFIRMED', 'RESCHEDULE_REQUESTED'}
        assert all(row['activity']['latest_call']['id'] == row['call']['id'] for row in rows)
        assert all('token_hash' not in row['call'] for row in rows)
        # Nested call/reminder reads must not open a new connection every time.
        assert len(opened) <= 8
