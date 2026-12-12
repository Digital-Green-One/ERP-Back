from io import StringIO

from django.apps import apps
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase

from apps.core.identity import relabeling


def tables_of(app_label):
    """Every table the app's models own, many-to-many tables included."""
    found = set()
    for model in apps.get_app_config(app_label).get_models(include_auto_created=True):
        found.add(model._meta.db_table)
    return found


class RelabelTests(TestCase):
    """The one-time move itself was run end to end on a copy of an old database; these guard its definition."""

    def test_the_rename_list_covers_every_table_of_the_two_apps(self):
        owned = tables_of('identity') | tables_of('organizations')
        self.assertEqual(owned, set(relabeling.TABLES.values()))

    def test_new_tables_follow_the_new_labels(self):
        for table in relabeling.TABLES.values():
            self.assertTrue(table.startswith(('identity_', 'organizations_')), table)

    def test_a_current_database_has_nothing_to_move(self):
        self.assertFalse(relabeling.legacy_present(connection))
        self.assertEqual(relabeling.relabel(connection), [])
        out = StringIO()
        call_command('relabel_core_apps', stdout=out)
        self.assertIn('Nothing to do', out.getvalue())

    def test_it_refuses_when_both_old_and_new_tables_exist(self):
        with connection.cursor() as cursor:
            cursor.execute('CREATE TABLE "accounts_user" (id integer)')
        with self.assertRaises(CommandError):
            relabeling.relabel(connection)

    def test_audit_labels_name_the_new_apps(self):
        self.assertEqual(set(relabeling.ENTITY_TYPES.values()), {
            'identity.User', 'identity.Role', 'identity.AccessGroup',
            'organizations.Organization', 'organizations.Membership'})
