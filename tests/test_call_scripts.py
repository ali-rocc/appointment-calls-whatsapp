from datetime import date, datetime, timezone

import pytest

import call_scripts
from call_scripts import DEFAULT_PROFILE, script_for


@pytest.mark.parametrize("language,choices", [
    ("en", ("To confirm attendance, press one.", "To request rescheduling, press two.", "To decline the appointment, press three.")),
    ("ar", ("لتأكيد الحضور اضغط واحد.", "لطلب تغيير الموعد اضغط اثنين", "للاعتذار عن الحضور اضغط ثلاثة.")),
])
def test_main_menu_and_invalid_key_repeat_use_confirm_reschedule_decline(language, choices):
    row = {"language": language, "date": "2026-10-01", "time": "14:30",
           "patient_name": "Patient", "doctor": "Example"}
    profile = {**DEFAULT_PROFILE, "clinic_ar": "عيادة الاختبار", "clinic_en": "Test Clinic"}
    invalid = dict(zip(call_scripts.CLOSING_ROLES, call_scripts.CLOSINGS[language]))["invalid"]
    for script in (script_for(row, profile, date(2026, 9, 30)), invalid):
        assert script.index(choices[0]) < script.index(choices[1]) < script.index(choices[2])


@pytest.mark.parametrize("language,reference,expected", [
    ("en", "2026-10-01", "is today, Thursday, October 1, at 2:30 P M"),
    ("en", "2026-09-30", "is tomorrow, Thursday, October 1, at 2:30 P M"),
    ("en", "2026-09-29", "is the day after tomorrow, Thursday, October 1, at 2:30 P M"),
    ("en", "2026-09-28", "is on Thursday, October 1, at 2:30 P M"),
    ("en", "2026-10-02", "is on Thursday, October 1, at 2:30 P M"),
    ("ar", "2026-10-01", "اليوم، يوم الخميس الموافق 1 أكتوبر، الساعة 2:30 مساءً"),
    ("ar", "2026-09-30", "غداً، يوم الخميس الموافق 1 أكتوبر، الساعة 2:30 مساءً"),
    ("ar", "2026-09-29", "بعد غد، يوم الخميس الموافق 1 أكتوبر، الساعة 2:30 مساءً"),
    ("ar", "2026-09-28", "، يوم الخميس الموافق 1 أكتوبر، الساعة 2:30 مساءً"),
])
def test_relative_words_and_weekday(language, reference, expected):
    row = {"language": language, "date": "2026-10-01", "time": "14:30",
           "patient_name": "Patient Example", "doctor": "Example"}
    profile = {**DEFAULT_PROFILE, "clinic_ar": "عيادة الاختبار", "clinic_en": "Test Clinic"}
    assert expected in script_for(row, profile, date.fromisoformat(reference))


@pytest.mark.parametrize("appointment_date,reference,expected", [
    ("2027-01-01", "2026-12-31", "tomorrow, Friday, January 1, at 9:00 A M"),
    ("2028-03-01", "2028-02-28", "the day after tomorrow, Wednesday, March 1, at 9:00 A M"),
])
def test_calendar_boundaries(appointment_date, reference, expected):
    row = {"language": "en", "date": appointment_date, "time": "09:00",
           "patient_name": "Patient", "doctor": "Example"}
    assert expected in script_for(row, {**DEFAULT_PROFILE, "clinic_en": "Clinic"}, date.fromisoformat(reference))


def test_default_reference_uses_riyadh_day(monkeypatch):
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 9, 30, 22, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(call_scripts, "datetime", FrozenDatetime)
    row = {"language": "en", "date": "2026-10-01", "time": "09:00",
           "patient_name": "Patient", "doctor": "Example"}
    assert "today, Thursday" in script_for(row, {**DEFAULT_PROFILE, "clinic_en": "Clinic"})
