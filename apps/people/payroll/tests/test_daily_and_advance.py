from datetime import date
from decimal import Decimal as D

from apps.finance.accounting.selectors import statements
from apps.people.hr.models import Attendance, LeaveRequest, LeaveType
from ..models import SalaryAdvance
from .factories import PayrollTestCase


class DailyAndAdvanceTests(PayrollTestCase):

    def test_daily_wage_counts_worked_and_paid_leave_days(self):
        babul = self.employee('Babul')
        self.salary(babul, pay_type='daily', daily_rate='500')
        for day in range(2, 22):                                                   # 20 days worked
            Attendance.objects.create(employee=babul, date=date(2026, 11, day), status='present')
        casual = LeaveType.objects.create(name='Casual', code='CL', days_per_year=10)
        LeaveRequest.objects.create(employee=babul, leave_type=casual, start_date=date(2026, 11, 23),
                                    end_date=date(2026, 11, 23), days=1, status='approved')
        Attendance.objects.create(employee=babul, date=date(2026, 11, 23), status='leave')
        slip = self.slip(self.payroll(), babul)
        self.assertEqual((slip.days_worked, slip.paid_leave_days, slip.gross), (20, 1, D('10500')))

    def test_advance_is_paid_then_recovered_from_payslips(self):
        rafi = self.employee('Rafi')
        self.salary(rafi, pay_type='monthly', basic='10000')
        res = self.accountant.post('/api/v1/payroll/advances/', {
            'employee': str(rafi.id), 'amount': '3000', 'monthly_deduction': '1000', 'date': '2026-10-20'},
            format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.balance('1250'), D('3000'))                         # money out as an advance

        run = self.payroll()
        self.assertEqual(self.slip(run, rafi).advance_recovery, D('1000'))
        self.assertEqual(SalaryAdvance.objects.get().recovered, D('0'))            # not until approved
        self.accountant.post(f"/api/v1/payroll/runs/{run['id']}/approve/")
        self.assertEqual(SalaryAdvance.objects.get().recovered, D('1000'))
        self.assertEqual(self.balance('1250'), D('2000'))
        self.assertTrue(statements.trial_balance()['balanced'])
