from django.db import transaction
from django.utils import timezone

from apps.core.system.services import feature_enabled
from apps.core.organizations.models import Membership
from common.sequences import next_number
from ..models import Employee


class EmployeeService:

    @staticmethod
    @transaction.atomic
    def create(**fields):
        """New employee with the next EMP-#### code (unless one is given)."""
        code = fields.pop('employee_code', '') or next_number('EMP', Employee, 'employee_code')
        return Employee.objects.create(employee_code=code, **fields)

    @staticmethod
    @transaction.atomic
    def leave_company(employee_id, status, exit_date, reason, user=None):
        """Resigned / terminated. Their login is switched off too (feature hr.disable_login_on_exit)."""
        if status not in ('resigned', 'terminated'):
            raise ValueError("Status must be 'resigned' or 'terminated'.")
        employee = Employee.objects.select_for_update(of=('self',)).select_related('user').get(id=employee_id)
        if employee.status != 'active':
            raise ValueError(f"{employee.full_name} has already left.")
        if exit_date < employee.joining_date:
            raise ValueError('The exit date is before the joining date.')
        employee.status, employee.exit_date, employee.exit_reason = status, exit_date, reason[:300]
        employee.save(update_fields=['status', 'exit_date', 'exit_reason', 'updated_at'])
        if employee.user_id and feature_enabled('hr.disable_login_on_exit'):
            # their login here only: the same person may still work for another company of the group
            Membership.objects.filter(user_id=employee.user_id, organization_id=employee.organization_id).update(
                is_active=False, updated_at=timezone.now())
        return employee

    @staticmethod
    @transaction.atomic
    def rejoin(employee_id, user=None):
        employee = Employee.objects.select_for_update().get(id=employee_id)
        if employee.status == 'active':
            raise ValueError(f"{employee.full_name} is already active.")
        employee.status, employee.exit_date, employee.exit_reason = 'active', None, ''
        employee.save(update_fields=['status', 'exit_date', 'exit_reason', 'updated_at'])
        return employee
