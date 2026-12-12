from django.apps import AppConfig


class IdentityConfig(AppConfig):
    name = 'apps.core.identity'
    label = 'identity'

    def ready(self):
        # a new organization starts with this app's usual setup (see starter.py)
        from common.events import subscribe
        from .starter import install
        subscribe('tenancy.organization_created', install)
        # never migrate a database that is still on the old labels: it would create empty new tables beside the old
        from django.db.models.signals import pre_migrate
        pre_migrate.connect(refuse_legacy_database, dispatch_uid='identity.refuse_legacy_database')


def refuse_legacy_database(sender=None, using='default', **kwargs):
    from django.core.management.base import CommandError
    from django.db import connections
    from .relabeling import legacy_present
    if legacy_present(connections[using]):
        raise CommandError(
            "This database still uses the old app labels (accounts, tenancy). Run "
            "`python manage.py relabel_core_apps` once, then `migrate` again."
        )
