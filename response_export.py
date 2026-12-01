"""Staff-facing Arabic call reports and an importable Friday call workbook."""
from collections import Counter
from datetime import datetime
from io import BytesIO
import re

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from appointments import RIYADH, normalized


HEADERS = ["تاريخ الموعد", "وقت الموعد", "رقم الملف", "اسم المريض", "الجوال",
           "حالة الحجز", "نتيجة الاتصال", "المتابعة المطلوبة", "ملاحظات الموظف"]
RESPONSES = {
    "CONFIRMED": "أكد الحضور", "CANCELLATION_REQUESTED": "طلب إلغاء الموعد",
    "RESCHEDULE_REQUESTED": "طلب تغيير الموعد", "NO_RESPONSE": "لم يرد / لم يختر",
    "UNKNOWN": "نتيجة غير محسومة", "PENDING": "بانتظار الرد",
}
REASONS = {
    "blocked_slot": "فترة محجوزة دون موعد", "missing_patient": "اسم المريض غير مسجل",
    "missing_date": "تاريخ الموعد غير صالح", "missing_time": "وقت الموعد غير صالح",
    "missing_doctor": "اسم الطبيب غير مسجل", "missing_phone": "رقم الجوال مفقود أو غير صالح",
    "ambiguous_phone": "تحقق من رقم الجوال؛ يوجد أكثر من رقم",
    "duplicate_appointment": "راجع الموعد المكرر في الكشف", "invalid_appointment_id": "راجع بيانات الموعد",
    "conflicting_date": "صحّح تعارض تاريخ الموعد ووقته", "already_submitted": "راجع نتيجة الاتصال السابق",
    "changed_named_appointment": "راجع بيانات الموعد الذي سبق الاتصال به",
    "not_unconfirmed": "الحجز لا يحتاج اتصال تأكيد", "excluded_by_staff": "استبعده الموظف من الاتصال",
}
STATUSES = {
    "unconfirmed": "غير مؤكد", "confirmed": "مؤكد", "cancelled": "ملغي", "canceled": "ملغي",
    "arrived": "حضر", "checkedin": "حضر", "noshow": "لم يحضر", "completed": "مكتمل",
    "manualblocked": "فترة محجوزة", "rescheduled": "تم تغيير الموعد",
}


def booking_status(value):
    if not value:
        return "غير مسجلة"
    return STATUSES.get(normalized(value), value if re.search(r"[\u0600-\u06ff]", value) else "حالة أخرى")


def latest_attempt(row):
    attempts = row.get("attempts", [])
    latest = attempts[-1] if attempts else row
    call = latest.get("call")
    if not call and latest.get("call_id"):
        call = {"status": "unknown", "patient_response": "UNKNOWN"}
    return latest, call


def outcome(call):
    if not call:
        return "لم يتم الاتصال"
    if call.get("status") == "rejected":
        return "تعذر بدء الاتصال"
    if call.get("status") == "unknown":
        return "نتيجة غير محسومة"
    return RESPONSES.get(call.get("patient_response"), "بانتظار الرد")


def followup(row, latest, call):
    if call:
        receipt = (call.get('whatsapp') or {}).get('staff_confirmation') or {}
        if receipt and not receipt.get('superseded_by'):
            return 'تم تأكيد الموعد بواسطة الموظف وجدولة واتساب'
        if latest.get("followup_done"):
            return "تمت المتابعة"
        if call.get("status") == "unknown":
            return "تم التحقق من سجل مقسم" if latest.get("reconciled") else "تحقق من سجل مقسم"
        if call.get("status") == "rejected":
            return "راجع سبب تعذر الاتصال"
        return {"CONFIRMED": "لا توجد متابعة مطلوبة", "CANCELLATION_REQUESTED": "راجع طلب الإلغاء في نظام الحجز",
                "RESCHEDULE_REQUESTED": "تواصل مع المريض لتحديد موعد", "NO_RESPONSE": "أعد الاتصال بالمريض",
                "UNKNOWN": "تحقق من سجل مقسم", "PENDING": "انتظر انتهاء المكالمة"}.get(
                    call.get("patient_response"), "تحقق من نتيجة الاتصال")
    reasons = row.get("reasons", []) or ([] if row.get("selected", 1) else ["excluded_by_staff"])
    if "not_unconfirmed" in reasons:
        return REASONS["not_unconfirmed"]
    return "؛ ".join(dict.fromkeys(REASONS.get(reason, "راجع بيانات الموعد") for reason in reasons)) or "جاهز للاتصال"


def build_response_export(batch, clinic=""):
    book = Workbook()
    sheet = book.active
    sheet.title = "نتائج الاتصالات"
    sheet.sheet_view.rightToLeft = True
    sheet.sheet_view.showGridLines = False
    sheet.sheet_view.zoomScale = 85
    # Keep source order and excluded patients; skip empty/blocked availability slots.
    rows = [r for r in batch["rows"] if r.get("patient_name") or r.get("file_number") or r.get("appointment_id")]
    has_whatsapp = any((latest_attempt(r)[1] or {}).get('whatsapp') for r in rows)
    headers = HEADERS + (['حالة واتساب'] if has_whatsapp else [])
    outcomes = Counter(outcome(latest_attempt(r)[1]) for r in rows)
    generated = datetime.now(RIYADH).strftime("%d/%m/%Y %H:%M")
    dates = "، ".join(datetime.fromisoformat(d).strftime("%d/%m/%Y") for d in batch.get("report_dates", []))
    is_history = batch.get("all_calls", False)
    summaries = [f"{'عدد المكالمات' if is_history else 'عدد المواعيد'}: {len(rows)}"] + [f"{label}: {count}" for label, count in outcomes.items()]

    def write_line(values):
        sheet.append(values)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                # Patient names, phone numbers and staff notes must never become Excel formulas.
                cell.data_type = "s"
            cell.font = Font(name="Arial", size=11, color="243A32")
            cell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True, readingOrder=2)
        return sheet.max_row

    def banner(text, fill, size=11, color="243A32"):
        number = write_line([text])
        sheet.merge_cells(start_row=number, start_column=1, end_row=number, end_column=len(headers))
        cell = sheet.cell(number, 1)
        cell.fill = PatternFill("solid", fgColor=fill)
        cell.font = Font(name="Arial", size=size, bold=True, color=color)
        sheet.row_dimensions[number].height = 30
        return number

    banner(("سجل جميع المكالمات" if is_history else "كشف المواعيد ونتائج الاتصالات") + (" — " + clinic if clinic else ""), "246D50", 18, "FFFFFF")
    banner("مواعيد: " + (dates or "غير محددة") + "     |     تم التصدير: " + generated + " بتوقيت السعودية", "EEF4EA")
    banner("     |     ".join(summaries), "F7F9F4")
    sheet.row_dimensions[3].height = 42
    banner(("كل محاولة اتصال محفوظة • وقت الاتصال في ملاحظة خلية النتيجة" if is_history else "آخر نتيجة لكل موعد • طلب الإلغاء أو التغيير يحتاج متابعة الموظف في نظام الحجز"), "FFFFFF")
    write_line(headers)
    sheet.row_dimensions[5].height = 30
    for cell in sheet[5]:
        cell.fill = PatternFill("solid", fgColor="DCE8D5")
        cell.font = Font(name="Arial", size=11, bold=True, color="243A32")

    current_doctor = None
    patient_index = 0
    edge = Side(style="hair", color="DCE5DC")
    for row in rows:
        doctor = row.get("doctor") or "غير مسجل"
        if doctor != current_doctor:
            banner("اسم الطبيب: " + doctor, "E5EEE0", 12)
            current_doctor = doctor
        latest, call = latest_attempt(row)
        result = outcome(call)
        try:
            day = datetime.fromisoformat(row["date"]).date()
        except (ValueError, KeyError):
            day = "غير مسجل"
        try:
            hour, minute = map(int, row["time"].split(":"))
            clock = f"{hour % 12 or 12}:{minute:02d} " + ("ص" if hour < 12 else "م")
        except (ValueError, KeyError):
            clock = "غير مسجل"
        phone = row.get("phone", "")
        if phone.startswith("+9665") and len(phone) == 13:
            phone = "0" + phone[4:]
        whatsapp = (call or {}).get('whatsapp')
        wa_label = ''
        if whatsapp:
            wa_status = whatsapp.get('delivery_status') if whatsapp['state'] == 'accepted' else whatsapp['state']
            wa_label = {'scheduled': 'مجدول', 'submitting': 'جارٍ الإرسال', 'accepted': 'استلمته كرزون',
                'sending': 'جارٍ الإرسال لدى كرزون', 'sent': 'تم الإرسال', 'delivered': 'تم التسليم',
                'seen': 'تمت القراءة', 'failed': 'فشل التسليم', 'uncertain': 'إرسال غير محسوم؛ تحقق من كرزون',
                'blocked': 'تحتاج مراجعة الإعدادات', 'cancelled': 'ملغى', 'expired': 'انتهى تاريخ الموعد'}.get(wa_status, 'استلمته كرزون')
            wa_label += ' — ' + datetime.fromtimestamp(whatsapp['due'], RIYADH).strftime('%d/%m/%Y %H:%M')
        number = write_line([day, clock, row.get("file_number", ""), row.get("patient_name") or "غير مسجل",
                             phone, booking_status(row.get("status", "")), result,
                             followup(row, latest, call), latest.get("followup_note", "")] + ([wa_label] if has_whatsapp else []))
        patient_index += 1
        sheet.cell(number, 1).number_format = "dd/mm/yyyy"
        for column in (3, 5):
            sheet.cell(number, column).number_format = "@"
            sheet.cell(number, column).alignment = Alignment(horizontal="center", vertical="center", readingOrder=1)
        for cell in sheet[number]:
            cell.border = Border(bottom=edge)
            cell.fill = PatternFill("solid", fgColor="F7FAF5" if patient_index % 2 == 0 else "FFFFFF")
        result_cell = sheet.cell(number, 7)
        result_cell.font = Font(name="Arial", size=11, bold=True, color="243A32")
        color = "DDEEDC" if result == RESPONSES["CONFIRMED"] else "FFF0D9" if call and call.get("patient_response") in (
            "CANCELLATION_REQUESTED", "RESCHEDULE_REQUESTED", "NO_RESPONSE", "UNKNOWN") else "EDF1ED"
        result_cell.fill = PatternFill("solid", fgColor=color)
        if is_history and call and call.get("created"):
            called_at = datetime.fromtimestamp(call["created"], RIYADH).strftime("%d/%m/%Y %H:%M:%S")
            result_cell.comment = Comment("وقت الاتصال: " + called_at + "\n" + (row.get("filename") or "اتصال يدوي"), "سجل الاتصالات")
        # History stays available without adding columns/sheets to the staff report.
        if len(row.get("attempts", [])) > 1:
            lines = []
            for index, attempt in enumerate(row["attempts"], 1):
                attempt_call = attempt.get("call")
                when = datetime.fromtimestamp(attempt_call["created"], RIYADH).strftime("%d/%m/%Y %H:%M") if attempt_call and attempt_call.get("created") else ""
                lines.append(f"المحاولة {index}: {outcome(attempt_call)} — {when}")
            result_cell.comment = Comment("\n".join(lines), "سجل الاتصالات")
        longest = max(len(str(latest.get("followup_note", ""))) // 30, len(str(row.get("patient_name", ""))) // 24)
        sheet.row_dimensions[number].height = max(42, min(240, 18 * (longest + 2)))

    if not rows:
        banner("لا توجد مواعيد مرضى في هذا الكشف", "F7F9F4")
    for index, width in enumerate((14, 12, 13, 27, 18, 16, 24, 29, 34) + ((28,) if has_whatsapp else ()), 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A6"
    sheet.print_title_rows = "1:5"
    sheet.print_options.horizontalCentered = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.print_area = f"A1:{get_column_letter(len(headers))}{sheet.max_row}"
    sheet.oddFooter.center.text = "صفحة &P من &N"
    sheet.page_margins.left = sheet.page_margins.right = 0.25
    output = BytesIO()
    book.save(output)
    output.seek(0)
    return output


def build_friday_export(plans, clinic=''):
    """One patient per row, using the same headers accepted by Confirmed WhatsApp."""
    book = Workbook()
    sheet = book.active
    sheet.title = 'اتصالات الجمعة'
    sheet.sheet_view.rightToLeft = True
    sheet.sheet_view.showGridLines = False
    headers = ['اسم المريض', 'الجوال', 'اسم الطبيب', 'تاريخ الموعد', 'وقت الموعد',
               'حالة الموعد', 'موعد اتصال الجمعة', 'حالة اتصال الجمعة', 'نتيجة اتصال الجمعة',
               'متابعة الموظف', 'ملاحظات الموظف', 'معرف الموعد', 'رقم الملف']
    states = {'scheduled':'مجدول', 'preparing':'جارٍ تجهيز التسجيل', 'queued':'بانتظار الاتصال',
              'paused':'متوقف مؤقتاً', 'blocked':'يحتاج مراجعة', 'calling':'المكالمة جارية',
              'complete':'انتهى الاتصال', 'cancelled':'أُلغي اتصال الجمعة', 'expired':'انتهت مهلة الاتصال',
              'failed':'تعذر بدء الاتصال', 'uncertain':'نتيجة غير محسومة'}

    def append(values):
        sheet.append(values)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = 's'  # Preserve phones/IDs and never evaluate imported text.
            cell.font = Font(name='Arial', size=11, color='243A32')
            cell.alignment = Alignment(horizontal='right', vertical='center', wrap_text=True)

    for text in ('اتصالات الجمعة ونتائج المواعيد' + (' — ' + clinic if clinic else ''),
                 'ارفع هذا الملف في واتساب المؤكد؛ تُقبل المواعيد ذات الحالة «مؤكد» فقط بعد المراجعة.',
                 'الحالة وقت التصدير: ' + datetime.now(RIYADH).strftime('%d/%m/%Y %H:%M') + ' · عدد المواعيد: ' + str(len(plans))):
        append([text])
        sheet.merge_cells(start_row=sheet.max_row, start_column=1, end_row=sheet.max_row, end_column=len(headers))
        sheet.row_dimensions[sheet.max_row].height = 28
    sheet['A1'].fill = PatternFill('solid', fgColor='246D50')
    sheet['A1'].font = Font(name='Arial', size=16, bold=True, color='FFFFFF')
    append(headers)
    for cell in sheet[4]:
        cell.fill = PatternFill('solid', fgColor='DCE8D5')
        cell.font = Font(name='Arial', size=11, bold=True, color='243A32')
    for plan in plans:
        details = plan['appointment']
        response = plan['patient_response']
        if not response:
            response = 'NO_RESPONSE' if plan['call_status'] == 'terminated' else 'PENDING'
        call = {'status':plan['call_status'] or 'unknown', 'patient_response':response} if plan['call_id'] else None
        staff = 'أكد الموعد بواسطة الموظف' if plan['staff_confirmed'] else 'تمت المتابعة' if plan['followup_done'] else ''
        append([details.get('patient_name', ''), details.get('phone', ''), details.get('doctor', ''),
                datetime.fromisoformat(details['date']).date(), datetime.strptime(details['time'], '%H:%M').time(),
                plan['appointment_status'], datetime.fromtimestamp(plan['due'], RIYADH).replace(tzinfo=None),
                states.get(plan['state'], 'تحتاج مراجعة'), outcome(call), staff, plan['followup_note'],
                plan['appointment_key'], details.get('file_number', '')])
        number = sheet.max_row
        sheet.cell(number, 4).number_format = 'dd/mm/yyyy'
        sheet.cell(number, 5).number_format = 'hh:mm'
        sheet.cell(number, 7).number_format = 'dd/mm/yyyy hh:mm'
        for column in (2, 12, 13):
            sheet.cell(number, column).number_format = '@'
        sheet.cell(number, 6).fill = PatternFill('solid', fgColor='DDEEDC' if plan['appointment_status'] == 'مؤكد' else 'FFF0D9')
        sheet.row_dimensions[number].height = 42
    for column, width in enumerate((28, 19, 25, 15, 13, 23, 23, 24, 25, 28, 36, 20, 15), 1):
        sheet.column_dimensions[get_column_letter(column)].width = width
    sheet.column_dimensions['L'].hidden = True  # Preserve identity for import without showing internal hashes.
    sheet.freeze_panes = 'A5'
    sheet.auto_filter.ref = f'A4:M{sheet.max_row}'
    sheet.print_title_rows = '1:4'
    sheet.page_setup.orientation = 'landscape'
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    output = BytesIO()
    book.save(output)
    output.seek(0)
    return output
