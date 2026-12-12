from common.commands import OrganizationCommand
from common.events import publish
from common.tenancy import current_organization


class Command(OrganizationCommand):
    help = ("Install what a new company starts with: roles and access groups, chart of accounts, cash / bank / "
            "wallet accounts, expense categories, HR setup (departments, job titles, leave types, shift) and "
            "salary components. The first company of a fresh database needs this once; safe to run again.")
    every_organization = True   # runs for each organization

    def handle(self, *args, **options):
        org = current_organization()
        publish('tenancy.organization_created', organization=org)
        self.stdout.write(self.style.SUCCESS(f"Starter data installed in {org.name}."))
