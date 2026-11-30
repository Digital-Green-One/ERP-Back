from django.core.management import call_command

from common.commands import OrganizationCommand
from common.tenancy import current_organization_id
from apps.core.accounts.management.commands.seed_accounts import USERS


class Command(OrganizationCommand):
    help = 'Run all seed commands in order: a demo company with stock, sales, HR, payroll and accounting'

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS('=' * 50))
        self.stdout.write(self.style.SUCCESS('  ERP SYSTEM - FULL SEED'))
        self.stdout.write(self.style.SUCCESS('=' * 50))

        commands = [
            ('seed_company', 'Company details + cash memo'),
            ('seed_accounts', 'Accounts (Roles + Users)'),
            ('seed_warehouses', 'Warehouses'),
            ('setup_money_accounts', 'Money accounts (cash per warehouse, bank, wallet)'),
            ('seed_expense_categories', 'Expense categories'),
            ('seed_hr', 'HR: departments, job titles, shift, leave types'),
            ('seed_payroll', 'Payroll: salary components'),
            ('seed_products', 'Categories + Products'),
            ('generate_barcodes', 'Barcodes'),
            ('seed_suppliers', 'Suppliers'),
            ('seed_customers', 'Customers'),
            ('seed_demo_activity', 'Purchases, sales and a collection'),
            ('seed_demo_hr', 'Employees, attendance, leave, last month\'s payroll and a salary advance'),
        ]

        for cmd, label in commands:
            self.stdout.write('')
            self.stdout.write(self.style.WARNING(f'>>> {label}...'))
            try:
                call_command(cmd, org=str(current_organization_id()))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f'  ERROR: {e}'))

        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('=' * 50))
        self.stdout.write(self.style.SUCCESS('  ALL SEEDS COMPLETE'))
        self.stdout.write(self.style.SUCCESS('=' * 50))
        self.stdout.write('')
        self.stdout.write('Login credentials:')
        for email, *_, role, password, platform_admin in USERS:
            self.stdout.write(f"  {'platform admin' if platform_admin else role or 'company admin':15} "
                              f"{email} / {password}")
