"""Read clinic reports without carrying patient data across rows."""
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from io import BytesIO
import hashlib
import json
import re
import unicodedata
from zipfile import ZipFile

import openpyxl
import xlrd

RIYADH = timezone(timedelta(hours=3), "Asia/Riyadh")


def tomorrow():
    return (datetime.now(RIYADH).date() + timedelta(days=1)).isoformat()


def text(value):
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def normalized(value):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text(value)).lower())


def assign_reference(record):
    """Keep a supplied booking ID, otherwise identify the named appointment locally.

    The generated value is internal; staff identify appointments by patient name.
    Do not use phones or row numbers: correcting/reordering them must not redial.
    """
    if record.get("appointment_id"):
        record.setdefault("reference_source", "booking")
        return
    record["reference_source"] = "name"
    fields = ("patient_name", "doctor", "date", "time")
    if all(record.get(field) for field in fields):
        identity = [normalized(record[field]) for field in fields]
        record["appointment_id"] = "NAME-" + hashlib.sha256(
            json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[:32]


ALIASES = {
    "appointment_id": ["Appointment ID", "AppointmentID", "Appointment Ref", "رقم الموعد", "معرف الموعد"],
    "patient_name": ["Patient", "Patient Name", "اسم المريض"],
    "file_number": ["File.N", "File Number", "Patient ID", "رقم الملف", "م.أساسي"],
    "doctor": ["Doctor", "Doctor Name", "اسم الطبيب"],
    "date": ["Date", "Appointment Date", "تاريخ البدء", "تاريخ الموعد"],
    "time": ["Time", "Start Time", "Appointment Time", "وقت البدء", "وقت الموعد"],
    "end_time": ["End", "End Time", "Appointment End Time", "وقت الإنتهاء", "وقت الانتهاء", "وقت النهاية"],
    "status": ["Statu", "Status", "Appointment Status", "حالة الموعد"],
    "phone": ["Mobile", "Phone", "Mobile Number", "رقم الجوال", "الجوال"],
    "notes": ["Notes", "ملاحظات"],
    "type": ["Type", "نوع الوقت"],
}
HEADER_NAMES = {normalized(alias): field for field, aliases in ALIASES.items() for alias in aliases}


def header_field(value):
    parts = re.split(r"[\n\r]+", text(value))
    return next((HEADER_NAMES[normalized(p)] for p in parts if normalized(p) in HEADER_NAMES), None)


def normalize_phone(value):
    number = "".join(str(unicodedata.digit(c)) if c.isdecimal() else c for c in text(value))
    number = re.sub(r"[\s()\-]", "", number)
    if number.startswith("00"):
        number = "+" + number[2:]
    if re.fullmatch(r"05\d{8}", number):
        number = "+966" + number[1:]
    elif re.fullmatch(r"5\d{8}", number):
        number = "+966" + number
    elif re.fullmatch(r"9665\d{8}", number):
        number = "+" + number
    if number.startswith("+966"):
        return number if re.fullmatch(r"\+9665\d{8}", number) else ""
    return number if re.fullmatch(r"\+[1-9]\d{7,14}", number) else ""


def find_phone(mobile, notes):
    primary = normalize_phone(mobile)
    if primary:
        return primary, "mobile", None
    notes = "".join(str(unicodedata.digit(c)) if c.isdecimal() else c for c in text(notes))
    candidates = set()
    local_pattern = r"(?<![\w+])(?:0|(?:\+966|00966|966)[ ()-]*)5(?:[ ()-]*\d){8}(?!\d)"
    local_matches = list(re.finditer(local_pattern, notes))
    for match in local_matches:
        candidate = normalize_phone(match.group())
        if candidate:
            candidates.add(candidate)
    # International numbers must be explicit. Never reinterpret a bare file ID in notes.
    for match in re.finditer(r"(?<![\w+])(?:\+|00)[1-9](?:[ ()-]*\d){7,14}(?!\d)", notes):
        if any(start.start() <= match.start() < start.end() for start in local_matches):
            continue
        candidate = normalize_phone(match.group())
        if candidate:
            candidates.add(candidate)
    if len(candidates) == 1:
        return candidates.pop(), "notes", None
    return "", "", "ambiguous_phone" if len(candidates) > 1 else "missing_phone"


def parse_date(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%Y %I:%M:%S %p", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text(value), fmt).date().isoformat()
        except ValueError:
            pass
    return ""


def parse_time(value):
    if isinstance(value, datetime):
        return value.strftime("%H:%M")
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1:
        minutes = round(value * 24 * 60) % 1440
        return f"{minutes // 60:02d}:{minutes % 60:02d}"
    value_text = re.sub(r"\s*(am|pm)$", r" \1", text(value), flags=re.IGNORECASE)
    # Some reports mix the 24-hour midnight hour with an AM suffix.
    value_text = re.sub(r"(?<![\d:])00(?=:\d{2}(?::\d{2})? am$)", "12", value_text, flags=re.IGNORECASE)
    for fmt in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M:%S %p", "%d/%m/%Y %I:%M:%S %p", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value_text, fmt).strftime("%H:%M")
        except ValueError:
            pass
    return ""


def workbook_rows(content, filename):
    if len(content) > 10 * 1024 * 1024:
        raise ValueError("workbook_too_large")
    sheets = []
    try:
        if filename.lower().endswith(".xls"):
            book = xlrd.open_workbook(file_contents=content, on_demand=True)
            try:
                for sheet in book.sheets():
                    if sheet.nrows > 10000 or sheet.ncols > 100:
                        raise ValueError("workbook_too_large")
                    rows = []
                    for row in sheet.get_rows():
                        rows.append([xlrd.xldate_as_datetime(c.value, book.datemode) if c.ctype == 3
                                     else None if c.ctype in (4, 5) else c.value for c in row])
                    sheets.append((sheet.name, rows))
            finally:
                book.release_resources()
        elif filename.lower().endswith(".xlsx"):
            with ZipFile(BytesIO(content)) as zipped:
                if sum(f.file_size for f in zipped.infolist()) > 100 * 1024 * 1024:
                    raise ValueError("workbook_too_large")
            book = openpyxl.load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
            try:
                for sheet in book:
                    if (sheet.max_row or 0) > 10000 or (sheet.max_column or 0) > 100:
                        raise ValueError("workbook_too_large")
                    rows = [[None if c.data_type in ("f", "e") else c.value for c in row] for row in sheet]
                    sheets.append((sheet.title, rows))
            finally:
                book.close()
        else:
            raise ValueError("excel_required")
    except Exception as exc:
        if isinstance(exc, ValueError) and str(exc) in ("excel_required", "workbook_too_large"):
            raise
        raise ValueError("invalid_workbook") from exc
    if sum(len(rows) for _, rows in sheets) > 10000:
        raise ValueError("workbook_too_large")
    return sheets


def parse_report(content, filename, target_date=None):
    # Retain the optional argument for existing callers; the report's dates now
    # define the scope, without comparing them to the workstation's calendar.
    records, found_header = [], False
    for sheet, rows in workbook_rows(content, filename):
        mapping, doctor = {}, ""
        for row_number, values in enumerate(rows, 1):
            fields = [(header_field(v), i) for i, v in enumerate(values) if header_field(v)]
            detected = dict(fields)
            if {"patient_name", "date", "time", "status"} <= detected.keys():
                if len(fields) != len(detected):
                    raise ValueError("ambiguous_headers")
                mapping, found_header = detected, True
                continue
            if not mapping:
                continue
            if any(normalized(v) in (normalized("Doctor Name اسم الطبيب"), normalized("اسم الطبيب Doctor Name"))
                   or header_field(v) == "doctor" for v in values):
                # Section headings contain a label and one doctor name, never patient details.
                candidates = [text(v) for v in values if text(v) and header_field(v) != "doctor"
                              and "doctorname" not in normalized(v)]
                doctor = candidates[0] if len(candidates) == 1 else ""
                continue
            raw = {key: values[index] if index < len(values) else None for key, index in mapping.items()}
            if not any(raw.get(k) for k in ("patient_name", "appointment_id", "file_number", "time")):
                continue
            record = {key: text(raw.get(key))[:200] for key in ("appointment_id", "patient_name", "file_number", "status")}
            record.update(doctor=text(raw.get("doctor") or doctor)[:200], date=parse_date(raw.get("date")),
                          time=parse_time(raw.get("time")), end_time=parse_time(raw.get("end_time")),
                          sheet=sheet, row=row_number, language="ar")
            record["phone"], record["phone_source"], phone_error = find_phone(raw.get("phone"), raw.get("notes"))
            reasons = []
            if record["time"] == record["end_time"] == "00:00":
                reasons.append("waiting_list")
            if normalized(raw.get("type")) == "manualblocked" or normalized(raw.get("status")) == "manualblocked":
                reasons.append("blocked_slot")
            if not record["patient_name"]:
                reasons.append("missing_patient")
            if normalized(record["status"]) not in (normalized("غير مؤكد"), "unconfirmed"):
                reasons.append("not_unconfirmed")
            if not record["date"]:
                reasons.append("missing_date")
            for key in ("time", "doctor"):
                if not record[key]:
                    reasons.append("missing_" + key)
            if len(record["appointment_id"]) > 100:
                reasons.append("invalid_appointment_id")
            if phone_error:
                reasons.append(phone_error)
            # Date and time columns in this report both contain full datetimes.
            time_value = raw.get("time")
            if isinstance(time_value, datetime) and time_value.year > 1904 and parse_date(time_value) != record["date"]:
                reasons.append("conflicting_date")
            assign_reference(record)
            record["reasons"] = reasons
            records.append(record)
    if not found_header:
        raise ValueError("unknown_report")
    ids = Counter(r["appointment_id"] for r in records if r["appointment_id"])
    for record in records:
        if ids[record["appointment_id"]] > 1:
            record["reasons"].append("duplicate_appointment")
    dates = sorted({r["date"] for r in records if r["date"]})
    return {"target_date": dates[0] if dates else "", "report_dates": dates,
            "rows": records, "patient_count": sum(bool(r["patient_name"]) for r in records)}
