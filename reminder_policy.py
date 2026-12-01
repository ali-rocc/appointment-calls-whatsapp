"""Clinic dispatch windows, independent of the Windows timezone."""
from datetime import date, datetime, time, timedelta
from appointments import RIYADH

SEND_HOUR = 12
CUTOFF_HOUR = 17


def reminder_day(day):
    """Saturday appointments receive their initial reminder on Friday."""
    appointment_day = date.fromisoformat(day)
    return appointment_day - timedelta(days=1) if appointment_day.weekday() == 5 else appointment_day


def due_at(day):
    return datetime.combine(reminder_day(day), time(SEND_HOUR), RIYADH).timestamp()


def saturday_call_due(day):
    """Friday 2 PM follow-up window for an unanswered Saturday appointment."""
    if date.fromisoformat(day).weekday() != 5:
        return None
    return datetime.combine(reminder_day(day), time(14), RIYADH).timestamp()


def expired(day, now):
    return now >= datetime.combine(reminder_day(day), time(CUTOFF_HOUR), RIYADH).timestamp()


def prior_day_confirmation(call, day):
    return datetime.fromtimestamp(call['decision_at'] or call['created'], RIYADH).date() < date.fromisoformat(day)
