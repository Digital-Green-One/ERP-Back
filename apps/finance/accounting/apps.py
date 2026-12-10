from django.apps import AppConfig


class AccountingConfig(AppConfig):
    name = 'apps.finance.accounting'
    verbose_name = 'Accounting (general ledger)'

    def ready(self):
        # turn business events into journal entries (see services/posting.py); nothing else imports this app
        from common.events import subscribe
        from .services.posting import HANDLERS
        for event, handler in HANDLERS.items():
            subscribe(event, handler)
        # a new organization starts with this app's usual setup (see starter.py)
        from .starter import install
        subscribe('tenancy.organization_created', install)
