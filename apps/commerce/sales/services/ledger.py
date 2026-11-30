from django.db import transaction

from apps.scm.products.services import money
from apps.core.system.services import feature_enabled
from ..models import Customer, CustomerLedger
from .base import WALK_IN_CODE, ZERO


class LedgerService:
    """customer_ledgers: post every due and payment so each customer has a running balance."""

    @staticmethod
    @transaction.atomic
    def post(customer_id, entry_type, debit=ZERO, credit=ZERO, sales_order=None, payment=None,
             reference='', description='', user=None):
        debit, credit = money(debit), money(credit)
        if debit == 0 and credit == 0:
            return None
        if Customer.objects.filter(id=customer_id, customer_code=WALK_IN_CODE).exists():
            return None  # cash walk-in sales are not tracked per person (and the shared row is never locked)
        customer = Customer.objects.select_for_update().get(id=customer_id)
        customer.ledger_balance = customer.ledger_balance + debit - credit
        customer.save(update_fields=['ledger_balance', 'updated_at'])
        return CustomerLedger.objects.create(
            customer=customer,
            entry_type=entry_type,
            sales_order=sales_order,
            payment=payment,
            reference=reference[:100],
            description=description[:300],
            debit=debit,
            credit=credit,
            balance_after=customer.ledger_balance,
            created_by=user if getattr(user, 'is_authenticated', False) else None,
        )

    @staticmethod
    def lock(customer_id):
        """
        Lock the customer's balance now, before the operation takes any document number
        (see docs/ARCHITECTURE.md, "Lock order"). The shared walk-in customer is never locked.
        """
        Customer.objects.select_for_update().filter(id=customer_id).exclude(
            customer_code=WALK_IN_CODE).values_list('id', flat=True).first()

    @staticmethod
    def check_credit_limit(customer, new_due, ledger_debit=None):
        """
        Block the sale if it would push the customer's due over their credit limit (0 = no limit).
        new_due: what this sale leaves unpaid — fully paid sales never need credit.
        ledger_debit: what is about to be added to the customer's ledger, when payments for this sale
        are already on it (e.g. paid when the order was created); defaults to new_due.
        """
        if new_due <= 0:
            return
        if (customer.auto_created and customer.credit_limit <= 0
                and not feature_enabled('sales.auto_customer_due')):
            raise ValueError(
                f"{customer.name} was added automatically at checkout and must pay in full. "
                f"Set a credit limit for this customer to allow due (baki) sales."
            )
        if customer.credit_limit <= 0:
            return
        debit = new_due if ledger_debit is None else ledger_debit
        if customer.ledger_balance + debit > customer.credit_limit:
            raise ValueError(
                f"Credit limit exceeded for {customer.name}: current due {customer.ledger_balance}, "
                f"this sale leaves {new_due} unpaid, limit {customer.credit_limit}."
            )
