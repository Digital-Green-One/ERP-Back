from decimal import Decimal as D
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings

from apps.core.audit.models import ChangeLog
from apps.scm.purchases.models import Supplier
from common.tenancy import current_organization
from common.testing import api, make_user
from . import registry
from .registry import Module
from .services import ModuleService, feature_enabled, feature_config


class RegistryTests(TestCase):

    def test_every_app_is_a_module(self):
        self.assertTrue({'identity', 'products', 'sales', 'hr', 'payroll', 'accounting', 'manufacturing', 'reports', 'system'}
                        <= set(registry.modules()))

    def test_dependency_cycle_is_refused_at_start_up(self):
        cycle = {'a': Module('a', 'A', 'core', depends=('b',)), 'b': Module('b', 'B', 'core', depends=('a',))}
        with mock.patch.dict(registry._modules, cycle, clear=True):
            with self.assertRaisesMessage(ImproperlyConfigured, 'cycle'):
                registry._check_no_cycles()


class ModulePartTests(TestCase):
    """A module can be a part of another app (treasury lives in the payments app): it keeps its own switch."""

    def test_treasury_is_a_part_of_the_finance_app(self):
        treasury = registry.get_module('treasury')
        self.assertEqual((treasury.app, treasury.app_label, treasury.depends), ('finance', 'finance', ('finance',)))
        self.assertEqual(registry.get_module('finance').app_label, 'finance')

    def test_a_view_belongs_to_the_part_its_entity_names(self):
        from .middleware import modules_for_view
        base = 'apps.finance.payments.views'
        self.assertEqual(modules_for_view(f'{base}.balances.BalancesView', 'treasury.balances'), ('treasury',))
        self.assertEqual(modules_for_view(f'{base}.money_account.MoneyAccountViewSet', 'finance.money_accounts'),
                         ('finance',))
        # an entity of another app's module does not move a view out of its own app
        self.assertEqual(modules_for_view('apps.finance.accounting.views.fiscal_year.FiscalYearViewSet',
                                          'treasury.balances'), ('accounting',))

    def test_a_part_must_name_an_installed_app_and_depend_on_it(self):
        elsewhere = Module('extra', 'Extra', 'finance', app='nowhere', depends=('finance',))
        with mock.patch.dict(registry._modules, {'extra': elsewhere}):
            with self.assertRaisesMessage(ImproperlyConfigured, 'not an installed app'):
                registry.validate()
        independent = Module('extra', 'Extra', 'finance', app='finance')
        with mock.patch.dict(registry._modules, {'extra': independent}):
            with self.assertRaisesMessage(ImproperlyConfigured, 'must depend on it'):
                registry.validate()

    def test_cash_and_bank_can_be_switched_off_without_payments(self):
        admin = api(make_user('admin@test.com', superuser=True))
        self.assertEqual(admin.patch('/api/v1/system/modules/treasury/', {'enabled': False}, format='json').status_code, 200)
        self.assertEqual(admin.get('/api/v1/treasury/balances/').status_code, 403)
        self.assertEqual(admin.get('/api/v1/money-accounts/').status_code, 200)


class ModuleSwitchTests(TestCase):

    def setUp(self):
        self.admin_user = make_user('admin@test.com', superuser=True)
        self.admin = api(self.admin_user)

    def switch(self, key, enabled):
        return self.admin.patch(f'/api/v1/system/modules/{key}/', {'enabled': enabled}, format='json')

    def test_finance_can_be_turned_off_after_what_needs_it(self):
        from apps.finance.payments.models import MoneyAccount
        from apps.finance.payments.services import PaymentService
        self.assertFalse(registry.get_module('finance').required)
        self.assertEqual(self.admin.get('/api/v1/money-accounts/').status_code, 200)

        # cash & bank, expenses and accounting sit on top of payments: they go first
        res = self.switch('finance', False)
        self.assertEqual(res.status_code, 400)
        self.assertIn('Expenses', str(res.data))
        for key in ('payroll', 'accounting', 'expenses'):
            self.switch(key, False)
        self.assertEqual(self.switch('treasury', False).status_code, 200)
        self.assertEqual(self.switch('finance', False).status_code, 200)

        self.assertEqual(self.admin.get('/api/v1/money-accounts/').status_code, 403)
        self.assertFalse({m['key']: m['enabled'] for m in self.admin.get('/api/v1/system/modules/').data}['finance'])
        # the sales / purchase payments keep being recorded: only the screens go
        MoneyAccount.objects.create(code='CASH', name='Cash', type='cash', is_default=True)
        payment = PaymentService.create('receive_from_customer', 10, 'cash')
        self.assertEqual(payment.money_account.code, 'CASH')

        self.assertEqual(self.switch('finance', True).status_code, 200)
        self.assertEqual(self.admin.get('/api/v1/money-accounts/').status_code, 200)

    def test_audit_log_can_be_turned_off(self):
        self.assertFalse(registry.get_module('audit').required)
        self.assertEqual(self.admin.get('/api/v1/auth/audit-logs/').status_code, 200)
        self.assertEqual(self.switch('audit', False).status_code, 200)

        self.assertEqual(self.admin.get('/api/v1/auth/audit-logs/').status_code, 403)
        self.assertEqual(self.admin.get('/api/v1/auth/change-logs/').status_code, 403)
        # the per-user Activity tab lives on the accounts app, so it is checked on its own
        self.assertEqual(self.admin.get(f'/api/v1/auth/users/{self.admin_user.id}/activity/').status_code, 403)

        self.assertEqual(self.switch('audit', True).status_code, 200)
        self.assertEqual(self.admin.get('/api/v1/auth/audit-logs/').status_code, 200)
        self.assertEqual(self.admin.get(f'/api/v1/auth/users/{self.admin_user.id}/activity/').status_code, 200)

    def test_only_admin_changes_modules(self):
        manager = api(make_user('m@test.com', role='manager'))
        self.assertEqual(manager.patch('/api/v1/system/modules/manufacturing/', {'enabled': False},
                                       format='json').status_code, 403)
        modules = {m['key']: m for m in self.admin.get('/api/v1/system/modules/').data}
        self.assertTrue(modules['manufacturing']['enabled'])
        self.assertTrue(modules['products']['required'])

    def test_turned_off_module_is_hidden_then_back(self):
        self.assertEqual(self.admin.get('/api/v1/machines/').status_code, 200)
        self.assertEqual(self.switch('manufacturing', False).status_code, 200)

        res = self.admin.get('/api/v1/machines/')
        self.assertEqual(res.status_code, 403)
        self.assertTrue(res.json()['error']['module_disabled'])
        # its reports go too, even though their views live in the reports app
        self.assertEqual(self.admin.get('/api/v1/reports/production/').status_code, 403)
        slugs = {r['slug'] for r in self.admin.get('/api/v1/reports/catalog/').data}
        self.assertNotIn('production', slugs)
        self.assertIn('sales', slugs)
        manifest = {m['key']: m['enabled'] for m in self.admin.get('/api/v1/system/manifest/').data['modules']}
        self.assertFalse(manifest['manufacturing'])

        self.assertEqual(self.switch('manufacturing', True).status_code, 200)
        self.assertEqual(self.admin.get('/api/v1/machines/').status_code, 200)

    def test_required_and_dependencies_are_protected(self):
        self.assertEqual(self.switch('products', False).status_code, 400)          # core
        res = self.switch('sales', False)                                           # the portal needs it
        self.assertEqual(res.status_code, 400)
        self.assertIn('Customer & vendor portal', str(res.data))

        self.assertEqual(self.switch('portal', False).status_code, 200)
        self.assertEqual(self.switch('sales', False).status_code, 200)
        self.assertEqual(self.switch('portal', True).status_code, 400)             # needs sales first

    def test_module_changes_are_in_the_change_log(self):
        self.switch('manufacturing', False)
        entry = ChangeLog.objects.get(entity_type='system.ModuleState', entity_label='manufacturing')
        self.assertEqual(entry.changes['enabled'], [None, False])


class FeatureTests(TestCase):

    def setUp(self):
        self.admin = api(make_user('admin@test.com', superuser=True))

    def update(self, key, **body):
        return self.admin.patch(f'/api/v1/system/features/{key}/', body, format='json')

    def test_feature_settings_can_be_changed_and_reset(self):
        self.assertEqual(feature_config('hr.weekly_off'), {'days': ['friday']})            # default
        self.assertEqual(self.update('hr.weekly_off', config={'days': ['friday', 'saturday']}).status_code, 200)
        self.assertEqual(feature_config('hr.weekly_off'), {'days': ['friday', 'saturday']})
        self.update('hr.weekly_off', enabled=False)
        self.assertFalse(feature_enabled('hr.weekly_off'))
        res = self.update('hr.weekly_off', reset=True)
        self.assertEqual((res.data['enabled'], res.data['config']), (True, {'days': ['friday']}))

    def test_settings_are_checked(self):
        self.assertEqual(self.update('hr.weekly_off', config={'nope': 1}).status_code, 400)
        self.assertEqual(self.update('hr.weekly_off', config={'days': 'friday'}).status_code, 400)
        self.assertEqual(self.admin.patch('/api/v1/system/features/hr.nope/', {}, format='json').status_code, 404)

    @override_settings(AUTO_CUSTOMER_ALLOW_DUE=True)
    def test_default_can_follow_a_setting(self):
        self.assertTrue(feature_enabled('sales.auto_customer_due'))

    def test_feature_is_off_when_a_module_it_needs_is_off(self):
        vendor = make_user('v@test.com', user_type='vendor')
        Supplier.objects.create(supplier_code='S1', company_name='Supplier', phone='01700000000', user=vendor)
        client = api(vendor)
        self.assertEqual(client.get('/api/v1/portal/vendor/profile/').status_code, 200)

        self.admin.patch('/api/v1/system/modules/purchases/', {'enabled': False}, format='json')
        self.assertFalse(feature_enabled('portal.vendor_portal'))
        self.assertTrue(feature_enabled('portal.customer_portal'))
        self.assertEqual(client.get('/api/v1/portal/vendor/profile/').status_code, 403)

    def test_customer_signup_follows_the_customer_portal(self):
        self.update('portal.customer_portal', enabled=False)
        res = api().post('/api/v1/auth/register/', {
            'email': 'c@test.com', 'password': 'pass12345x', 'first_name': 'C', 'phone': '01711111111'},
            format='json')
        self.assertEqual(res.status_code, 403)

    def test_manifest_gives_staff_features_and_reports(self):
        accountant = api(make_user('acc@test.com', role='accountant'))
        data = accountant.get('/api/v1/system/manifest/').data
        self.assertEqual(data['features']['hr.weekly_off']['config'], feature_config('hr.weekly_off'))
        slugs = {r['slug'] for r in data['reports']}
        self.assertIn('profit-loss', slugs)
        # every report is in one of the Reports page's sections: where its data comes from
        self.assertEqual([s['key'] for s in data['report_sections']], ['scm', 'sales', 'accounting', 'hrm'])
        section = {r['slug']: r['section'] for r in data['reports']}
        self.assertEqual((section['sales'], section['purchases'], section['trial-balance']),
                         ('sales', 'scm', 'accounting'))

        warehouse = api(make_user('wh@test.com', role='warehouse'))
        slugs = {r['slug'] for r in warehouse.get('/api/v1/system/manifest/').data['reports']}
        self.assertIn('stock-valuation', slugs)
        self.assertNotIn('profit-loss', slugs)                       # the report's own role rules apply


class ManifestForPortalUsersTests(TestCase):

    def test_customers_only_see_modules(self):
        customer = make_user('cust@test.com', user_type='customer')
        data = api(customer).get('/api/v1/system/manifest/').data
        self.assertIn('modules', data)
        self.assertNotIn('features', data)
        self.assertNotIn('reports', data)

    def test_states_are_read_once(self):
        current_organization()          # a request has its organization already
        with self.assertNumQueries(1):
            ModuleService.enabled_map()


class ServiceMapTests(TestCase):

    def test_manifest_lists_services_with_their_modules_and_urls(self):
        admin = api(make_user('admin@test.com', superuser=True))
        with override_settings(SERVICE_URLS={'hrm': 'https://hrm.example.com', 'ai': 'https://ai.example.com'}):
            data = admin.get('/api/v1/system/manifest/').data
        services = {s['key']: s for s in data['services']}
        self.assertEqual(set(services), {'auth', 'finance', 'hrm', 'scm', 'reporting', 'ai'})
        self.assertEqual(services['hrm']['url'], 'https://hrm.example.com')
        self.assertEqual(services['scm']['url'], '')                       # same host
        self.assertEqual(services['ai']['url'], 'https://ai.example.com')
        self.assertEqual(services['ai']['modules'], ['assistant'])
        self.assertTrue({'hr', 'payroll'} <= set(services['hrm']['modules']))
        self.assertTrue({'payments', 'accounting'} <= set(services['finance']['modules'])
                        or {'finance', 'accounting'} <= set(services['finance']['modules']))
        self.assertTrue({'products', 'sales', 'purchases'} <= set(services['scm']['modules']))
        by_key = {m['key']: m['service'] for m in data['modules']}
        self.assertEqual((by_key['identity'], by_key['payroll'], by_key['reports']), ('auth', 'hrm', 'reporting'))
