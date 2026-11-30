from datetime import timedelta

from django.utils import timezone

from common.commands import OrganizationCommand
from apps.scm.products.stock_ledger import close_stock_month


class Command(OrganizationCommand):
    help = 'Save the monthly stock reconciliation (default: last month). Run from cron on the 1st.'
    every_organization = True   # runs for each organization

    def add_arguments(self, parser):
        parser.add_argument('--month', help='YYYY-MM (default: previous month)')

    def handle(self, *args, **options):
        month = options.get('month')
        if not month:
            month = (timezone.localdate().replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
        data = close_stock_month(month)
        self.stdout.write(self.style.SUCCESS(f"Closed stock for {data['month']}: {len(data['rows'])} rows"))
