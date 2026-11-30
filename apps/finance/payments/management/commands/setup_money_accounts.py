from django.db import transaction

from common.commands import OrganizationCommand
from apps.finance.payments.models import Payment
from apps.finance.payments.services import MoneyAccountService
from apps.finance.payments.starter import install


class Command(OrganizationCommand):
    help = ('Create the usual money accounts (a cash drawer per warehouse, one bank, one mobile wallet) '
            'where none exist, then fill in the account on payments that have none. Safe to run again.')

    @transaction.atomic
    def handle(self, *args, **options):
        created = install()
        for account in created:
            self.stdout.write(f"  created {account}")

        filled = 0
        payments = Payment.objects.filter(money_account__isnull=True).select_related('sales_order', 'purchase_order')
        for payment in payments:
            order = payment.sales_order or payment.purchase_order
            account = MoneyAccountService.resolve(payment.method, getattr(order, 'warehouse_id', None))
            if account:
                Payment.objects.filter(id=payment.id).update(money_account=account)
                filled += 1
        self.stdout.write(self.style.SUCCESS(f"{len(created)} account(s) created, {filled} payment(s) given an account."))
