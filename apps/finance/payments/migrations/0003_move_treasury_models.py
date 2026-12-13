"""
The treasury app became part of payments (label `finance`): MoneyTransfer and BankStatementLine now belong to it.

Their tables keep the names they were created with (`treasury_moneytransfer`, `treasury_bankstatementline`), so on a
database that already has them nothing is copied or renamed. On a new database the tables are created here, and on one
that only ever had treasury 0001 the missing `treasury_bankstatementline` is created (each table is decided by itself).
Going back leaves the tables where they are. The stored labels follow in the next migration.
"""
import common.tenancy
import django.db.models.deletion
import django.utils.timezone
import uuid
from django.conf import settings
from django.db import migrations, models

MODELS = ('MoneyTransfer', 'BankStatementLine')
NEW_LABEL = 'finance'


def create_missing_tables(apps, schema_editor):
    existing = set(schema_editor.connection.introspection.table_names())
    for name in MODELS:
        model = apps.get_model(NEW_LABEL, name)
        if model._meta.db_table not in existing:
            schema_editor.create_model(model)


class Migration(migrations.Migration):

    dependencies = [
        ('accounting', '0002_initial'),
        ('finance', '0002_initial'),
        ('organizations', '0002_first_organization'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        # the models join this app's state; their tables are looked after by the next step
        migrations.SeparateDatabaseAndState(state_operations=[
            migrations.CreateModel(
                name='BankStatementLine',
                fields=[
                    ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                    ('created_at', models.DateTimeField(auto_now_add=True)),
                    ('updated_at', models.DateTimeField(auto_now=True)),
                    ('date', models.DateField()),
                    ('description', models.CharField(blank=True, default='', max_length=255)),
                    ('reference', models.CharField(blank=True, default='', max_length=100)),
                    ('amount', models.DecimalField(decimal_places=2, max_digits=15)),
                    ('journal_line', models.OneToOneField(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='statement_line', to='accounting.journalline')),
                    ('money_account', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='statement_lines', to='finance.moneyaccount')),
                    ('organization', models.ForeignKey(default=common.tenancy.current_organization_id, editable=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='organizations.organization')),
                ],
                options={
                    'db_table': 'treasury_bankstatementline',
                    'ordering': ['date', 'created_at'],
                    'indexes': [models.Index(fields=['money_account', 'date'], name='treasury_ba_money_a_0d1e9f_idx')],
                    'constraints': [models.CheckConstraint(condition=models.Q(('amount', 0), _negated=True), name='statementline_amount_not_zero')],
                },
            ),
            migrations.CreateModel(
                name='MoneyTransfer',
                fields=[
                    ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                    ('created_at', models.DateTimeField(auto_now_add=True)),
                    ('updated_at', models.DateTimeField(auto_now=True)),
                    ('transfer_number', models.CharField(max_length=50)),
                    ('date', models.DateField(default=django.utils.timezone.localdate)),
                    ('amount', models.DecimalField(decimal_places=2, max_digits=15)),
                    ('reference', models.CharField(blank=True, default='', max_length=200)),
                    ('notes', models.TextField(blank=True, default='')),
                    ('created_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
                    ('from_account', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='transfers_out', to='finance.moneyaccount')),
                    ('organization', models.ForeignKey(default=common.tenancy.current_organization_id, editable=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='organizations.organization')),
                    ('to_account', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='transfers_in', to='finance.moneyaccount')),
                ],
                options={
                    'db_table': 'treasury_moneytransfer',
                    'ordering': ['-date', '-created_at'],
                    'constraints': [models.UniqueConstraint(fields=('organization', 'transfer_number'), name='moneytransfer_transfer_number_per_org')],
                },
            ),
        ]),
        migrations.RunPython(create_missing_tables, migrations.RunPython.noop),
    ]
