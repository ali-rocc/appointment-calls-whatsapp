from datetime import datetime, time
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
import pytest

from appointments import parse_report, find_phone
from call_scripts import DEFAULT_PROFILE, script_for

HEADERS = ['Appointment ID', 'Patient', 'File.N', 'Doctor', 'Date', 'Time', 'Statu', 'Mobile', 'Notes', 'Type']


def workbook(rows, headers=HEADERS):
    book = Workbook()
    sheet = book.active
    sheet.title = 'Appointments'
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def appointment(identifier='A-1', **changes):
    row = dict(zip(HEADERS, [identifier, 'مراجع تجريبي', '00123', 'د. تجريبي', datetime(2026, 10, 1), time(12, 0),
                             'غير مؤكد', '0500000101', '', 'Work']))
    row.update(changes)
    return [row[h] for h in HEADERS]


def test_grouped_report_carries_only_doctor():
    book = Workbook()
    sheet = book.active
    sheet.append(['Clinic report'])
    sheet.append(['Patient', 'File.N', 'Time', 'Date', 'Mobile', 'Statu', 'Appointment ID'])
    sheet.append(['د. تجريبي', None, None, None, None, 'Doctor Name اسم الطبيب'])
    sheet.merge_cells('A3:E3')
    sheet.append(['مراجع', '00123', datetime(2026,10,1,13), datetime(2026,10,1), '0500000101', 'غير مؤكد', 'A1'])
    sheet.append([None, None, datetime(2026,10,1,14), datetime(2026,10,1), None, 'ManualBlocked'])
    sheet.append(['بديل', '00124', time(14), datetime(2026,10,1), None, 'غير مؤكد', 'A2'])
    output=BytesIO();book.save(output)
    rows=parse_report(output.getvalue(),'report.xlsx','2026-10-01')['rows']
    assert rows[0]['doctor']=='د. تجريبي'
    assert rows[0]['time']=='13:00'
    assert rows[0]['file_number']=='00123'
    assert not rows[0]['reasons']
    assert 'blocked_slot' in rows[1]['reasons']
    assert rows[1]['patient_name']==''
    assert rows[2]['phone']=='' and 'missing_phone' in rows[2]['reasons']




@pytest.mark.parametrize('mobile,notes,expected,reason',[
    ('0500000101','0550000102','+966500000101',None),
    ('','Call ٠٥٠٠٠٠٠١٠١ please','+966500000101',None),
    ('bad','0500000101 / 0550000102','','ambiguous_phone'),
    ('','0500000101 0550000102','','ambiguous_phone'),
    ('','File 500000101','','missing_phone'),
    ('','File 001234567; date 01/10/2026','','missing_phone'),
    (500000101,'','+966500000101',None),
    ('+9661234','','','missing_phone'),
])
def test_phone_precedence_and_notes(mobile,notes,expected,reason):
    phone,_,error=find_phone(mobile,notes)
    assert (phone,error)==(expected,reason)


def test_strict_eligibility_duplicates_and_formulas():
    rows=parse_report(workbook([
        appointment('A1'), appointment('A1'),
        appointment('A2', Statu='مؤكد'), appointment('A3',Date=datetime(2026,10,2)),
        appointment('', **{'File.N':'12345'}), appointment('A5',Mobile='=123456'),
        appointment('A6',Time=datetime(2026,10,2,12)),
    ]),'report.xlsx','2026-10-01')['rows']
    assert 'duplicate_appointment' in rows[0]['reasons'] and 'duplicate_appointment' in rows[1]['reasons']
    assert 'not_unconfirmed' in rows[2]['reasons']
    assert not rows[3]['reasons'] and rows[3]['date']=='2026-10-02'
    assert not rows[4]['reasons'] and rows[4]['reference_source']=='name'
    assert 'missing_phone' in rows[5]['reasons']
    assert 'conflicting_date' in rows[6]['reasons']


def test_unknown_or_corrupt_workbook_rejected():
    with pytest.raises(ValueError,match='invalid_workbook'):
        parse_report(b'not an excel file','r.xls')
    with pytest.raises(ValueError,match='unknown_report'):
        parse_report(workbook([['hello']],['Something']),'r.xlsx')


def test_scripts_use_general_greeting_patient_name_date_and_day_period():
    row=parse_report(workbook([appointment()]),'r.xlsx','2026-10-01')['rows'][0]
    profile={**DEFAULT_PROFILE,'clinic_ar':'عيادة الاختبار','clinic_en':'Test Clinic','doctor_english':{'د. تجريبي':'Example'}}
    script=script_for(row,profile)
    assert script.startswith('مرحباً، معكم عيادة الاختبار. هذا الاتصال بخصوص موعد المراجع مراجع تجريبي مع الدكتور تجريبي،')
    assert 'أكتوبر، الساعة 12:00 مساءً' in script
    assert 'A-1' not in script and '00123' not in script
    row.update(language='en',time='00:00')
    script=script_for(row,profile)
    assert script.startswith('Hello. This is Test Clinic. This call is about patient مراجع تجريبي.')
    assert 'October 1, at 12:00 A M' in script and 'Their appointment with Doctor Example' in script
    profile['doctor_english']={}
    with pytest.raises(ValueError,match='missing_doctor_english'):
        script_for(row,profile)


def test_name_reference_ignores_phone_and_row_but_separates_appointments():
    first=parse_report(workbook([appointment('', **{'File.N':''})]),'r.xlsx','2026-10-01')['rows'][0]
    changed=parse_report(workbook([appointment('',Mobile='0550000102', **{'File.N':'other'})]),'r.xlsx','2026-10-01')['rows'][0]
    later=parse_report(workbook([appointment('',Time=time(14))]),'r.xlsx','2026-10-01')['rows'][0]
    other_doctor=parse_report(workbook([appointment('',Doctor='Another doctor')]),'r.xlsx','2026-10-01')['rows'][0]
    assert not first['reasons']
    assert first['appointment_id']==changed['appointment_id']
    assert len({first['appointment_id'],later['appointment_id'],other_doctor['appointment_id']})==3
    duplicates=parse_report(workbook([appointment(''),appointment('')]),'r.xlsx','2026-10-01')['rows']
    assert all('duplicate_appointment' in r['reasons'] for r in duplicates)


def test_report_dates_are_not_limited_to_tomorrow():
    report=parse_report(workbook([
        appointment('PAST',Date=datetime(2026,9,1)),
        appointment('FUTURE',Date=datetime(2026,12,1)),
        appointment('BAD',Date='not a date'),
    ]),'r.xlsx','2026-10-01')
    assert report['report_dates']==['2026-09-01','2026-12-01']
    assert report['target_date']=='2026-09-01'
    assert all(not r['reasons'] for r in report['rows'][:2])
    assert 'missing_date' in report['rows'][2]['reasons']


@pytest.mark.parametrize('start,end', [
    ('00:00', '00:00'),
    ('00:00am', '12:00am'),
    ('12:00 AM', '00:00 AM'),
    ('12:00:00 am', '00:00:00am'),
    (time(0), time(0)),
    (datetime(2026, 10, 1), datetime(2026, 10, 1)),
    ('01/10/2026 12:00:00 AM', '01/10/2026 12:00:00 AM'),
    (0, 0),
])
def test_midnight_start_and_end_are_waiting_list(start, end):
    report = parse_report(workbook([appointment(Time=start) + [end]], HEADERS + ['End']), 'r.xlsx')
    row = report['rows'][0]
    assert row['time'] == row['end_time'] == '00:00'
    assert row['reasons'] == ['waiting_list']


@pytest.mark.parametrize('header', ['End Time', 'Appointment End Time', 'وقت الإنتهاء', 'وقت الانتهاء', 'وقت النهاية', 'وقت الإنتهاء\nEnd'])
def test_waiting_list_end_time_headers(header):
    row = parse_report(workbook([appointment(Time='00:00') + ['12:00am']], HEADERS + [header]), 'r.xlsx')['rows'][0]
    assert row['reasons'] == ['waiting_list']


@pytest.mark.parametrize('start,end', [
    ('12:00pm', '12:00 PM'),
    ('00:00', '00:30'),
    ('23:30', '12:00am'),
    ('00:00', None),
    ('00:00', 'invalid'),
    ('00:00', '=0'),
])
def test_waiting_list_requires_both_times_at_midnight(start, end):
    row = parse_report(workbook([appointment(Time=start) + [end]], HEADERS + ['End']), 'r.xlsx')['rows'][0]
    assert not row['reasons']
    if start == '12:00pm':
        assert row['time'] == row['end_time'] == '12:00'


def test_midnight_without_end_column_remains_eligible():
    row = parse_report(workbook([appointment(Time='00:00')]), 'r.xlsx')['rows'][0]
    assert not row['reasons']
