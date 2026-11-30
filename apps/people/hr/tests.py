from datetime import date, datetime, time
from decimal import Decimal as D
from types import SimpleNamespace
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from common.events import publish
from common.testing import api, make_user, make_warehouse
from .attendance import AttendanceService
from .models import Attendance, Employee, Holiday, LeaveType, Shift

THURSDAY = date(2026, 11, 5)            # Friday the 6th is the weekly off day (feature default)


def local(day, hour, minute=0):
    return timezone.make_aware(datetime.combine(day, time(hour, minute)))


def start_run(operator):
    """An operator starts a machine run (the event the attendance module listens to)."""
    publish('manufacturing.run_started', run=SimpleNamespace(operator=operator, created_at=timezone.now()))


class HRTestCase(TestCase):

    def setUp(self):
        self.hr = api(make_user('hr@test.com', role='hr'))
        self.shop = make_warehouse('SHOP')
        self.shift = Shift.objects.create(name='Day', start_time=time(9), end_time=time(18), grace_minutes=10,
                                          is_default=True)
        self.casual = LeaveType.objects.create(name='Casual', code='CL', days_per_year=D('3'))

    def employee(self, first_name='Rafi', **extra):
        res = self.hr.post('/api/v1/hr/employees/', {'first_name': first_name, 'warehouse': str(self.shop.id),
                                                     **extra}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        return Employee.objects.get(id=res.data['id'])


class EmployeeTests(HRTestCase):

    def test_codes_logins_and_leaving(self):
        cashier = make_user('cashier@test.com', role='sales')
        first = self.employee(user=str(cashier.id))
        self.assertTrue(first.employee_code.startswith('EMP-'))
        self.assertEqual(self.employee('Babul').employee_code, 'EMP-0002')

        res = self.hr.post(f'/api/v1/hr/employees/{first.id}/leave-company/', {
            'status': 'resigned', 'exit_date': str(timezone.localdate()), 'reason': 'moved'}, format='json')
        self.assertEqual((res.status_code, res.data['status']), (200, 'resigned'))
        cashier.refresh_from_db()
        cashier.forget_memberships()
        self.assertIsNone(cashier.membership)                                   # login switched off here
        self.assertTrue(cashier.is_active)                                      # not for other companies
        self.assertEqual(self.hr.post(f'/api/v1/hr/employees/{first.id}/rejoin/').data['status'], 'active')

    def test_only_hr_manages_people(self):
        sales = api(make_user('s@test.com', role='sales'))
        self.assertEqual(sales.get('/api/v1/hr/employees/').status_code, 403)
        self.assertEqual(sales.get('/api/v1/hr/leave-types/').status_code, 200)  # lists anyone may pick from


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


class LeaveTests(HRTestCase):

    def ask(self, employee, start, end):
        return self.hr.post('/api/v1/hr/leave-requests/', {
            'employee': str(employee.id), 'leave_type': str(self.casual.id),
            'start_date': str(start), 'end_date': str(end)}, format='json')

    def test_days_skip_the_weekly_off_and_respect_the_balance(self):
        rafi = self.employee()
        res = self.ask(rafi, THURSDAY, date(2026, 11, 7))                       # Thu, (Fri off), Sat
        self.assertEqual((res.status_code, D(res.data['days'])), (201, D('2')))
        self.assertEqual(self.ask(rafi, date(2026, 11, 7), date(2026, 11, 8)).status_code, 400)  # overlaps
        self.assertEqual(self.ask(rafi, date(2026, 11, 9), date(2026, 11, 10)).status_code, 400)  # 2 > 1 left
        balance = self.hr.get(f'/api/v1/hr/employees/{rafi.id}/leave-balances/', {'year': 2026}).data[0]
        self.assertEqual((D(balance['pending']), D(balance['remaining'])), (D('2'), D('1')))

    def test_approve_marks_leave_and_cancel_removes_it(self):
        rafi = self.employee()
        leave = self.ask(rafi, THURSDAY, date(2026, 11, 7)).data
        self.hr.post(f"/api/v1/hr/leave-requests/{leave['id']}/approve/", {}, format='json')
        self.assertEqual(set(Attendance.objects.filter(employee=rafi).values_list('date', flat=True)),
                         {THURSDAY, date(2026, 11, 7)})
        self.assertEqual(self.hr.post(f"/api/v1/hr/leave-requests/{leave['id']}/approve/", {},
                                      format='json').status_code, 400)
        self.hr.post(f"/api/v1/hr/leave-requests/{leave['id']}/cancel/", {'note': 'plans changed'}, format='json')
        self.assertFalse(Attendance.objects.filter(employee=rafi).exists())


class SelfServiceTests(HRTestCase):

    def test_my_hr(self):
        user = make_user('me@test.com', role='operator')
        me = api(user)
        self.assertEqual(me.get('/api/v1/hr/me/').status_code, 400)               # not linked yet
        self.employee(user=str(user.id))
        with mock.patch('django.utils.timezone.now', return_value=local(THURSDAY, 8, 55)):
            self.assertEqual(me.post('/api/v1/hr/me/check-in/').data['status'], 'present')
        res = me.post('/api/v1/hr/me/leave-requests/', {
            'leave_type': str(self.casual.id), 'start_date': '2026-11-10', 'end_date': '2026-11-10'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        data = me.get('/api/v1/hr/me/').data
        self.assertEqual(len(data['leave_requests']), 1)
        self.assertEqual(me.post(f"/api/v1/hr/me/leave-requests/{res.data['id']}/cancel/").data['status'],
                         'cancelled')

    def test_module_off_hides_hr_but_production_still_runs(self):
        admin = api(make_user('admin@test.com', superuser=True))
        self.assertEqual(admin.patch('/api/v1/system/modules/hr/', {'enabled': False}, format='json').status_code,
                         400)                                                  # payroll still needs it
        admin.patch('/api/v1/system/modules/payroll/', {'enabled': False}, format='json')
        self.assertEqual(admin.patch('/api/v1/system/modules/hr/', {'enabled': False}, format='json').status_code, 200)
        self.assertEqual(self.hr.get('/api/v1/hr/employees/').status_code, 403)
        operator = make_user('operator@test.com', role='operator')
        Employee.objects.create(employee_code='E1', first_name='Rafi', user=operator)
        start_run(operator)
        self.assertFalse(Attendance.objects.exists())
