from common.commands import OrganizationCommand
from apps.finance.expenses.starter import install


class Command(OrganizationCommand):
    help = 'Create the usual expense categories (skips ones that exist).'

    def handle(self, *args, **options):
        created = install()
        self.stdout.write(self.style.SUCCESS(f"{created} expense categor{'y' if created == 1 else 'ies'} created."))
