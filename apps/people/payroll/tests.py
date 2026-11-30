from datetime import date
from decimal import Decimal as D
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from apps.finance.accounting import reports
from apps.people.hr.models import Attendance, Employee, LeaveRequest, LeaveType
from apps.scm.manufacturing.models import BillOfMaterials, Machine
from apps.scm.manufacturing.services import ProductionService
from common.testing import add_stock, api, make_product, make_user, make_warehouse
from .models import PayrollRun, Payslip, PieceRate, SalaryAdvance

NOVEMBER = '2026-11'          # 30 days


class PayrollTestCase(TestCase):

    def setUp(self):
        call_command('seed_payroll', stdout=StringIO())           # HOUSE = 50% of basic
        self.hr = api(make_user('hr@test.com', role='hr'))
        self.accountant = api(make_user('acc@test.com', role='accountant'))
        self.shop = make_warehouse('SHOP')

    def employee(self, name, joined=date(2026, 1, 1), user=None):
        return Employee.objects.create(employee_code=f"E-{name}", first_name=name, joining_date=joined,
                                       warehouse=self.shop, user=user)

    def salary(self, employee, **fields):
        res = self.hr.post('/api/v1/payroll/salaries/', {'employee': str(employee.id),
                                                         'effective_from': '2026-01-01', **fields}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        return res.data

    def payroll(self, month=NOVEMBER):
        res = self.hr.post('/api/v1/payroll/runs/', {'month': month}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        return res.data

    def slip(self, run, employee):
        return Payslip.objects.get(run_id=run['id'], employee=employee)

    def balance(self, code):
        row = next((r for r in reports.trial_balance()['rows'] if r['code'] == code), None)
        return (row['debit'] - row['credit']) if row else D('0')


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
        self.assertTrue(reports.trial_balance()['balanced'])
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
        self.assertTrue(reports.trial_balance()['balanced'])


class PieceRateTests(PayrollTestCase):

    def setUp(self):
        super().setUp()
        self.operator_login = make_user('op@test.com', role='operator')
        self.operator = self.employee('Majed', user=self.operator_login)
        raw, self.bottle = make_product('RAW', type='raw', barcode='RAW-BC'), make_product('BTL', barcode='BTL-BC')
        add_stock(raw, self.shop, 100, D('1'))
        bom = BillOfMaterials.objects.create(finished_product=self.bottle)
        bom.items.create(raw_material=raw, quantity_needed=D('1'))
        machine = Machine.objects.create(code='M1', name='Press', warehouse=self.shop, default_bom=bom)
        run = ProductionService.start_run(machine.id, self.operator_login)
        for _ in range(7):
            ProductionService.record_scan(code='BTL-BC', run_id=run.id, user=self.operator_login)
        PieceRate.objects.create(product=self.bottle, rate=D('2.5'))
        self.salary(self.operator, pay_type='piece_rate')
        self.this_month = timezone.localdate().strftime('%Y-%m')

    def test_operator_is_paid_for_scanned_pieces(self):
        slip = self.slip(self.payroll(self.this_month), self.operator)
        self.assertEqual((slip.pieces, slip.gross), (D('7'), D('17.50')))

    def test_piece_pay_needs_manufacturing(self):
        admin = api(make_user('admin@test.com', superuser=True))
        admin.patch('/api/v1/system/modules/manufacturing/', {'enabled': False}, format='json')
        self.assertEqual(self.slip(self.payroll(self.this_month), self.operator).gross, D('0'))


class SelfServiceAndModuleTests(PayrollTestCase):

    def test_employees_see_only_their_approved_payslips(self):
        login = make_user('me@test.com', role='sales')
        me = self.employee('Me', user=login)
        self.salary(me, pay_type='monthly', basic='8000')
        run = self.payroll()
        self.assertEqual(api(login).get('/api/v1/payroll/me/payslips/').data, [])  # draft: not yet
        self.accountant.post(f"/api/v1/payroll/runs/{run['id']}/approve/")
        mine = api(login).get('/api/v1/payroll/me/payslips/').data
        self.assertEqual((len(mine), D(mine[0]['net'])), (1, D('12000')))
        self.assertEqual(api(login).get('/api/v1/payroll/runs/').status_code, 403)

    def test_module_off(self):
        admin = api(make_user('admin@test.com', superuser=True))
        self.assertEqual(admin.patch('/api/v1/system/modules/payroll/', {'enabled': False},
                                     format='json').status_code, 200)
        self.assertEqual(self.hr.get('/api/v1/payroll/runs/').status_code, 403)
        self.assertEqual(admin.patch('/api/v1/system/modules/hr/', {'enabled': False},
                                     format='json').status_code, 200)              # nothing needs HR now
        self.assertFalse(PayrollRun.objects.exists())
