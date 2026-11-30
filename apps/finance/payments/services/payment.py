from common.events import publish
from common.sequences import next_number
from ..models import Payment
from .money_account import MoneyAccountService


class PaymentService:
    """The single door for money: every payment in or out is created here."""

    @staticmethod
    def create(type, amount, method, user=None, purchase_order=None, sales_order=None,
               source='manual', reference='', notes='', money_account=None, warehouse_id=None, date=None):
        if money_account is None:
            if warehouse_id is None:
                order = sales_order or purchase_order
                warehouse_id = getattr(order, 'warehouse_id', None)
            money_account = MoneyAccountService.resolve(method, warehouse_id)
        extra = {'date': date} if date else {}
        payment = Payment.objects.create(
            payment_number=next_number('PAY', Payment, 'payment_number'),
            type=type,
            purchase_order=purchase_order,
            sales_order=sales_order,
            money_account=money_account,
            amount=amount,
            method=method,
            source=source,
            reference=reference,
            notes=notes,
            created_by=user if getattr(user, 'is_authenticated', False) else None,
            **extra,
        )
        publish('finance.payment_created', payment=payment)
        return payment
