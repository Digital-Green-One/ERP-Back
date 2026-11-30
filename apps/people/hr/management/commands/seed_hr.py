from common.commands import OrganizationCommand
from apps.people.hr.starter import install


class Command(OrganizationCommand):
    help = 'Create the usual departments, job titles, a day shift and leave types (skips ones that exist).'

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"{install()} HR setup record(s) created."))
