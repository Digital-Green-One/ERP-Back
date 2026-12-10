from django.utils import timezone

from common.testing import api, make_user
from .factories import HRTestCase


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
