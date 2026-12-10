"""
Attendance: check-in / check-out, HR corrections, closing a day (absentees), monthly summary.
Also listens to events: an operator starting a production run
counts as checking in (feature hr.auto_attendance), so most staff never press a button.
"""
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.core.system.services import feature_enabled, module_enabled
from .calendar import day_kind
from ..models import Attendance, Employee, LeaveRequest, Shift


def employee_of(user):
    """The active employee record of a login, or None."""
    if not getattr(user, 'is_authenticated', False):
        return None
    return Employee.objects.filter(user=user, status='active').select_related('shift').first()


def _shift_for(employee):
    return employee.shift or Shift.objects.filter(is_default=True, is_active=True).first()


def _late_minutes(shift, at):
    if shift is None:
        return 0
    local = timezone.localtime(at)
    starts = timezone.make_aware(datetime.combine(local.date(), shift.start_time)) + timedelta(
        minutes=shift.grace_minutes)
    return max(int((local - starts).total_seconds() // 60), 0) if local > starts else 0


class AttendanceService:

    @staticmethod
    @transaction.atomic
    def check_in(employee, at=None, source='self', user=None, note=''):
        """First check-in of the day counts; later ones change nothing."""
        at = at or timezone.now()
        day = timezone.localtime(at).date()
        attendance, _ = Attendance.objects.select_for_update().get_or_create(
            employee=employee, date=day, defaults={'source': source})
        if attendance.check_in:
            return attendance
        shift = _shift_for(employee)
        late = _late_minutes(shift, at)
        attendance.check_in = at
        attendance.shift = shift
        attendance.late_minutes = late
        attendance.status = 'late' if late else 'present'
        attendance.source = source
        attendance.note = note or attendance.note
        attendance.updated_by = user if getattr(user, 'is_authenticated', False) else None
        attendance.save()
        return attendance

    @staticmethod
    @transaction.atomic
    def check_out(employee, at=None, user=None):
        at = at or timezone.now()
        attendance = Attendance.objects.select_for_update().filter(
            employee=employee, date=timezone.localtime(at).date(), check_in__isnull=False).first()
        if attendance is None:
            raise ValueError(f"{employee.full_name} has not checked in today.")
        attendance.check_out = at
        attendance.worked_minutes = max(int((at - attendance.check_in).total_seconds() // 60), 0)
        attendance.updated_by = user if getattr(user, 'is_authenticated', False) else None
        attendance.save()
        return attendance

    @staticmethod
    @transaction.atomic
    def mark(employee, date, status, user, note='', check_in=None, check_out=None):
        """HR sets or corrects a day."""
        if status not in dict(Attendance.STATUS_CHOICES):
            raise ValueError(f"Unknown attendance status '{status}'.")
        attendance, _ = Attendance.objects.select_for_update().get_or_create(employee=employee, date=date)
        attendance.status = status
        attendance.source = 'manual'
        attendance.note = note
        attendance.check_in = check_in or (attendance.check_in if status in Attendance.WORKED else None)
        attendance.check_out = check_out or (attendance.check_out if status in Attendance.WORKED else None)
        if attendance.check_in and attendance.check_out:
            attendance.worked_minutes = max(int((attendance.check_out - attendance.check_in).total_seconds() // 60), 0)
        attendance.updated_by = user if getattr(user, 'is_authenticated', False) else None
        attendance.save()
        return attendance

    @staticmethod
    @transaction.atomic
    def close_day(date, user=None):
        """Give every active employee without a record that day: leave, holiday, weekly off or absent."""
        kind = day_kind(date)
        employees = Employee.objects.filter(status='active', joining_date__lte=date).exclude(attendance__date=date)
        on_leave = set(LeaveRequest.objects.filter(status='approved', start_date__lte=date, end_date__gte=date)
                       .values_list('employee_id', flat=True))
        counts = {}
        for employee in employees:
            status = 'leave' if employee.id in on_leave and kind == 'working' else (
                'absent' if kind == 'working' else kind)
            Attendance.objects.create(employee=employee, date=date, status=status, source='system',
                                      updated_by=user if getattr(user, 'is_authenticated', False) else None)
            counts[status] = counts.get(status, 0) + 1
        return {'date': date, 'day': kind, 'marked': counts}

    @staticmethod
    def month_summary(year, month, department_id=None, warehouse_id=None):
        """Per employee: days present / late / half / absent / leave / off, late and worked minutes."""
        rows = Attendance.objects.filter(date__year=year, date__month=month)
        if department_id:
            rows = rows.filter(employee__department_id=department_id)
        if warehouse_id:
            rows = rows.filter(employee__warehouse_id=warehouse_id)
        counted = {s: Count('id', filter=Q(status=s)) for s, _ in Attendance.STATUS_CHOICES}
        data = (rows.values('employee_id', 'employee__employee_code', 'employee__first_name',
                            'employee__last_name', 'employee__department__name')
                .annotate(**counted, late_minutes_total=Sum('late_minutes'), worked_minutes_total=Sum('worked_minutes'))
                .order_by('employee__employee_code'))
        result = []
        for r in data:
            result.append({
                'employee_id': str(r['employee_id']), 'code': r['employee__employee_code'],
                'name': f"{r['employee__first_name']} {r['employee__last_name']}".strip(),
                'department': r['employee__department__name'],
                **{s: r[s] for s, _ in Attendance.STATUS_CHOICES},
                'days_worked': r['present'] + r['late'] + r['half_day'],
                'late_minutes': r['late_minutes_total'] or 0,
                'worked_hours': round((r['worked_minutes_total'] or 0) / 60, 1),
            })
        return {'year': year, 'month': month, 'rows': result}


# ───────────────────────── events ─────────────────────────

def _auto_check_in(user, at, source):
    if not (module_enabled('hr') and feature_enabled('hr.auto_attendance')):
        return
    employee = employee_of(user)
    if employee is not None:
        AttendanceService.check_in(employee, at=at, source=source, user=user)


HANDLERS = {
    'manufacturing.run_started': lambda run: _auto_check_in(run.operator, run.created_at, 'production'),
}
