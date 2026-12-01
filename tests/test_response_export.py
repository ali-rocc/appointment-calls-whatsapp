from datetime import date
from pathlib import Path

from openpyxl import load_workbook

from appointments import parse_report
from response_export import build_response_export


def row(**changes):
    item = dict(patient_name='مراجع تجريبي', file_number='00123', doctor='د. تجريبي', date='2026-10-01',
                time='12:00', phone='+966500000101', status='Unconfirmed', reasons=[], selected=1,
                call=None, attempts=[], followup_note='', followup_done=0)
    item.update(changes)
    return item


def report(rows):
    return load_workbook(build_response_export({'rows':rows, 'report_dates':['2026-10-01']}, 'عيادة الاختبار'))


def test_one_arabic_sheet_preserves_doctor_sections_and_source_order():
    book = report([row(), row(patient_name='بديل', status='Confirmed'),
                   row(patient_name='اختبار', doctor='د. نموذجي', time='00:00')])
    assert book.sheetnames == ['نتائج الاتصالات']
    sheet = book.active
    assert sheet.sheet_view.rightToLeft
    assert sheet.freeze_panes == 'A6'
    assert sheet['A6'].value == 'اسم الطبيب: د. تجريبي'
    assert sheet['A9'].value == 'اسم الطبيب: د. نموذجي'
    assert [sheet.cell(i,4).value for i in (7,8,10)] == ['مراجع تجريبي','بديل','اختبار']
    assert sheet['A7'].value.date() == date(2026,10,1)
    assert sheet['B7'].value == '12:00 م' and sheet['B10'].value == '12:00 ص'
    assert sheet['C7'].value == '00123' and sheet['E7'].value == '0500000101'
    assert sheet['F7'].value == 'غير مؤكد' and sheet['F8'].value == 'مؤكد'
    assert sheet['G7'].value == 'لم يتم الاتصال'
    assert sheet.max_column == 9
    assert sheet.page_setup.fitToWidth == 1


def test_exclusions_and_response_actions_are_readable_arabic():
    rows = [row(phone='', reasons=['missing_phone']), row(selected=0),
            row(status='Confirmed', reasons=['not_unconfirmed','missing_phone']),
            row(call={'status':'rejected','patient_response':'NO_RESPONSE'}),
            row(call={'status':'unknown','patient_response':'UNKNOWN'}),
            row(call={'status':'terminated','patient_response':'CANCELLATION_REQUESTED'})]
    sheet = report(rows).active
    assert [sheet.cell(i,8).value for i in range(7,13)] == [
        'رقم الجوال مفقود أو غير صالح', 'استبعده الموظف من الاتصال', 'الحجز لا يحتاج اتصال تأكيد',
        'راجع سبب تعذر الاتصال', 'تحقق من سجل مقسم', 'راجع طلب الإلغاء في نظام الحجز']
    assert sheet['G10'].value == 'تعذر بدء الاتصال'
    assert sheet['G12'].value == 'طلب إلغاء الموعد'
    assert all('NOT_ATTEMPTED' not in str(c.value) and 'NO_RESPONSE' not in str(c.value) for line in sheet for c in line)


def test_latest_attempt_and_followup_on_original_report_without_extra_sheet():
    sheet = report([row(call={'status':'terminated','patient_response':'NO_RESPONSE'}, attempts=[
        {'call':{'status':'terminated','patient_response':'NO_RESPONSE','created':100}},
        {'call':{'status':'terminated','patient_response':'RESCHEDULE_REQUESTED','created':200},
         'followup_done':1, 'followup_note':'تم التواصل وتغيير الموعد'}])]).active
    assert sheet['G7'].value == 'طلب تغيير الموعد'
    assert sheet['H7'].value == 'تمت المتابعة'
    assert sheet['I7'].value == 'تم التواصل وتغيير الموعد'
    assert 'المحاولة 1' in sheet['G7'].comment.text
    assert 'طلب تغيير الموعد: 1' in sheet['A3'].value


def test_imported_text_is_never_exported_as_formula():
    sheet = report([row(patient_name='=1+1', file_number='001', phone='+447700900123', followup_note='=HYPERLINK("bad")')]).active
    for cell in ('D7','E7','I7'):
        assert sheet[cell].data_type == 's'
    assert sheet['I7'].value == '=HYPERLINK("bad")'
