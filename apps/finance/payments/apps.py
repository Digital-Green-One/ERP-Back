from django.apps import AppConfig


class FinanceConfig(AppConfig):
    name = 'apps.finance.payments'
    # keeps the label it had before the domain folders, so tables, migrations,
    # content types and 'finance.Payment' references stay the same
    label = 'finance'
    verbose_name = 'Finance'

    def ready(self):
        # a new organization starts with this app's usual setup (see starter.py)
        from common.events import subscribe
        from .starter import install
        subscribe('tenancy.organization_created', install)
        subscribe('tenancy.setup_completed', install)     # cash drawers for the shops added during setup
