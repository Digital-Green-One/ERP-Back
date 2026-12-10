from datetime import date
from decimal import Decimal as D

from ..models import Attendance
from .factories import THURSDAY, HRTestCase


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
