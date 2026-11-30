from django.test import TestCase, TransactionTestCase

from apps.core.accounts.models import User
from apps.core.audit.models import AuditLog
from common.testing import api, make_user, make_warehouse


class AuthTests(TestCase):

    def test_public_register_creates_customer_and_ignores_role(self):
        admin_role = make_user('x@test.com', role='admin').role
        res = api().post('/api/v1/auth/register/', {
            'first_name': 'Rina', 'email': 'rina@test.com', 'phone': '017', 'password': 'Strong-pass-123',
            'role': admin_role.id,
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        user = User.objects.get(email='rina@test.com')
        self.assertEqual(user.user_type, 'customer')
        self.assertIsNone(user.role)
        self.assertEqual(user.customer_profile.type, 'retail')

    def test_login_for_all_types_and_audit(self):
        make_user('emp@test.com', role='sales')
        res = api().post('/api/v1/auth/login/', {'email': 'emp@test.com', 'password': 'pass12345'}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['user']['user_type'], 'general')
        self.assertTrue(AuditLog.objects.filter(action='login', user__email='emp@test.com').exists())

    def test_customer_login_without_profile_is_rejected(self):
        make_user('orphan@test.com', user_type='customer')
        res = api().post('/api/v1/auth/login/', {'email': 'orphan@test.com', 'password': 'pass12345'}, format='json')
        self.assertEqual(res.status_code, 401)

    def test_customer_cannot_use_staff_api(self):
        api().post('/api/v1/auth/register/', {
            'first_name': 'C', 'email': 'c@test.com', 'phone': '1', 'password': 'Strong-pass-123'}, format='json')
        customer = User.objects.get(email='c@test.com')
        self.assertEqual(api(customer).get('/api/v1/products/').status_code, 403)
        self.assertEqual(api(customer).get('/api/v1/portal/customer/profile/').status_code, 200)

    def test_role_permissions(self):
        sales = make_user('s@test.com', role='sales')
        collector = make_user('col@test.com', role='collector')
        self.assertEqual(api(sales).get('/api/v1/products/').status_code, 200)
        self.assertEqual(api(collector).post('/api/v1/products/', {}, format='json').status_code, 403)
        self.assertEqual(api(sales).post('/api/v1/purchase-orders/', {}, format='json').status_code, 403)
        self.assertEqual(api(sales).get('/api/v1/auth/users/').status_code, 403)

    def test_write_requests_are_audited(self):
        admin = make_user(superuser=True)
        res = api(admin).post('/api/v1/warehouses/', {'code': 'W9', 'name': 'Nine'}, format='json')
        self.assertEqual(res.status_code, 201)
        log = AuditLog.objects.get(action='create', entity_type='warehouse.Warehouse')
        self.assertEqual(log.user, admin)
        self.assertEqual(log.entity_id, res.data['id'])
        self.assertEqual(log.new_values['code'], 'W9')

    def test_passwords_never_logged(self):
        admin = make_user(superuser=True)
        api(admin).post('/api/v1/auth/users/', {
            'first_name': 'N', 'email': 'n@test.com', 'password': 'Secret-123456'}, format='json')
        log = AuditLog.objects.filter(entity_type='accounts.User', action='create').first()
        self.assertEqual(log.new_values['password'], '***')

    def test_logout_blacklists_refresh(self):
        make_user('l@test.com')
        tokens = api().post('/api/v1/auth/login/', {'email': 'l@test.com', 'password': 'pass12345'}, format='json').data
        user = User.objects.get(email='l@test.com')
        self.assertEqual(api(user).post('/api/v1/auth/logout/', {'refresh': tokens['refresh']}, format='json').status_code, 200)
        res = api().post('/api/v1/auth/refresh/', {'refresh': tokens['refresh']}, format='json')
        self.assertEqual(res.status_code, 401)

    def test_my_activity_only_shows_own_logs(self):
        a = make_user('a@test.com', role='warehouse')
        b = make_user('b@test.com', role='warehouse')
        make_warehouse()
        api(a).post('/api/v1/warehouses/', {'code': 'WA', 'name': 'A'}, format='json')
        api(b).post('/api/v1/warehouses/', {'code': 'WB', 'name': 'B'}, format='json')
        res = api(a).get('/api/v1/auth/my-activity/')
        self.assertEqual(res.data['count'], 1)


class FailedLoginAuditTests(TransactionTestCase):
    """Real transactions: the failed-login row must survive the rejected request."""
    serialized_rollback = True   # put back what migrations made (the first organization) after the flush

    def test_failed_login_is_logged(self):
        make_user('emp@test.com', role='sales')
        res = api().post('/api/v1/auth/login/', {'email': 'emp@test.com', 'password': 'wrong'}, format='json')
        self.assertEqual(res.status_code, 401)
        self.assertTrue(AuditLog.objects.filter(action='login_failed', entity_id='emp@test.com').exists())


class AccessTests(TestCase):
    """user → role → access groups → permission codes (apps/core/accounts/access.py)."""

    def setUp(self):
        from apps.core.accounts.models import AccessGroup, Role
        self.admin = make_user('boss@test.com', user_type='admin')
        self.role = Role.objects.create(name='desk')
        self.user = make_user('desk@test.com')
        self.user.join(None, 'general', self.role)
        self.group = AccessGroup.objects.create(name='Orders: look', permissions=['sales.orders.view'])

    def test_default_groups_reproduce_the_old_role_rules_for_every_route(self):
        # the migration built groups from role_access / action_role_access: same answer everywhere
        from apps.core.accounts.access import _old_rule, has_perm, ANY
        from apps.core.accounts.models import Role
        from apps.core.system import access
        mismatches = []
        for role in Role.objects.exclude(name__in=['desk', 'manager']):
            user = make_user(f"{role.name}@roles.test")
            user.join(None, 'general', role)
            for code, item in access.catalog().items():
                for view, method, action in item['routes']:
                    rule = _old_rule(view, method, action)
                    before = ANY in rule or role.name in rule
                    if before != has_perm(user, code):
                        mismatches.append((role.name, view.__name__, method, action, code, before))
        self.assertEqual(mismatches, [])

    def test_admin_does_everything_and_general_only_what_the_role_allows(self):
        self.assertEqual(api(self.admin).get('/api/v1/sales-orders/').status_code, 200)
        user = api(self.user)
        self.assertEqual(user.get('/api/v1/sales-orders/').status_code, 403)
        self.assertEqual(user.get('/api/v1/hr/me/').status_code in (200, 400), True)   # own data: any staff
        self.role.groups.add(self.group)
        user = api(User.objects.get(id=self.user.id))
        self.assertEqual(user.get('/api/v1/sales-orders/').status_code, 200)
        res = user.post('/api/v1/sales-orders/', {}, format='json')
        self.assertEqual(res.status_code, 403)
        self.assertIn('sales.orders.create', str(res.data))

    def test_group_for_everyone_applies_without_a_role(self):
        self.group.for_everyone = True
        self.group.save()
        nobody = make_user('norole@test.com')
        self.assertEqual(api(nobody).get('/api/v1/sales-orders/').status_code, 200)

    def test_profile_and_login_carry_the_permissions(self):
        self.role.groups.add(self.group)
        res = api(self.user).get('/api/v1/auth/profile/')
        self.assertFalse(res.data['is_admin'])
        self.assertIn('sales.orders.view', res.data['permissions'])
        self.assertNotIn('sales.orders.confirm', res.data['permissions'])
        res = api().post('/api/v1/auth/login/', {'email': 'desk@test.com', 'password': 'pass12345'}, format='json')
        self.assertIn('sales.orders.view', res.data['user']['permissions'])

    def test_admin_manages_groups_roles_and_users(self):
        admin = api(self.admin)
        res = admin.post('/api/v1/auth/access-groups/', {
            'name': 'Purchasing clerk', 'module': 'purchases',
            'permissions': ['purchases.orders.view', 'purchases.orders.create'], 'roles': [self.role.id],
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        res = admin.post('/api/v1/auth/access-groups/', {'name': 'Bad', 'permissions': ['sales.orders.fly']},
                         format='json')
        self.assertEqual(res.status_code, 400)
        role = admin.get(f'/api/v1/auth/roles/{self.role.id}/').data
        self.assertIn('purchases.orders.create', role['permissions'])
        res = admin.post('/api/v1/auth/users/', {
            'email': 'new@test.com', 'first_name': 'New', 'password': 'Strong-pass-123',
            'user_type': 'general', 'role': self.role.id,
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(admin.post('/api/v1/auth/users/', {
            'email': 'cust@test.com', 'first_name': 'C', 'password': 'Strong-pass-123', 'user_type': 'customer',
        }, format='json').status_code, 400)   # portal logins are made from the customer record
        # general users cannot manage access
        self.assertEqual(api(self.user).get('/api/v1/auth/access-groups/').status_code, 403)
        self.assertEqual(api(self.user).get('/api/v1/auth/permissions/').status_code, 403)

    def test_catalog_lists_modules_that_are_on(self):
        res = api(self.admin).get('/api/v1/auth/permissions/')
        modules = {m['module'] for m in res.data}
        self.assertIn('sales', modules)
        api(self.admin).patch('/api/v1/system/modules/payroll/', {'enabled': False}, format='json')
        modules = {m['module'] for m in api(self.admin).get('/api/v1/auth/permissions/').data}
        self.assertNotIn('payroll', modules)

    def test_the_last_admin_cannot_be_removed(self):
        res = api(self.admin).patch(f'/api/v1/auth/users/{self.admin.id}/', {'user_type': 'general'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(api(self.admin).delete(f'/api/v1/auth/users/{self.admin.id}/').status_code, 400)
        make_user('boss2@test.com', user_type='admin')
        res = api(self.admin).patch(f'/api/v1/auth/users/{self.admin.id}/', {'user_type': 'general'}, format='json')
        self.assertEqual(res.status_code, 200)

    def test_every_staff_api_names_its_entity(self):
        from apps.core.system.access import check_permission_entities
        self.assertEqual(check_permission_entities(), [])

    def test_codes_that_no_longer_exist_drop_off_when_a_group_is_saved(self):
        self.group.permissions = ['sales.orders.view', 'pos.gone.away']   # e.g. an API that was removed
        self.group.save()
        res = api(self.admin).patch(f'/api/v1/auth/access-groups/{self.group.id}/', {
            'permissions': ['sales.orders.view', 'pos.gone.away', 'sales.orders.create'],
        }, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['permissions'], ['sales.orders.create', 'sales.orders.view'])


class PlatformAdminsHiddenFromCompanyTests(TestCase):
    """Platform admins (superusers) are the platform's logins: a company's admins don't see or change them."""

    def setUp(self):
        self.owner = make_user('owner@test.com', user_type='admin')
        self.staff = make_user('staff@test.com')
        self.staff.join(None, 'general')
        self.root = make_user('root@test.com', superuser=True)
        self.root.join(None, 'admin')   # the seeded platform admins also have a membership in the company

    def emails(self, res):
        rows = res.data['results'] if isinstance(res.data, dict) else res.data
        return {r['email'] for r in rows}

    def test_company_admin_lists_only_company_logins(self):
        emails = self.emails(api(self.owner).get('/api/v1/auth/users/', {'page_size': 100}))
        self.assertIn('staff@test.com', emails)
        self.assertNotIn('root@test.com', emails)

    def test_company_admin_cannot_open_change_or_reset_a_platform_admin(self):
        owner = api(self.owner)
        url = f'/api/v1/auth/users/{self.root.id}/'
        self.assertEqual(owner.get(url).status_code, 404)
        self.assertEqual(owner.patch(url, {'first_name': 'X'}, format='json').status_code, 404)
        self.assertEqual(owner.post(f'{url}reset-password/', {'new_password': 'Another-pass-123'},
                                    format='json').status_code, 404)
        self.assertEqual(owner.get(f'{url}activity/').status_code, 404)

    def test_platform_admin_still_sees_them(self):
        self.assertIn('root@test.com', self.emails(api(self.root).get('/api/v1/auth/users/', {'page_size': 100})))
