"""
Old log rows are removed after a while so the tables don't grow forever:
  AuditLog  (every API call, logins)        — kept AUDIT_LOG_KEEP_DAYS   (default 180 days)
  ChangeLog (old → new on major records)    — kept CHANGE_LOG_KEEP_DAYS  (default 730 days)
Run daily: `python manage.py prune_logs` (e.g. from cron at night).
"""
from datetime import timedelta

from django.conf import settings
from django.db.models import Min
from django.utils import timezone

from .models import AuditLog, ChangeLog

MIN_KEEP_DAYS = 30   # never delete anything newer than this, whatever the settings say
BATCH = 5000


def keep_days():
    return {
        'audit_log': max(int(getattr(settings, 'AUDIT_LOG_KEEP_DAYS', 180)), MIN_KEEP_DAYS),
        'change_log': max(int(getattr(settings, 'CHANGE_LOG_KEEP_DAYS', 730)), MIN_KEEP_DAYS),
    }


def _tables():
    days = keep_days()
    return {'audit_log': (AuditLog, days['audit_log']), 'change_log': (ChangeLog, days['change_log'])}


def status():
    """Per log: how many rows, the oldest one, how long rows are kept, how many are due for removal."""
    now = timezone.now()
    result = {}
    for name, (model, days) in _tables().items():
        cutoff = now - timedelta(days=days)
        result[name] = {
            'rows': model.objects.count(),
            'oldest': model.objects.aggregate(oldest=Min('created_at'))['oldest'],
            'keep_days': days,
            'due_for_removal': model.objects.filter(created_at__lt=cutoff).count(),
        }
    return result


def prune():
    """Delete rows older than their keep period, in batches. Returns how many were deleted per log."""
    now = timezone.now()
    deleted = {}
    for name, (model, days) in _tables().items():
        cutoff = now - timedelta(days=days)
        total = 0
        while True:
            ids = list(model.objects.filter(created_at__lt=cutoff).values_list('pk', flat=True)[:BATCH])
            if not ids:
                break
            total += model.objects.filter(pk__in=ids).delete()[0]
        deleted[name] = total
    return deleted
