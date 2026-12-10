from datetime import date
from decimal import Decimal as D

from apps.finance.accounting.selectors import statements
from apps.people.hr.models import Attendance
from .factories import NOVEMBER, PayrollTestCase


class MonthlyPayrollTests(PayrollTestCase):

    def test_monthly_salary_absence_approval_payment_and_ledger(self):
        rafi = self.employee('Rafi')
        structure = self.salary(rafi, pay_type='monthly', basic='10000')
        self.assertEqual(D(structure['gross']), D('15000'))                       # + house rent 50%
        for day in (3, 4):
            Attendance.objects.create(employee=rafi, date=date(2026, 11, day), status='absent')

        run = self.payroll()
        slip = self.slip(run, rafi)
        self.assertEqual((slip.gross, slip.deductions, slip.net), (D('15000'), D('1000'), D('14000')))

        self.assertEqual(self.hr.post(f"/api/v1/payroll/runs/{run['id']}/approve/").status_code, 403)  # money: accountant
        self.assertEqual(self.accountant.post(f"/api/v1/payroll/runs/{run['id']}/approve/").status_code, 200)
        self.assertEqual(self.balance('6100'), D('14000'))                        # cost of the month
        self.assertEqual(self.balance('2300'), D('-14000'))                       # owed to staff

        res = self.accountant.post(f"/api/v1/payroll/runs/{run['id']}/pay/", {}, format='json')
        self.assertEqual(res.data['status'], 'paid')
        self.assertEqual(self.balance('2300'), D('0'))
        self.assertTrue(statements.trial_balance()['balanced'])
        self.assertEqual(self.slip(run, rafi).payment.type, 'salary')

    def test_joining_mid_month_is_paid_for_the_days_employed(self):
        late_joiner = self.employee('New', joined=date(2026, 11, 16))             # 15 of 30 days
        self.salary(late_joiner, pay_type='monthly', basic='6000')
        self.assertEqual(self.slip(self.payroll(), late_joiner).gross, D('4500'))     # (6000 + 3000) / 2

    def test_manual_lines_survive_recalculation_and_lock_on_approval(self):
        rafi = self.employee('Rafi')
        self.salary(rafi, pay_type='monthly', basic='10000')
        run = self.payroll()
        slip = self.slip(run, rafi)
        res = self.hr.post(f'/api/v1/payroll/payslips/{slip.id}/lines/', {
            'kind': 'earning', 'name': 'Eid bonus', 'amount': '5000', 'code': 'BONUS'}, format='json')
        self.assertEqual(D(res.data['net']), D('20000'))
        self.hr.post(f"/api/v1/payroll/runs/{run['id']}/recalculate/")
        self.assertEqual(self.slip(run, rafi).net, D('20000'))                     # bonus kept

        fine = self.hr.post(f'/api/v1/payroll/payslips/{slip.id}/lines/', {
            'kind': 'deduction', 'name': 'Damage', 'amount': '30000'}, format='json')
        self.assertEqual(D(fine.data['net']), D('-10000'))
        self.assertEqual(self.accountant.post(f"/api/v1/payroll/runs/{run['id']}/approve/").status_code, 400)
        line_id = next(l['id'] for l in fine.data['lines'] if l['name'] == 'Damage')
        self.hr.delete(f'/api/v1/payroll/payslips/{slip.id}/lines/{line_id}/')
        self.accountant.post(f"/api/v1/payroll/runs/{run['id']}/approve/")
        self.assertEqual(self.hr.post(f'/api/v1/payroll/payslips/{slip.id}/lines/', {
            'kind': 'earning', 'name': 'Late bonus', 'amount': '1'}, format='json').status_code, 400)
        self.assertEqual(self.hr.post(f"/api/v1/payroll/runs/{run['id']}/recalculate/").status_code, 400)
        self.assertEqual(self.hr.post('/api/v1/payroll/runs/', {'month': NOVEMBER}, format='json').status_code, 400)
