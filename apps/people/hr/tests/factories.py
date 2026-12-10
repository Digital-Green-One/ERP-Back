from datetime import date, datetime, time
from decimal import Decimal as D
from types import SimpleNamespace

from django.test import TestCase
from django.utils import timezone

from common.events import publish
from common.testing import api, make_user, make_warehouse
from ..models import Employee, LeaveType, Shift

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
