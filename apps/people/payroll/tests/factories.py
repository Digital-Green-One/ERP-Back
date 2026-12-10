from datetime import date
from decimal import Decimal as D
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.finance.accounting.selectors import statements
from apps.people.hr.models import Employee
from common.testing import api, make_user, make_warehouse
from ..models import Payslip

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
        row = next((r for r in statements.trial_balance()['rows'] if r['code'] == code), None)
        return (row['debit'] - row['credit']) if row else D('0')
