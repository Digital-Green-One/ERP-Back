from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.core.system.services import feature_enabled
from apps.finance.payments.models import MoneyAccount, Payment
from apps.finance.payments.services import PaymentService
from common.events import publish
from common.sequences import next_number
from ..models import Expense, ExpenseCategory


ZERO = Decimal('0')


METHODS = [m for m, _ in Payment.METHOD_CHOICES]


class ExpenseService:

    @staticmethod
    @transaction.atomic
    def create(category_id, amount, method, user, date=None, warehouse_id=None, money_account_id=None,
               payee='', reference='', notes='', purchase_order_id=None):
        amount = Decimal(str(amount))
        if amount <= 0:
            raise ValueError('Expense amount must be greater than zero.')
        if method not in METHODS:
            raise ValueError(f"Unknown payment method '{method}'.")
        category = ExpenseCategory.objects.get(id=category_id)
        if not category.is_active:
            raise ValueError(f"Category '{category.name}' is no longer used.")
        account = None
        if money_account_id:
            account = MoneyAccount.objects.get(id=money_account_id)
            if not account.is_active:
                raise ValueError(f"{account.name} is not active.")

        if purchase_order_id:
            from apps.scm.purchases.models import PurchaseOrder
            po = PurchaseOrder.objects.filter(id=purchase_order_id).first()
            if po is None:
                raise ValueError('Purchase order not found.')
            if po.status in ('draft', 'cancelled'):
                raise ValueError(f"{po.po_number} is {po.status}: link costs to an order that has been placed.")

        expense = Expense.objects.create(
            expense_number=next_number('EXP', Expense, 'expense_number'),
            date=date or timezone.localdate(),
            category=category, amount=amount, method=method,
            warehouse_id=warehouse_id, purchase_order_id=purchase_order_id or None, payee=payee, reference=reference, notes=notes,
            created_by=user if getattr(user, 'is_authenticated', False) else None,
        )
        payment = PaymentService.create(
            'expense', amount, method, user, source='expense', reference=expense.expense_number,
            notes=' · '.join(filter(None, [category.name, payee])),
            money_account=account, warehouse_id=warehouse_id, date=expense.date,
        )
        expense.payment = payment
        expense.money_account = payment.money_account
        expense.save(update_fields=['payment', 'money_account', 'updated_at'])
        publish('expenses.expense_posted', expense=expense)
        return expense

    @staticmethod
    @transaction.atomic
    def void(expense_id, user, reason):
        """Cancel a wrong expense: its payment is removed, so the money is back in the account.
        The expense stays (status void) with who did it and why; the change log keeps the payment."""
        expense = Expense.objects.select_for_update().get(id=expense_id)
        if expense.status == 'void':
            raise ValueError(f"{expense.expense_number} is already void.")
        if not reason.strip():
            raise ValueError('Say why the expense is cancelled.')
        payment = expense.payment
        expense.status = 'void'
        expense.void_reason = reason[:300]
        expense.voided_at = timezone.now()
        expense.voided_by = user if getattr(user, 'is_authenticated', False) else None
        expense.payment = None
        expense.save(update_fields=['status', 'void_reason', 'voided_at', 'voided_by', 'payment', 'updated_at'])
        if payment is not None:
            payment.delete()
        publish('expenses.expense_voided', expense=expense)
        return expense

    @staticmethod
    def cash_expenses_for_closing(warehouse_id, date):
        """Cash expenses of a shop on a day, for its daily closing (0 when the feature is off)."""
        if not feature_enabled('expenses.in_daily_closing'):
            return ZERO
        return Expense.objects.filter(
            Q(warehouse_id=warehouse_id) | Q(money_account__warehouse_id=warehouse_id),
            status='posted', date=date, method='cash',
        ).aggregate(t=Sum('amount'))['t'] or ZERO

    @staticmethod
    def report(date_from, date_to, group_by='category', warehouse_id=None):
        fields = {
            'category': ['category__name'],
            'day': ['date'],
            'warehouse': ['warehouse__code', 'warehouse__name'],
            'payee': ['payee'],
            'method': ['method'],
        }
        if group_by not in fields:
            raise ValueError(f"group_by must be one of: {', '.join(fields)}.")
        qs = Expense.objects.filter(status='posted', date__gte=date_from, date__lte=date_to)
        if warehouse_id:
            qs = qs.filter(warehouse_id=warehouse_id)
        rows = list(qs.values(*fields[group_by]).annotate(count=Count('id'), amount=Sum('amount'))
                    .order_by('-amount' if group_by != 'day' else 'date'))
        totals = qs.aggregate(count=Count('id'), amount=Sum('amount'))
        return {
            'date_from': date_from, 'date_to': date_to, 'group_by': group_by,
            'totals': {'count': totals['count'], 'amount': totals['amount'] or ZERO},
            'rows': rows,
        }
