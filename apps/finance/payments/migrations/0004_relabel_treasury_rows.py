"""
Rows that name the moved models follow them to the `finance` label: their content types, and the model names the
audit log and change log wrote down (so the history of a transfer still shows under one name).

A separate migration from 0003 so that this data change and that table change are not one transaction.
"""
from django.db import migrations

MODELS = ('MoneyTransfer', 'BankStatementLine')
OLD_LABEL, NEW_LABEL = 'treasury', 'finance'


def _relabel(apps, schema_editor, old, new):
    db = schema_editor.connection.alias
    ContentType = apps.get_model('contenttypes', 'ContentType')
    for name in MODELS:
        model = name.lower()
        if not ContentType.objects.using(db).filter(app_label=new, model=model).exists():
            ContentType.objects.using(db).filter(app_label=old, model=model).update(app_label=new)
        for log in ('AuditLog', 'ChangeLog'):
            apps.get_model('audit', log).objects.using(db).filter(entity_type=f'{old}.{name}').update(
                entity_type=f'{new}.{name}')


def to_finance(apps, schema_editor):
    _relabel(apps, schema_editor, OLD_LABEL, NEW_LABEL)


def to_treasury(apps, schema_editor):
    _relabel(apps, schema_editor, NEW_LABEL, OLD_LABEL)


class Migration(migrations.Migration):

    dependencies = [
        ('audit', '0001_initial'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('finance', '0003_move_treasury_models'),
    ]

    operations = [
        migrations.RunPython(to_finance, to_treasury),
    ]
