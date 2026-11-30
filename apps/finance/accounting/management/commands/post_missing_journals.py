from django.db import transaction
from django.utils import timezone

from common.commands import OrganizationCommand
from apps.finance.accounting import posting
from apps.finance.accounting.services import ChartService, JournalService


class Command(OrganizationCommand):
    help = ('Post journal entries for everything that has none yet: money account openings, customer opening '
            'dues, stock movements, sales, cancellations, returns, payments, transfers and expenses — in date '
            'order. Safe to run again: nothing is posted twice.')
    every_organization = True   # runs for each organization

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Count what would be posted, change nothing.')

    def handle(self, *args, dry_run=False, **options):
        from apps.commerce.sales.models import CustomerLedger, SalesOrder, SalesReturn
        from apps.finance.expenses.models import Expense
        from apps.finance.payments.models import MoneyAccount, Payment
        from apps.finance.treasury.models import MoneyTransfer
        from apps.people.payroll.models import PayrollRun
        from apps.scm.products.models import InventoryLedger

        work = []   # (when, label, rule)
        for account in MoneyAccount.objects.all():
            work.append((account.created_at, 'money account opening',
                         lambda a=account: posting.sync_money_account_opening(a)))
        for row in CustomerLedger.objects.filter(entry_type='opening').select_related('customer'):
            work.append((row.created_at, 'customer opening due', lambda r=row: _customer_opening(r)))
        for entry in InventoryLedger.objects.select_related('product'):
            work.append((entry.created_at, 'stock movement', lambda e=entry: posting.post_stock_move(e)))
        for order in SalesOrder.objects.filter(confirmed_at__isnull=False).select_related('customer'):
            work.append((order.confirmed_at, 'sale', lambda o=order: posting.post_sale(o)))
            if order.status == 'cancelled' and order.cancelled_at:
                work.append((order.cancelled_at, 'cancellation',
                             lambda o=order: posting.post_cancel(o, o.total_amount - o.returned_amount)))
        for ret in SalesReturn.objects.select_related('sales_order__customer'):
            work.append((ret.created_at, 'return', lambda r=ret: posting.post_return(r)))
        for payment in Payment.objects.exclude(type='expense').select_related('money_account'):
            work.append((payment.created_at, 'payment', lambda p=payment: posting.post_payment(p)))
        for transfer in MoneyTransfer.objects.select_related('from_account', 'to_account'):
            work.append((transfer.created_at, 'transfer', lambda t=transfer: posting.post_transfer(t)))
        for expense in Expense.objects.select_related('category', 'money_account'):
            work.append((expense.created_at, 'expense', lambda x=expense: posting.post_expense(x)))
            if expense.status == 'void':
                work.append((expense.voided_at, 'expense void', lambda x=expense: posting.post_expense_void(x)))
        for run in PayrollRun.objects.exclude(status='draft').filter(approved_at__isnull=False):
            work.append((run.approved_at, 'payroll', lambda r=run: posting.post_payroll(r)))
        work.sort(key=lambda w: w[0])

        counts, skipped = {}, []
        with transaction.atomic():
            for when, label, rule in work:
                try:
                    with transaction.atomic():
                        entry = rule()
                except ValueError as exc:      # e.g. a date inside a closed period
                    skipped.append(f"{label} ({when:%Y-%m-%d}): {exc}")
                    continue
                if entry is not None and entry.created_at >= self.started:
                    counts[label] = counts.get(label, 0) + 1
            if dry_run:
                transaction.set_rollback(True)

        for label, n in sorted(counts.items()):
            self.stdout.write(f"  {label}: {n}")
        for line in skipped:
            self.stdout.write(self.style.WARNING(f"  skipped {line}"))
        verb = 'would be posted' if dry_run else 'posted'
        self.stdout.write(self.style.SUCCESS(f"{sum(counts.values())} journal entries {verb}."))

    def execute(self, *args, **options):
        self.started = timezone.now()
        return super().execute(*args, **options)


def _customer_opening(row):
    amount = row.debit - row.credit
    receivable, equity = ChartService.get('receivable'), ChartService.get('opening_equity')
    return JournalService.post(
        timezone.localtime(row.created_at).date(), f"Opening due {row.customer.name}", [
            (receivable, amount, 0, row.customer.name),
            (equity, 0, amount, ''),
        ], source_type='customer_opening', source_id=row.id, event='created', reference=row.reference)
