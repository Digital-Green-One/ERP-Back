from common.commands import OrganizationCommand
from apps.people.payroll.starter import install


class Command(OrganizationCommand):
    help = 'Create the usual salary components (skips ones that exist).'

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS(f"{install()} salary component(s) created."))
