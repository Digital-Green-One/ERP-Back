from django.db import transaction
from django.utils import timezone

from apps.finance.payments.models import MoneyAccount
from apps.finance.payments.services import PaymentService
from apps.people.hr.models import Employee
from common.sequences import next_number
from ..models import SalaryAdvance
from .base import money


class AdvanceService:

    @staticmethod
    @transaction.atomic
    def give(employee_id, amount, monthly_deduction, method, user, reason='', money_account_id=None, on=None):
        employee = Employee.objects.get(id=employee_id)
        if employee.status != 'active':
            raise ValueError(f"{employee.full_name} is no longer employed.")
        amount, monthly = money(amount), money(monthly_deduction)
        if amount <= 0 or monthly <= 0:
            raise ValueError('Amount and monthly deduction must be greater than zero.')
        if monthly > amount:
            raise ValueError('The monthly deduction cannot be more than the advance.')
        advance = SalaryAdvance.objects.create(
            advance_number=next_number('ADV', SalaryAdvance, 'advance_number'), employee=employee,
            date=on or timezone.localdate(), amount=amount, monthly_deduction=monthly, reason=reason,
            created_by=user if getattr(user, 'is_authenticated', False) else None,
        )
        account = MoneyAccount.objects.get(id=money_account_id) if money_account_id else None
        advance.payment = PaymentService.create(
            'salary_advance', amount, method, user, source='payroll', reference=advance.advance_number,
            notes=f"Advance to {employee.full_name}", money_account=account,
            warehouse_id=employee.warehouse_id, date=advance.date,
        )
        advance.save(update_fields=['payment', 'updated_at'])
        return advance
