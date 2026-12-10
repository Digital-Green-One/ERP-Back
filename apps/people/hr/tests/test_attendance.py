from datetime import date

from django.utils import timezone

from common.testing import api, make_user
from ..models import Attendance, Employee, Holiday
from ..services import AttendanceService
from .factories import THURSDAY, HRTestCase, local, start_run


class AttendanceTests(HRTestCase):

    def test_late_check_in_and_worked_hours(self):
        rafi = self.employee()
        AttendanceService.check_in(rafi, at=local(THURSDAY, 9, 25))
        AttendanceService.check_in(rafi, at=local(THURSDAY, 11))                 # second check-in changes nothing
        row = AttendanceService.check_out(rafi, at=local(THURSDAY, 18))
        self.assertEqual((row.status, row.late_minutes, row.worked_minutes), ('late', 15, 515))

    def test_starting_a_production_run_checks_the_operator_in(self):
        operator = make_user('operator@test.com', role='operator')
        rafi = self.employee(user=str(operator.id))
        start_run(operator)
        row = Attendance.objects.get(employee=rafi, date=timezone.localdate())
        self.assertEqual(row.source, 'production')

    def test_auto_check_in_can_be_switched_off(self):
        admin = api(make_user('admin@test.com', superuser=True))
        admin.patch('/api/v1/system/features/hr.auto_attendance/', {'enabled': False}, format='json')
        operator = make_user('operator@test.com', role='operator')
        self.employee(user=str(operator.id))
        start_run(operator)
        self.assertFalse(Attendance.objects.exists())

    def test_close_day_fills_absent_leave_and_holiday(self):
        rafi, babul, karim = self.employee(), self.employee('Babul'), self.employee('Karim')
        for e in (rafi, babul, karim):
            Employee.objects.filter(id=e.id).update(joining_date=date(2026, 1, 1))
        AttendanceService.check_in(rafi, at=local(THURSDAY, 9))
        leave = self.hr.post('/api/v1/hr/leave-requests/', {
            'employee': str(karim.id), 'leave_type': str(self.casual.id),
            'start_date': str(THURSDAY), 'end_date': str(THURSDAY)}, format='json').data
        self.hr.post(f"/api/v1/hr/leave-requests/{leave['id']}/approve/", {}, format='json')

        result = self.hr.post('/api/v1/hr/attendance/close-day/', {'date': str(THURSDAY)}, format='json').data
        self.assertEqual(result['marked'], {'absent': 1})
        statuses = dict(Attendance.objects.filter(date=THURSDAY).values_list('employee__first_name', 'status'))
        self.assertEqual(statuses, {'Rafi': 'present', 'Babul': 'absent', 'Karim': 'leave'})

        Holiday.objects.create(date=date(2026, 11, 7), name='Holiday')
        self.assertEqual(AttendanceService.close_day(date(2026, 11, 7))['marked'], {'holiday': 3})
        self.assertEqual(AttendanceService.close_day(date(2026, 11, 6))['marked'], {'weekly_off': 3})

        summary = self.hr.get('/api/v1/reports/attendance-summary/', {'month': '2026-11'}).data
        rafi_row = next(r for r in summary['rows'] if r['name'] == 'Rafi')
        self.assertEqual((rafi_row['days_worked'], rafi_row['holiday'], rafi_row['weekly_off']), (1, 1, 1))
