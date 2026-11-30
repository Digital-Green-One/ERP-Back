from django.apps import AppConfig


class PayrollConfig(AppConfig):
    name = 'apps.people.payroll'
    verbose_name = 'Payroll'

    def ready(self):
        # a new organization starts with this app's usual setup (see starter.py)
        from common.events import subscribe
        from .starter import install
        subscribe('tenancy.organization_created', install)
