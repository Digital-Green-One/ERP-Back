from unittest import mock

from common.testing import api, make_user
from ..models import Attendance, Employee
from .factories import THURSDAY, HRTestCase, local, start_run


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
