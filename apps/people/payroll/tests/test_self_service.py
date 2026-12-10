from decimal import Decimal as D

from common.testing import api, make_user
from ..models import PayrollRun
from .factories import PayrollTestCase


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
