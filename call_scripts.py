"""Approved appointment wording. Free-text report notes never enter these scripts."""
from datetime import date, datetime
import re
from appointments import RIYADH
from speech import VOICES

DEFAULT_PROFILE={"clinic_ar":"","clinic_en":"","voice_ar":"ar-SA-ZariyahNeural","voice_en":"en-US-JennyNeural","rate":0,"doctor_english":{}}
TEMPLATE_VERSION="appointment-v7"
MENU_VERSION = 2
CHOICES = {"1": ("CONFIRMED", "Attendance confirmed"),
           "2": ("RESCHEDULE_REQUESTED", "Rescheduling requested"),
           "3": ("CANCELLATION_REQUESTED", "Appointment declined")}
LEGACY_CHOICES = {"1": CHOICES["1"],
                  "2": ("CANCELLATION_REQUESTED", "Cancellation requested"),
                  "3": CHOICES["2"]}
CLOSING_ROLES=("confirm","reschedule","cancel","invalid","timeout")
MONTHS_AR="يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر".split()
MONTHS_EN="January February March April May June July August September October November December".split()
WEEKDAYS_AR="الاثنين الثلاثاء الأربعاء الخميس الجمعة السبت الأحد".split()
WEEKDAYS_EN="Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
CLOSINGS={"ar":["تم تسجيل تأكيد حضوركم. شكراً لكم، مع السلامة.","تم استلام طلب تغيير موعدكم. سيتواصل معكم فريقنا لترتيب موعد جديد. شكراً لكم، مع السلامة.","تم تسجيل اعتذاركم عن الحضور، وسيتابع فريقنا الطلب. شكراً لكم، مع السلامة.","عذراً، هذا الاختيار غير صحيح. لتأكيد الحضور اضغط واحد. لطلب تغيير الموعد اضغط اثنين. للاعتذار عن الحضور اضغط ثلاثة.","لم نتلقَّ اختياراً صحيحاً منكم. لم يتم تغيير موعدكم. شكراً لكم، مع السلامة."],"en":["We have recorded your confirmation. Thank you. Goodbye.","We have received your rescheduling request. Our team will contact you to arrange a new date. Thank you. Goodbye.","We have recorded that you cannot attend. Our team will follow up. Thank you. Goodbye.","Sorry, that choice is not valid. To confirm attendance, press one. To request rescheduling, press two. To decline the appointment, press three.","We did not receive a valid selection. Your appointment has not been changed. Thank you. Goodbye."]}


def choice_for(result, menu_version=MENU_VERSION):
    return (LEGACY_CHOICES if menu_version == 1 else CHOICES).get(result)

def validate_profile(payload):
    result={**DEFAULT_PROFILE,**payload}
    for field in ("clinic_ar","clinic_en"):
        if not isinstance(result[field],str) or len(result[field])>120: raise ValueError("invalid_clinic")
        result[field]=result[field].strip()
    for lang in ("ar","en"):
        voice=result["voice_"+lang]
        if voice not in VOICES or VOICES[voice]["language"]!=lang: raise ValueError("invalid_voice")
    if type(result["rate"]) is not int or result["rate"] not in (-20,-10,0,10,20): raise ValueError("invalid_rate")
    aliases=result["doctor_english"]
    if not isinstance(aliases,dict) or len(aliases)>200 or any(not isinstance(k,str) or not isinstance(v,str) or not k.strip() or not v.strip() or len(k)>200 or len(v)>200 or re.search(r"[\u0600-\u06ff]",v) for k,v in aliases.items()): raise ValueError("invalid_doctor_names")
    return {k:result[k] for k in DEFAULT_PROFILE}

def script_for(row,profile,reference_date=None):
    lang=row["language"]; clinic=profile["clinic_"+lang]
    if not clinic: raise ValueError("missing_clinic_"+lang)
    doctor=row["doctor"]
    if lang=="en" and re.search(r"[\u0600-\u06ff]",doctor):
        doctor=profile["doctor_english"].get(doctor,"")
        if not doctor: raise ValueError("missing_doctor_english")
    doctor_parts = re.sub(r"^(?:د\.|Dr\.|Dr\b)\s*", "", doctor.strip(), flags=re.I).split()
    doctor = " ".join(doctor_parts if len(doctor_parts) <= 2 else (doctor_parts[0], doctor_parts[-1]))
    day=date.fromisoformat(row["date"]); reference_date=reference_date or datetime.now(RIYADH).date(); days_away=(day-reference_date).days
    hour,minute=map(int,row["time"].split(":")); clock=f"{hour%12 or 12}:{minute:02d}"; patient_name=row["patient_name"].strip()
    if lang=="ar":
        relative={0:"اليوم",1:"غداً",2:"بعد غد"}.get(days_away,""); when=f"يوم {WEEKDAYS_AR[day.weekday()]} الموافق {day.day} {MONTHS_AR[day.month-1]}"
        if relative: when=f"{relative}، {when}"
        period="صباحاً" if hour<12 else "مساءً"
        return (f"مرحباً، معكم {clinic}. هذا الاتصال بخصوص موعد المراجع {patient_name} مع الدكتور {doctor}، " f"{when}، الساعة {clock} {period}. لتأكيد الحضور اضغط واحد. " "لطلب تغيير الموعد اضغط اثنين، وسيتواصل معكم فريقنا لترتيب موعد جديد. للاعتذار عن الحضور اضغط ثلاثة.")
    relative={0:"today",1:"tomorrow",2:"the day after tomorrow"}.get(days_away,""); when=f"{WEEKDAYS_EN[day.weekday()]}, {MONTHS_EN[day.month-1]} {day.day}"; when=f"{relative}, {when}" if relative else f"on {when}"
    return f"Hello. This is {clinic}. This call is about patient {patient_name}. Their appointment with Doctor {doctor} is {when}, at {clock} {'A M' if hour<12 else 'P M'}. To confirm attendance, press one. To request rescheduling, press two. Our team will contact you to arrange a new date. To decline the appointment, press three."
