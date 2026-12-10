"""Leave: request → approve / reject → (cancel). Approved days become 'leave' attendance."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.system.services import feature_enabled
from .calendar import working_days
from ..models import Attendance, LeaveRequest, LeaveType

ZERO = Decimal('0')


class LeaveService:

    @staticmethod
    def balance(employee, leave_type, year):
        """Days a year, taken (approved), waiting (pending) and left. Requests count in the year they start."""
        requests = LeaveRequest.objects.filter(employee=employee, leave_type=leave_type, start_date__year=year)
        taken = sum((r.days for r in requests.filter(status='approved')), ZERO)
        pending = sum((r.days for r in requests.filter(status='pending')), ZERO)
        entitled = leave_type.days_per_year
        return {
            'leave_type': str(leave_type.id), 'code': leave_type.code, 'name': leave_type.name,
            'entitled': entitled, 'taken': taken, 'pending': pending,
            'remaining': entitled - taken - pending if entitled else None,   # None = no yearly limit
        }

    @staticmethod
    def balances(employee, year):
        return [LeaveService.balance(employee, t, year) for t in LeaveType.objects.filter(is_active=True)]

    @staticmethod
    @transaction.atomic
    def request(employee, leave_type_id, start_date, end_date, reason='', user=None):
        if employee.status != 'active':
            raise ValueError(f"{employee.full_name} is no longer employed.")
        if start_date > end_date:
            raise ValueError('The leave must end on or after the day it starts.')
        leave_type = LeaveType.objects.get(id=leave_type_id)
        if not leave_type.is_active:
            raise ValueError(f"{leave_type.name} is no longer used.")
        days = Decimal(len(working_days(start_date, end_date)))
        if not days:
            raise ValueError('There are no working days in that period (holidays / weekly off).')
        overlap = LeaveRequest.objects.filter(
            employee=employee, status__in=['pending', 'approved'],
        ).filter(Q(start_date__lte=end_date) & Q(end_date__gte=start_date))
        if overlap.exists():
            raise ValueError('There is already a leave request for some of those days.')
        remaining = LeaveService.balance(employee, leave_type, start_date.year)['remaining']
        if remaining is not None and days > remaining and not feature_enabled('hr.leave_over_balance'):
            raise ValueError(f"Only {remaining} day(s) of {leave_type.name} left this year; {days} asked.")
        return LeaveRequest.objects.create(
            employee=employee, leave_type=leave_type, start_date=start_date, end_date=end_date, days=days,
            reason=reason, requested_by=user if getattr(user, 'is_authenticated', False) else None,
        )

    @staticmethod
    def _decide(request_id, user, status, note, allowed_from):
        leave = LeaveRequest.objects.select_for_update(of=('self',)).select_related('employee').get(id=request_id)
        if leave.status not in allowed_from:
            raise ValueError(f"This request is {leave.get_status_display().lower()}.")
        leave.status = status
        leave.decided_by = user if getattr(user, 'is_authenticated', False) else None
        leave.decided_at = timezone.now()
        leave.decision_note = note[:300]
        leave.save(update_fields=['status', 'decided_by', 'decided_at', 'decision_note', 'updated_at'])
        return leave

    @staticmethod
    @transaction.atomic
    def approve(request_id, user, note=''):
        leave = LeaveService._decide(request_id, user, 'approved', note, ('pending',))
        for day in working_days(leave.start_date, leave.end_date):
            attendance, created = Attendance.objects.get_or_create(
                employee=leave.employee, date=day, defaults={'status': 'leave', 'source': 'system'})
            if not created and attendance.status not in Attendance.WORKED:   # a day they actually worked stays
                attendance.status, attendance.source = 'leave', 'system'
                attendance.save(update_fields=['status', 'source', 'updated_at'])
        return leave

    @staticmethod
    @transaction.atomic
    def reject(request_id, user, note=''):
        return LeaveService._decide(request_id, user, 'rejected', note, ('pending',))

    @staticmethod
    @transaction.atomic
    def cancel(request_id, user, note=''):
        leave = LeaveService._decide(request_id, user, 'cancelled', note, ('pending', 'approved'))
        Attendance.objects.filter(employee=leave.employee, date__gte=leave.start_date, date__lte=leave.end_date,
                                  status='leave', source='system').delete()
        return leave
