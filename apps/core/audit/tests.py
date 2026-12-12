from django.test import TestCase

from apps.core.audit.models import AuditLog
from common.testing import api, make_user


class ChangeLogTests(TestCase):
    """Major records keep a field-by-field history of who changed what."""

    def setUp(self):
        from common.testing import make_warehouse, make_product, add_stock, make_customer
        self.admin = make_user(superuser=True)
        self.client = api(self.admin)
        self.wh = make_warehouse()
        self.p = make_product()
        add_stock(self.p, self.wh, 50)
        self.customer = make_customer()

    def history(self, entity_type, entity_id):
        from apps.core.audit.models import ChangeLog
        return list(ChangeLog.objects.filter(entity_type=entity_type, entity_id=str(entity_id)).order_by('created_at'))

    def test_update_records_old_and_new_and_who(self):
        res = self.client.patch(f'/api/v1/products/{self.p.id}/', {'retail_price': '30', 'name': 'Better'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        log = self.history('products.Product', self.p.id)[-1]
        self.assertEqual(log.action, 'updated')
        self.assertEqual(log.user, self.admin)
        self.assertEqual(log.changes['retail_price'], ['25', '30'])
        self.assertEqual(log.changes['name'], ['Product P1', 'Better'])
        self.assertNotIn('updated_at', log.changes)
        self.assertEqual(log.entity_label, 'P1 - Better')

    def test_order_lifecycle_is_one_entry_per_request(self):
        res = self.client.post('/api/v1/sales-orders/', {
            'customer_id': str(self.customer.id), 'warehouse_id': str(self.wh.id),
            'items': [{'product_id': str(self.p.id), 'quantity': 2}]}, format='json')
        order_id = res.data['id']
        self.client.post(f'/api/v1/sales-orders/{order_id}/confirm/')
        logs = self.history('sales.SalesOrder', order_id)
        self.assertEqual([l.action for l in logs], ['created', 'updated'])     # not one per internal save
        self.assertEqual(logs[0].changes['status'], [None, 'draft'])
        self.assertEqual(logs[1].changes['status'], ['draft', 'confirmed'])

    def test_failed_request_logs_nothing(self):
        from apps.core.audit.models import ChangeLog
        before = ChangeLog.objects.count()
        res = self.client.post('/api/v1/sales-orders/', {
            'customer_id': str(self.customer.id), 'warehouse_id': str(self.wh.id),
            'items': [{'product_id': str(self.p.id), 'quantity': 999}]}, format='json')   # not enough stock
        self.assertEqual(res.status_code, 400)
        self.assertEqual(ChangeLog.objects.count(), before)

    def test_passwords_never_in_change_log_and_admin_only(self):
        self.client.post('/api/v1/auth/users/', {'first_name': 'N', 'email': 'n@test.com', 'password': 'Secret-123456'},
                         format='json')
        log = self.history('accounts.User', __import__('apps.core.identity.models', fromlist=['User']).User.objects.get(
            email='n@test.com').id)[0]
        self.assertNotIn('password', log.changes)
        rows = self.client.get('/api/v1/auth/change-logs/', {'entity_type': 'accounts.User'}).data['results']
        self.assertEqual(rows[0]['entity_label'], 'n@test.com')
        self.assertEqual(api(make_user('s@test.com', role='sales')).get('/api/v1/auth/change-logs/').status_code, 403)


class LogRetentionTests(TestCase):
    """Old log rows are removed; recent ones always stay."""

    def make_logs(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.core.audit.models import AuditLog, ChangeLog
        now = timezone.now()
        for days in (10, 200, 400):
            a = AuditLog.objects.create(action='update', entity_type='x')
            c = ChangeLog.objects.create(entity_type='x', entity_id='1', action='updated')
            AuditLog.objects.filter(pk=a.pk).update(created_at=now - timedelta(days=days))
            ChangeLog.objects.filter(pk=c.pk).update(created_at=now - timedelta(days=days))
        for days in (800,):
            c = ChangeLog.objects.create(entity_type='x', entity_id='1', action='updated')
            ChangeLog.objects.filter(pk=c.pk).update(created_at=now - timedelta(days=days))

    def test_prune_command_keeps_recent_rows(self):
        from django.core.management import call_command
        from apps.core.audit.models import AuditLog, ChangeLog
        self.make_logs()
        call_command('prune_logs', stdout=__import__('io').StringIO())
        # audit log keeps 180 days → only the 10-day row; change log keeps 730 → 10, 200, 400
        self.assertEqual(AuditLog.objects.filter(entity_type='x').count(), 1)
        self.assertEqual(ChangeLog.objects.filter(entity_type='x').count(), 3)

    def test_settings_cannot_delete_the_last_30_days(self):
        from django.test import override_settings
        from apps.core.audit.log_retention import prune
        from apps.core.audit.models import AuditLog
        self.make_logs()
        with override_settings(AUDIT_LOG_KEEP_DAYS=0):
            prune()
        self.assertEqual(AuditLog.objects.filter(entity_type='x').count(), 1)   # the 10-day row survives

    def test_admin_api(self):
        self.make_logs()
        admin = make_user(superuser=True)
        res = api(admin).get('/api/v1/auth/log-retention/')
        self.assertEqual((res.data['audit_log']['keep_days'], res.data['audit_log']['due_for_removal']), (180, 2))
        res = api(admin).post('/api/v1/auth/log-retention/')
        self.assertEqual(res.data['deleted'], {'audit_log': 2, 'change_log': 1})
        self.assertEqual(api(make_user('s@test.com', role='sales')).get('/api/v1/auth/log-retention/').status_code, 403)


class AuditResponseTests(TestCase):

    def test_response_is_logged_with_secrets_hidden(self):
        admin = make_user(superuser=True)
        res = api(admin).post('/api/v1/warehouses/', {'code': 'W7', 'name': 'Seven'}, format='json')
        log = AuditLog.objects.get(action='create', entity_type='warehouse.Warehouse')
        self.assertEqual(log.response_data['id'], res.data['id'])
        self.assertEqual(log.response_data['code'], 'W7')

        # a refused request keeps the error the user got
        api(admin).post('/api/v1/warehouses/', {'code': 'W7', 'name': 'Again'}, format='json')
        failed = AuditLog.objects.filter(entity_type='warehouse.Warehouse', status_code=400).get()
        self.assertFalse(failed.response_data['success'])

        # tokens / passwords in an answer are hidden
        from apps.core.audit.request_log import response_snapshot
        self.assertEqual(response_snapshot({'access': 'abc', 'user': {'password': 'x', 'name': 'A'}}),
                         {'access': '***', 'user': {'password': '***', 'name': 'A'}})

    def test_big_answers_are_shortened(self):
        from apps.core.audit.request_log import response_snapshot
        snap = response_snapshot({'count': 5000, 'results': [{'name': 'x' * 50}] * 1000})
        self.assertEqual((snap['count'], snap['_truncated']), (5000, True))
        self.assertNotIn('results', snap)


class AuditFilterTests(TestCase):

    def test_filters_by_result_time_and_options(self):
        from django.utils import timezone
        admin = make_user(superuser=True)
        client = api(admin)
        client.post('/api/v1/warehouses/', {'code': 'W1', 'name': 'One'}, format='json')
        client.post('/api/v1/warehouses/', {'code': 'W1', 'name': 'Dup'}, format='json')          # 400
        api(make_user('s@test.com', role='sales')).post('/api/v1/warehouses/', {'code': 'X'}, format='json')  # 403
        get = lambda **p: client.get('/api/v1/auth/audit-logs/', p).data['results']
        self.assertTrue(all(r['status_code'] < 400 for r in get(result='ok')))
        self.assertEqual({r['status_code'] for r in get(result='failed', entity_type='warehouse.Warehouse')}, {400, 403})
        self.assertEqual({r['status_code'] for r in get(result='denied')}, {403})
        future = (timezone.now() + timezone.timedelta(hours=1)).isoformat()
        self.assertEqual(get(time_from=future), [])
        options = client.get('/api/v1/auth/audit-logs/filter-options/').data
        self.assertIn('warehouse.Warehouse', options['entity_types'])
        self.assertIn('s@test.com', [u['email'] for u in options['users']])
        for key in ('actions', 'entity_types', 'methods', 'user_types'):
            self.assertEqual(len(options[key]), len(set(options[key])), key)   # no duplicates


class PlatformActivityHiddenTests(TestCase):
    """A platform admin's actions are the platform's: a company's admins don't see them in the audit log."""

    def setUp(self):
        self.owner = make_user('owner@test.com', user_type='admin')
        self.root = make_user('root@test.com', superuser=True)
        api(self.root).post('/api/v1/warehouses/', {'code': 'R1', 'name': 'By platform'}, format='json')
        api(self.owner).post('/api/v1/warehouses/', {'code': 'O1', 'name': 'By owner'}, format='json')
        self.root_row = AuditLog.objects.get(user=self.root, entity_type='warehouse.Warehouse')
        self.owner_row = AuditLog.objects.get(user=self.owner, entity_type='warehouse.Warehouse')

    def test_company_admin_does_not_see_platform_admin_activity(self):
        owner = api(self.owner)
        rows = owner.get('/api/v1/auth/audit-logs/', {'page_size': 100}).data['results']
        ids = {str(r['id']) for r in rows}
        self.assertIn(str(self.owner_row.id), ids)
        self.assertNotIn(str(self.root_row.id), ids)
        options = owner.get('/api/v1/auth/audit-logs/filter-options/').data
        self.assertNotIn('root@test.com', [u['email'] for u in options['users']])
        self.assertIn('owner@test.com', [u['email'] for u in options['users']])
        self.assertEqual(owner.get(f'/api/v1/auth/audit-logs/{self.root_row.id}/').status_code, 404)

    def test_platform_admin_still_sees_it(self):
        rows = api(self.root).get('/api/v1/auth/audit-logs/', {'page_size': 100}).data['results']
        self.assertIn(str(self.root_row.id), {str(r['id']) for r in rows})
