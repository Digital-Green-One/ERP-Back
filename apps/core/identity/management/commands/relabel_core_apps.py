from django.core.management.base import BaseCommand
from django.db import DEFAULT_DB_ALIAS, connections

from apps.core.identity.relabeling import legacy_present, relabel


class Command(BaseCommand):
    help = (
        "Move an existing database from the old app labels (accounts, tenancy) to the new ones (identity, "
        "organizations). Run it once, before `migrate`, after upgrading. Safe to run again."
    )
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument('--database', default=DEFAULT_DB_ALIAS)

    def handle(self, *args, **options):
        connection = connections[options['database']]
        if not legacy_present(connection):
            self.stdout.write('Nothing to do: this database is already on the new labels.')
            return
        for line in relabel(connection):
            self.stdout.write(f'  {line}')
        self.stdout.write(self.style.SUCCESS('Done. Now run `manage.py migrate`.'))
