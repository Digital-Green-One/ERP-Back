from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = 'apps.core.identity'
    label = 'accounts'   # the label (tables, migrations, AUTH_USER_MODEL) predates the folder name and does not change

    def ready(self):
        # a new organization starts with this app's usual setup (see starter.py)
        from common.events import subscribe
        from .starter import install
        subscribe('tenancy.organization_created', install)
