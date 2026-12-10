"""Which days are working days: not a holiday, not a weekly off day (feature hr.weekly_off)."""
from datetime import timedelta

from apps.core.system.services import feature_config, feature_enabled
from ..models import Holiday

WEEKDAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']


def weekly_off_days():
    """Weekday numbers (Monday = 0) that are off for everyone."""
    if not feature_enabled('hr.weekly_off'):
        return set()
    names = feature_config('hr.weekly_off').get('days') or []
    return {WEEKDAYS.index(str(n).lower()) for n in names if str(n).lower() in WEEKDAYS}


def day_kind(date, holidays=None, off_days=None):
    """'holiday', 'weekly_off' or 'working'."""
    holidays = holidays if holidays is not None else set(Holiday.objects.filter(date=date).values_list('date', flat=True))
    off_days = off_days if off_days is not None else weekly_off_days()
    if date in holidays:
        return 'holiday'
    if date.weekday() in off_days:
        return 'weekly_off'
    return 'working'


def working_days(start, end):
    holidays = set(Holiday.objects.filter(date__gte=start, date__lte=end).values_list('date', flat=True))
    off_days = weekly_off_days()
    days, day = [], start
    while day <= end:
        if day_kind(day, holidays, off_days) == 'working':
            days.append(day)
        day += timedelta(days=1)
    return days
