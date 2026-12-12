"""
One-time move of an existing database from the old app labels to the new ones.

The auth service's apps were `accounts` and `tenancy`; they are now `identity` and `organizations` (same names as
the Organization Management backend). A database created before that has the old tables, migration history,
content types and audit labels. `relabel(connection)` brings it over; it is safe to run twice, and
`manage.py relabel_core_apps` runs it. On a database that was never on the old labels it does nothing.
"""
from django.core.management.base import CommandError
from django.db import transaction

APP_LABELS = {'accounts': 'identity', 'tenancy': 'organizations'}

# every table of the two apps whose name came from the old label (audit and notification tables were pinned earlier)
TABLES = {
    'accounts_user': 'identity_user',
    'accounts_role': 'identity_role',
    'accounts_role_groups': 'identity_role_groups',
    'accounts_accessgroup': 'identity_accessgroup',
    'accounts_user_groups': 'identity_user_groups',
    'accounts_user_user_permissions': 'identity_user_user_permissions',
    'tenancy_organization': 'organizations_organization',
    'tenancy_membership': 'organizations_membership',
}

# audit rows name the record's model; keep the history readable under the new labels
ENTITY_TYPES = {
    'accounts.User': 'identity.User',
    'accounts.Role': 'identity.Role',
    'accounts.AccessGroup': 'identity.AccessGroup',
    'tenancy.Organization': 'organizations.Organization',
    'tenancy.Membership': 'organizations.Membership',
}
AUDIT_TABLES = ('accounts_auditlog', 'accounts_changelog')

OLD_CONTENT_TYPES = tuple(APP_LABELS)


def legacy_present(connection):
    """True if this database still carries the old labels (tables or migration history)."""
    tables = set(connection.introspection.table_names())
    if tables & set(TABLES):
        return True
    if 'django_migrations' in tables:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1 FROM django_migrations WHERE app IN (%s, %s) LIMIT 1', list(OLD_CONTENT_TYPES))
            return cursor.fetchone() is not None
    return False


def relabel(connection):
    """Rename the tables and rewrite the stored labels. Returns a list of what was done."""
    done = []
    tables = set(connection.introspection.table_names())
    both = [f'{old} and {new}' for old, new in TABLES.items() if old in tables and new in tables]
    if both:
        raise CommandError(
            'Both the old and the new tables exist (' + '; '.join(both) + '): migrate already ran on the new '
            'labels. Drop the empty new tables, or restore the database, then run this again.'
        )
    quote = connection.ops.quote_name
    with transaction.atomic(using=connection.alias):
        with connection.cursor() as cursor:
            for old, new in TABLES.items():
                if old in tables:
                    cursor.execute(f'ALTER TABLE {quote(old)} RENAME TO {quote(new)}')
                    done.append(f'table {old} -> {new}')
            if 'django_migrations' in tables:
                for old, new in APP_LABELS.items():
                    cursor.execute('UPDATE django_migrations SET app = %s WHERE app = %s', [new, old])
                    if cursor.rowcount:
                        done.append(f'{cursor.rowcount} migration rows {old} -> {new}')
            if 'django_content_type' in tables:
                for old, new in APP_LABELS.items():
                    # a content type of the new label may already exist (created by an earlier run): drop the stale one
                    cursor.execute(
                        'DELETE FROM django_content_type WHERE app_label = %s AND model IN '
                        '(SELECT model FROM (SELECT model FROM django_content_type WHERE app_label = %s) AS n)',
                        [old, new],
                    )
                    cursor.execute('UPDATE django_content_type SET app_label = %s WHERE app_label = %s', [new, old])
                    if cursor.rowcount:
                        done.append(f'{cursor.rowcount} content types {old} -> {new}')
            for table in AUDIT_TABLES:
                if table in tables:
                    for old, new in ENTITY_TYPES.items():
                        cursor.execute(
                            f'UPDATE {quote(table)} SET entity_type = %s WHERE entity_type = %s', [new, old])
                        if cursor.rowcount:
                            done.append(f'{cursor.rowcount} {table} rows {old} -> {new}')
    return done
