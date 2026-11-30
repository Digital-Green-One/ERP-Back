from django.test import TestCase

from apps.core.accounts.models import Role, User
from apps.scm.products.models import Product
from common.testing import api, default_organization, make_organization, make_product, make_user, make_warehouse
from common.tenancy import NoOrganization, activate, deactivate, use_organization
from .models import Membership, Organization


class IsolationTests(TestCase):
    """Each organization sees and changes only its own records."""

    def setUp(self):
        self.a = default_organization()
        self.admin_a = make_user('boss@a.test', user_type='admin')
        self.b = make_organization('Beta Traders', admin_email='boss@b.test')
        self.admin_b = User.objects.get(email='boss@b.test')
        self.product_a = make_product('SKU-1')
        with use_organization(self.b):
            self.product_b = make_product('SKU-1')      # same code: fine in another organization

    def test_lists_and_records_are_per_organization(self):
        a, b = api(self.admin_a, self.a), api(self.admin_b, self.b)
        self.assertEqual([p['id'] for p in a.get('/api/v1/products/').data['results']], [str(self.product_a.id)])
        self.assertEqual([p['id'] for p in b.get('/api/v1/products/').data['results']], [str(self.product_b.id)])
        self.assertEqual(b.get(f'/api/v1/products/{self.product_a.id}/').status_code, 404)
        self.assertEqual(b.patch(f'/api/v1/products/{self.product_a.id}/', {'name': 'x'}, format='json').status_code, 404)

    def test_new_records_belong_to_the_organization_of_the_request(self):
        res = api(self.admin_b, self.b).post('/api/v1/warehouses/', {'code': 'WH1', 'name': 'Beta shop'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        from apps.scm.warehouse.models import Warehouse
        self.assertEqual(Warehouse._base_manager.get(id=res.data['id']).organization_id, self.b.id)
        self.assertFalse(Warehouse.objects.filter(id=res.data['id']).exists())    # tests work in A

    def test_codes_are_unique_per_organization_with_a_clear_error(self):
        b = api(self.admin_b, self.b)
        make_warehouse('WH1')
        self.assertEqual(b.post('/api/v1/warehouses/', {'code': 'WH1', 'name': 'B'}, format='json').status_code, 201)
        res = b.post('/api/v1/warehouses/', {'code': 'WH1', 'name': 'again'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('code', str(res.data))

    def test_document_numbers_count_per_organization_and_prefix_is_theirs(self):
        from apps.commerce.sales.models import Customer
        from common.sequences import next_number
        self.assertEqual(next_number('CUS', Customer, 'customer_code'), 'CUS-0001')
        self.b.number_prefixes = {'CUS': 'BC'}
        self.b.save()
        with use_organization(Organization.objects.get(id=self.b.id)):
            self.assertEqual(next_number('CUS', Customer, 'customer_code'), 'BC-0001')
        self.assertEqual(next_number('CUS', Customer, 'customer_code'), 'CUS-0002')

    def test_module_switches_are_per_organization(self):
        res = api(self.admin_b, self.b).patch('/api/v1/system/modules/manufacturing/', {'enabled': False}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(api(self.admin_b, self.b).get('/api/v1/machines/').status_code, 403)
        self.assertEqual(api(self.admin_a, self.a).get('/api/v1/machines/').status_code, 200)

    def test_nothing_without_an_organization_in_a_request(self):
        token = activate(None, strict=True)
        try:
            self.assertEqual(Product.objects.count(), 0)
            with self.assertRaises(NoOrganization):
                Product(sku='X', name='X').save()
        finally:
            deactivate(token)

    def test_a_kept_queryset_follows_the_organization_it_is_used_in(self):
        with _unscoped():
            shared = Product.objects.all()          # like `queryset = …` on a view class, made at import
        with use_organization(self.a):
            kept_in_a = Product.objects.order_by('sku')     # made during A's request, kept
        self.assertEqual(list(shared.all()), [self.product_a])
        with use_organization(self.b):
            self.assertEqual(list(shared.all()), [self.product_b])
            self.assertEqual(list(kept_in_a.all()), [self.product_b])
            self.assertEqual(Product.objects.filter(id__in=Product.objects.values('id')).count(), 1)   # subquery too
            self.assertEqual(Product.objects.filter(id=self.product_a.id).update(name='x'), 0)
            self.assertEqual(Product.objects.filter(id=self.product_a.id).delete()[0], 0)

    def test_a_record_cannot_be_saved_into_another_organization(self):
        with use_organization(self.b):
            with self.assertRaises(NoOrganization):
                self.product_a.save()


class _unscoped:
    def __enter__(self):
        self.token = activate(None, strict=False)

    def __exit__(self, *exc):
        deactivate(self.token)


class MembershipTests(TestCase):
    """One login, several organizations: sign in, switch, and what they are in each."""

    def setUp(self):
        self.a = default_organization()
        self.b = make_organization('Beta Traders')
        self.user = make_user('both@test.com', role='sales')
        with use_organization(self.b):
            self.user.join(self.b, 'admin')

    def login(self, **extra):
        return api().post('/api/v1/auth/login/', {'email': 'both@test.com', 'password': 'pass12345', **extra},
                          format='json')

    def test_login_opens_the_last_organization_and_lists_the_others(self):
        res = self.login()
        self.assertEqual(res.status_code, 200, res.data)
        user = res.data['user']
        self.assertEqual(user['organization']['id'], str(self.a.id))
        self.assertEqual((user['user_type'], user['role']), ('general', 'sales'))
        self.assertEqual({o['name']: o['user_type'] for o in user['organizations']},
                         {self.a.name: 'general', 'Beta Traders': 'admin'})

    def test_switching_gives_tokens_for_the_other_organization(self):
        res = api(self.user, self.a).post('/api/v1/auth/switch-organization/', {'organization': self.b.slug},
                                          format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data['user']['organization']['id'], res.data['user']['is_admin']), (str(self.b.id), True))
        client = api()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        self.assertEqual(client.get('/api/v1/auth/profile/').data['organization']['slug'], self.b.slug)
        self.assertEqual(self.login().data['user']['organization']['id'], str(self.b.id))   # remembered

    def test_no_switching_into_an_organization_they_are_not_in(self):
        c = make_organization('Gamma')
        res = api(self.user, self.a).post('/api/v1/auth/switch-organization/', {'organization': c.slug}, format='json')
        self.assertEqual(res.status_code, 403)

    def test_a_switched_off_membership_ends_access_to_that_organization_only(self):
        client = api(self.user, self.b)
        Membership.objects.filter(user=self.user, organization=self.b).update(is_active=False)
        res = client.get('/api/v1/auth/profile/')
        self.assertEqual((res.status_code, res.json()['organization_access']), (403, False))
        self.assertEqual(api(self.user, self.a).get('/api/v1/auth/profile/').status_code, 200)

    def test_staff_login_page_skips_portal_memberships(self):
        customer = make_user('shopper@test.com', user_type='customer')
        res = api().post('/api/v1/auth/login/', {'email': 'shopper@test.com', 'password': 'pass12345',
                                                 'audience': 'staff'}, format='json')
        self.assertEqual(res.status_code, 401)
        self.assertIn('portal', str(res.data))
        self.assertIsNotNone(customer)

    def test_users_page_shows_this_organizations_members_and_adds_existing_logins(self):
        admin = api(make_user('boss@test.com', user_type='admin'), self.a)
        emails = {u['email'] for u in admin.get('/api/v1/auth/users/').data['results']}
        self.assertIn('both@test.com', emails)
        self.assertNotIn(User.objects.filter(memberships__organization=self.b, memberships__user_type='admin')
                         .exclude(email='both@test.com').first().email, emails)
        # the admin of B adds a login that already exists (from A): no password needed, it stays theirs
        with use_organization(self.b):
            sales = Role.objects.get(name='sales')
        new = make_user('only-a@test.com')
        res = api(self.user, self.b).post('/api/v1/auth/users/', {
            'email': 'only-a@test.com', 'first_name': 'x', 'user_type': 'general', 'role': sales.id}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertTrue(new.memberships.filter(organization=self.b, role=sales).exists())
        self.assertTrue(User.objects.get(id=new.id).check_password('pass12345'))

    def test_a_shared_login_keeps_its_details_unless_a_platform_admin_changes_them(self):
        res = api(self.user, self.b).patch(f'/api/v1/auth/users/{self.user.id}/', {'first_name': 'New'}, format='json')
        self.assertEqual(res.status_code, 400)
        res = api(self.user, self.b).patch(f'/api/v1/auth/users/{self.user.id}/', {'user_type': 'admin'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)      # what they are here: fine

    def test_every_organization_keeps_an_admin(self):
        with use_organization(self.b):
            admins = Membership.objects.filter(organization=self.b, user_type='admin')
            first_admin = admins.exclude(user=self.user).first().user
            admins.exclude(user=self.user).update(is_active=False)
        res = api(self.user, self.b).patch(f'/api/v1/auth/users/{self.user.id}/', {'user_type': 'general'},
                                           format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIsNotNone(first_admin)

    def test_customer_of_one_company_signs_up_at_another_with_the_same_login(self):
        api().post('/api/v1/auth/register/', {
            'first_name': 'C', 'email': 'cust@test.com', 'phone': '01711000001', 'password': 'Strong-pass-123'},
            format='json')
        res = api(organization=self.b).post('/api/v1/auth/register/', {
            'first_name': 'C', 'email': 'cust@test.com', 'phone': '01711000001', 'password': 'wrong-pass-123'},
            format='json')
        self.assertEqual(res.status_code, 400)
        res = api(organization=self.b).post('/api/v1/auth/register/', {
            'first_name': 'C', 'email': 'cust@test.com', 'phone': '01711000001', 'password': 'Strong-pass-123'},
            format='json')
        self.assertEqual(res.status_code, 201, res.data)
        user = User.objects.get(email='cust@test.com')
        self.assertEqual(set(user.memberships.values_list('user_type', flat=True)), {'customer'})
        self.assertEqual(user.memberships.count(), 2)


class PlatformTests(TestCase):
    """Platform admins create organizations (each with its admin) and can open every one."""

    def setUp(self):
        self.root = make_user('root@test.com', superuser=True)
        self.platform = api(self.root, default_organization())

    def test_creating_an_organization_needs_its_admin_and_installs_its_starter_data(self):
        self.assertEqual(self.platform.post('/api/v1/platform/organizations/', {'name': 'Delta'}, format='json')
                         .status_code, 400)
        res = self.platform.post('/api/v1/platform/organizations/', {
            'name': 'Delta Plastics', 'currency': 'BDT',
            'admin': {'email': 'admin@delta.test', 'first_name': 'Dee', 'last_name': '', 'phone': '',
                      'password': 'Strong-pass-123'}}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data['slug'], res.data['admins'][0]['email']), ('delta-plastics', 'admin@delta.test'))
        org = Organization.objects.get(id=res.data['id'])
        from apps.finance.accounting.models import Account
        from apps.finance.expenses.models import ExpenseCategory
        from apps.finance.payments.models import MoneyAccount
        from apps.core.accounts.models import AccessGroup
        with use_organization(org):
            self.assertTrue(Role.objects.filter(name='sales').exists())
            self.assertTrue(AccessGroup.objects.filter(name='Everyone').exists())
            self.assertTrue(Account.objects.filter(code='1100').exists())
            self.assertEqual(MoneyAccount.objects.filter(type='bank').count(), 1)
            self.assertTrue(ExpenseCategory.objects.exists())
        self.assertFalse(org.setup_completed)

        # its admin signs in to it, and sees the setup checklist
        login = api().post('/api/v1/auth/login/', {'email': 'admin@delta.test', 'password': 'Strong-pass-123'},
                           format='json')
        self.assertEqual(login.data['user']['organization']['setup_completed'], False)
        admin = User.objects.get(email='admin@delta.test')
        setup = api(admin, org).get('/api/v1/organization/setup/').data
        self.assertEqual({s['key']: s['done'] for s in setup['steps']}['money'], True)
        self.assertTrue(api(admin, org).post('/api/v1/organization/setup/').data['completed'])

    def test_platform_admin_opens_any_organization(self):
        org = make_organization('Epsilon')
        res = self.platform.post('/api/v1/auth/switch-organization/', {'organization': org.slug}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data['user']['is_admin'])
        self.assertTrue(any(o['platform_access'] for o in res.data['user']['organizations']))

    def test_switching_an_organization_off_closes_it_to_its_members(self):
        org = make_organization('Zeta', admin_email='z@test.com')
        member = api(User.objects.get(email='z@test.com'), org)
        self.assertEqual(self.platform.patch(f'/api/v1/platform/organizations/{org.id}/', {'is_active': False},
                                             format='json').status_code, 200)
        self.assertEqual(member.get('/api/v1/auth/profile/').status_code, 403)

    def test_only_platform_admins_see_the_platform(self):
        admin = api(make_user('boss@test.com', user_type='admin'))
        self.assertEqual(admin.get('/api/v1/platform/organizations/').status_code, 403)



class AvailabilityTests(TestCase):
    """Platform admins decide what each company may have; its own admins neither see nor turn on the rest."""

    def setUp(self):
        self.platform = api(make_user('root@test.com', superuser=True), default_organization())
        self.b = make_organization('Beta', admin_email='boss@b.test')
        self.admin_b = api(User.objects.get(email='boss@b.test'), self.b)
        self.admin_a = api(make_user('boss@a.test', user_type='admin'))

    def allow(self, modules=None, features=None, org=None):
        return self.platform.patch(f'/api/v1/platform/organizations/{(org or self.b).id}/modules/',
                                   {'modules': modules or {}, 'features': features or {}}, format='json')

    def test_a_taken_away_module_is_off_hidden_and_cannot_be_turned_on(self):
        res = self.allow(modules={'manufacturing': False})
        self.assertEqual(res.status_code, 200, res.data)
        row = {m['key']: m for m in res.data['modules']}['manufacturing']
        self.assertEqual((row['allowed'], row['available'], row['enabled']), (False, False, False))

        keys = {m['key'] for m in self.admin_b.get('/api/v1/system/modules/').data}
        self.assertNotIn('manufacturing', keys)
        self.assertIn('sales', keys)
        res = self.admin_b.patch('/api/v1/system/modules/manufacturing/', {'enabled': True}, format='json')
        self.assertEqual(res.status_code, 404)
        res = self.admin_b.get('/api/v1/machines/')
        self.assertEqual(res.status_code, 403)
        self.assertTrue(res.json()['error']['module_unavailable'])
        self.assertEqual(self.admin_b.get('/api/v1/reports/production/').status_code, 403)
        manifest = {m['key']: m for m in self.admin_b.get('/api/v1/system/manifest/').data['modules']}
        self.assertEqual((manifest['manufacturing']['enabled'], manifest['manufacturing']['available']),
                         (False, False))

        # only in that company
        self.assertEqual(self.admin_a.get('/api/v1/machines/').status_code, 200)
        self.assertIn('manufacturing', {m['key'] for m in self.admin_a.get('/api/v1/system/modules/').data})

    def test_what_needs_a_taken_away_module_goes_too(self):
        self.allow(modules={'sales': False})
        keys = {m['key'] for m in self.admin_b.get('/api/v1/system/modules/').data}
        self.assertTrue({'sales', 'collection', 'portal'}.isdisjoint(keys))
        products = {m['key']: m for m in self.admin_b.get('/api/v1/system/modules/').data}['products']
        self.assertNotIn('sales', products['dependents'])
        self.assertEqual(self.admin_b.get('/api/v1/customers/').status_code, 403)

    def test_giving_it_back_restores_the_companys_own_choice(self):
        self.admin_b.patch('/api/v1/system/modules/manufacturing/', {'enabled': False}, format='json')
        self.allow(modules={'manufacturing': False})
        self.allow(modules={'manufacturing': True})
        self.assertEqual(self.admin_b.get('/api/v1/machines/').status_code, 403)       # its admin had it off
        self.assertEqual(self.admin_b.patch('/api/v1/system/modules/manufacturing/', {'enabled': True},
                                            format='json').status_code, 200)
        self.assertEqual(self.admin_b.get('/api/v1/machines/').status_code, 200)

    def test_a_taken_away_feature_is_off_and_hidden(self):
        from apps.core.system.services import feature_enabled
        self.assertEqual(self.allow(features={'hr.weekly_off': False}).status_code, 200)
        keys = {f['key'] for f in self.admin_b.get('/api/v1/system/features/').data}
        self.assertNotIn('hr.weekly_off', keys)
        self.assertEqual(self.admin_b.patch('/api/v1/system/features/hr.weekly_off/', {'enabled': True},
                                            format='json').status_code, 404)
        manifest = self.admin_b.get('/api/v1/system/manifest/').data
        self.assertFalse(manifest['features']['hr.weekly_off']['enabled'])
        with use_organization(Organization.objects.get(id=self.b.id)):
            self.assertFalse(feature_enabled('hr.weekly_off'))
        self.assertTrue(feature_enabled('hr.weekly_off'))                       # company A keeps it

    def test_audit_log_can_be_taken_away_hidden_and_still_records(self):
        from apps.core.audit.models import AuditLog, ChangeLog
        res = self.allow(modules={'audit': False})
        self.assertEqual(res.status_code, 200, res.data)
        row = {m['key']: m for m in res.data['modules']}['audit']
        self.assertEqual((row['allowed'], row['available'], row['enabled']), (False, False, False))

        # hidden from the company: no screen, no API, no entry in its module list
        self.assertNotIn('audit', {m['key'] for m in self.admin_b.get('/api/v1/system/modules/').data})
        self.assertEqual(self.admin_b.get('/api/v1/auth/audit-logs/').status_code, 403)
        self.assertEqual(self.admin_b.get('/api/v1/auth/change-logs/').status_code, 403)
        self.assertEqual(self.admin_b.patch('/api/v1/system/modules/audit/', {'enabled': True},
                                            format='json').status_code, 404)

        # but the calculation keeps going: writes in that company still land in its logs
        self.admin_b.patch('/api/v1/system/modules/manufacturing/', {'enabled': False}, format='json')
        with use_organization(Organization.objects.get(id=self.b.id)):
            self.assertTrue(ChangeLog.objects.filter(entity_type='system.ModuleState',
                                                     entity_label='manufacturing').exists())
            self.assertTrue(AuditLog.objects.filter(path__contains='/api/v1/system/modules/manufacturing/').exists())

        # giving it back brings the company's own choice back
        self.assertEqual(self.allow(modules={'audit': True}).status_code, 200)
        self.assertEqual(self.admin_b.get('/api/v1/auth/audit-logs/').status_code, 200)

    def test_portal_sign_up_follows_the_customer_portal_feature(self):
        self.allow(features={'portal.customer_portal': False})
        res = api(organization=self.b).post('/api/v1/auth/register/', {
            'first_name': 'C', 'email': 'c@test.com', 'phone': '01711000001', 'password': 'Strong-pass-123'},
            format='json')
        self.assertEqual(res.status_code, 403)
        self.assertIn('not available', str(res.data))

    def test_platform_admins_see_everything_and_core_stays(self):
        self.allow(modules={'manufacturing': False})
        self.allow(features={'hr.weekly_off': False})
        platform_in_b = api(User.objects.get(email='root@test.com'), self.b)
        rows = {m['key']: m for m in platform_in_b.get('/api/v1/system/modules/').data}
        self.assertEqual((rows['manufacturing']['available'], rows['manufacturing']['enabled']), (False, True))
        # a platform admin keeps seeing and opening it there; the company's people don't
        self.assertEqual(platform_in_b.get('/api/v1/machines/').status_code, 200)
        self.assertEqual(self.admin_b.get('/api/v1/machines/').status_code, 403)
        manifest = platform_in_b.get('/api/v1/system/manifest/').data
        self.assertTrue({m['key']: m['enabled'] for m in manifest['modules']}['manufacturing'])
        self.assertTrue(manifest['features']['hr.weekly_off']['enabled'])
        self.assertIn('production', {r['slug'] for r in manifest['reports']})
        features = {f['key']: f for f in platform_in_b.get('/api/v1/system/features/').data}
        self.assertFalse(features['hr.weekly_off']['available'])
        # and changes the company's own switch, which its admin gets back if it is given back
        self.assertEqual(platform_in_b.patch('/api/v1/system/modules/manufacturing/', {'enabled': False},
                                             format='json').status_code, 200)
        self.assertEqual(platform_in_b.get('/api/v1/machines/').status_code, 403)

        self.assertEqual(self.allow(modules={'products': False}).status_code, 400)       # every company has it
        self.assertEqual(self.allow(modules={'nope': False}).status_code, 400)
        self.assertEqual(self.allow(features={'hr.nope': False}).status_code, 400)
        res = self.platform.get(f'/api/v1/platform/organizations/{self.b.id}/')
        self.assertEqual(res.data['blocked_modules'], ['manufacturing'])

    def test_company_admins_cannot_change_what_they_may_have(self):
        res = self.admin_b.patch(f'/api/v1/platform/organizations/{self.b.id}/modules/',
                                 {'modules': {'manufacturing': False}}, format='json')
        self.assertEqual(res.status_code, 403)
        self.admin_b.patch('/api/v1/organization/', {'blocked_modules': ['sales']}, format='json')
        self.assertEqual(Organization.objects.get(id=self.b.id).blocked_modules, [])

    def test_roles_offer_only_what_the_company_has_and_keep_the_rest(self):
        from apps.core.accounts.models import AccessGroup
        with use_organization(self.b):
            full = AccessGroup.objects.get(name='Full access')
            machines = AccessGroup.objects.get(name='Manufacturing: full')
            role = Role.objects.create(name='plant')
            role.groups.set([full, machines])
            had = set(full.permissions)
        self.allow(modules={'manufacturing': False})

        catalog = {m['module'] for m in self.admin_b.get('/api/v1/auth/permissions/').data}
        self.assertNotIn('manufacturing', catalog)
        groups = {g['name']: g for g in self.admin_b.get('/api/v1/auth/access-groups/').data}
        self.assertNotIn('Manufacturing: full', groups)
        shown = groups['Full access']['permissions']
        self.assertFalse([c for c in shown if c.startswith('manufacturing.')])
        res = self.admin_b.get(f'/api/v1/auth/roles/{role.id}/').data
        self.assertEqual(res['group_names'], ['Full access'])
        self.assertFalse([c for c in res['permissions'] if c.startswith('manufacturing.')])

        # saving what the screen shows keeps what it doesn't
        res = self.admin_b.patch(f'/api/v1/auth/access-groups/{full.id}/', {'permissions': shown[:-1]}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self.admin_b.patch(f'/api/v1/auth/roles/{role.id}/', {'groups': [str(full.id)]},
                                            format='json').status_code, 200)
        with use_organization(self.b):
            full.refresh_from_db()
            self.assertEqual(set(full.permissions), had - {shown[-1]})
            self.assertEqual(set(role.groups.all()), {full, machines})

        # and nothing of it can be given out
        res = self.admin_b.patch(f'/api/v1/auth/access-groups/{full.id}/',
                                 {'permissions': [*shown[:-1], 'manufacturing.machines.view']}, format='json')
        self.assertEqual(res.status_code, 200)          # it already had it: kept, not newly given
        with use_organization(self.b):
            fresh = AccessGroup.objects.create(name='Fresh')
        res = self.admin_b.patch(f'/api/v1/auth/access-groups/{fresh.id}/', {'permissions': ['manufacturing.machines.view']},
                                 format='json')
        self.assertEqual(res.status_code, 400)
        other = self.admin_b.post('/api/v1/auth/roles/', {'name': 'x', 'groups': [str(machines.id)]}, format='json')
        self.assertEqual(other.status_code, 400)

class SettingsTests(TestCase):

    def setUp(self):
        self.admin = api(make_user('boss@test.com', user_type='admin'))
        self.staff = api(make_user('desk@test.com', role='sales'))

    def test_admins_change_the_settings_and_staff_read_them(self):
        res = self.admin.patch('/api/v1/organization/', {
            'legal_name': 'Main Co Ltd', 'timezone': 'Asia/Dhaka', 'number_prefixes': {'so': 'inv'}}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['number_prefixes'], {'SO': 'INV'})
        self.assertEqual(self.staff.get('/api/v1/organization/').data['legal_name'], 'Main Co Ltd')
        res = self.admin.patch('/api/v1/organization/', {'language': 'bn'}, format='json')
        self.assertEqual(res.data['language'], 'bn')
        self.assertEqual(self.admin.get('/api/v1/auth/profile/').data['organization']['language'], 'bn')
        self.assertEqual(self.admin.patch('/api/v1/organization/', {'language': 'fr'}, format='json').status_code, 400)
        res = self.admin.patch('/api/v1/organization/', {'memo': {'title': ' ক্যাশ মেমো ', 'tagline': ''}}, format='json')
        self.assertEqual(res.data['memo'], {'title': 'ক্যাশ মেমো'})
        self.assertEqual(self.admin.patch('/api/v1/organization/', {'memo': {'colour': 'blue'}}, format='json')
                         .status_code, 400)
        self.assertEqual(self.staff.patch('/api/v1/organization/', {'name': 'x'}, format='json').status_code, 403)
        self.assertEqual(self.admin.patch('/api/v1/organization/', {'timezone': 'Mars/Base'}, format='json')
                         .status_code, 400)

    def test_a_machine_key_works_in_its_machines_organization(self):
        from apps.scm.manufacturing.models import Machine
        b = make_organization('Beta')
        with use_organization(b):
            wh = make_warehouse('F1')
            machine = Machine.objects.create(code='M1', name='Press', warehouse=wh)
        res = api().post('/api/v1/production-runs/scan/', {'code': 'nothing'}, format='json',
                         HTTP_X_MACHINE_KEY=machine.api_key)
        self.assertNotIn(res.status_code, (401, 403))     # the device was recognised (no run is open: 400)


class PublicPageTests(TestCase):

    def test_a_portal_link_shows_only_the_company_name(self):
        org = make_organization('Beta Traders')
        res = api(organization=org).get('/api/v1/organization/public/')
        self.assertEqual(res.data, {'name': 'Beta Traders', 'slug': org.slug, 'language': 'en'})
        from rest_framework.test import APIClient
        self.assertEqual(APIClient().get('/api/v1/organization/public/', HTTP_X_ORGANIZATION='nope').status_code, 404)
