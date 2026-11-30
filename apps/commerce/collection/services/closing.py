from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from apps.finance.payments.models import Payment
from apps.commerce.sales.models import SalesOrder
from ..models import DailyClosing
from .base import OPEN_ORDER, ZERO


CASH_METHODS = ['cash', 'mobile_banking']


class DailyClosingService:

    @staticmethod
    @transaction.atomic
    def close_day(date, warehouse_id, cash_in_drawer, bank_deposits, total_expenses, notes, user):
        """
        Daily closing report for one warehouse/shop:
        - sales today, cash sales (cash + mobile), card/bank sales, due (credit) sales
        - collections today from old dues
        - refunds, expected cash vs cash in drawer
        total_expenses None = the shop's cash expenses recorded for the day (Expenses module), else 0.
        """
        if total_expenses is None:
            from apps.finance.expenses.services import ExpenseService
            total_expenses = ExpenseService.cash_expenses_for_closing(warehouse_id, date)
        payments_today = Payment.objects.filter(date=date, sales_order__warehouse_id=warehouse_id)
        received = payments_today.filter(type='receive_from_customer')
        sale_receipts = received.exclude(source='collection')

        cash_sales = sale_receipts.filter(method__in=CASH_METHODS).aggregate(t=Sum('amount'))['t'] or ZERO
        card_sales = sale_receipts.exclude(method__in=CASH_METHODS).aggregate(t=Sum('amount'))['t'] or ZERO
        collections = received.filter(source='collection').aggregate(t=Sum('amount'))['t'] or ZERO
        refunds = payments_today.filter(type='refund_to_customer').aggregate(t=Sum('amount'))['t'] or ZERO

        cash_only = lambda qs: qs.filter(method='cash').aggregate(t=Sum('amount'))['t'] or ZERO
        cash_received = cash_only(received)
        cash_refunds = cash_only(payments_today.filter(type='refund_to_customer'))

        today_orders = SalesOrder.objects.filter(
            warehouse_id=warehouse_id, created_at__date=date,
        ).exclude(status__in=['draft', 'cancelled'])
        totals = today_orders.aggregate(sales=Sum('total_amount'), due=Sum('balance'))
        total_sales = totals['sales'] or ZERO
        due_sales = max(totals['due'] or ZERO, ZERO)
        total_orders = today_orders.count()

        total_outstanding = SalesOrder.objects.filter(
            OPEN_ORDER, warehouse_id=warehouse_id,
        ).aggregate(total=Sum('balance'))['total'] or ZERO

        net_cash = cash_sales + collections - refunds - total_expenses
        expected_cash = cash_received - cash_refunds - total_expenses - bank_deposits

        closing, _ = DailyClosing.objects.update_or_create(
            date=date,
            warehouse_id=warehouse_id,
            defaults={
                'total_sales': total_sales,
                'total_cash_sales': cash_sales,
                'total_card_sales': card_sales,
                'total_due_sales': due_sales,
                'total_collections': collections,
                'total_refunds': refunds,
                'total_expenses': total_expenses,
                'cash_in_drawer': cash_in_drawer,
                'bank_deposits': bank_deposits,
                'net_cash_position': net_cash,
                'expected_cash': expected_cash,
                'cash_difference': Decimal(str(cash_in_drawer)) - expected_cash,
                'total_orders': total_orders,
                'total_outstanding': total_outstanding,
                'notes': notes,
                'closed_by': user,
            }
        )
        return closing
