"""
Real row locking only exists on PostgreSQL, so these run there only:

    DB_ENGINE=postgres ... python manage.py test apps.commerce.sales.tests_concurrency
"""
import threading
import time
from decimal import Decimal as D
from unittest import mock, skipUnless

from django.db import connection
from django.test import TransactionTestCase

from apps.commerce.sales.services import SalesService
from apps.scm.products.models import Inventory
from apps.scm.products.services import InventoryService
from common.tenancy import current_organization_id, use_organization
from common.testing import make_user, make_warehouse, make_product, add_stock, make_customer


@skipUnless(connection.vendor == 'postgresql', 'row locks need PostgreSQL')
class LockOrderTests(TransactionTestCase):
    """See docs/ARCHITECTURE.md, "Lock order"."""
    serialized_rollback = True   # put back what migrations made (the first organization) after the flush

    def setUp(self):
        self.user = make_user('sales@test.com', role='sales')
        self.wh = make_warehouse()
        self.a, self.b = make_product('A'), make_product('B')
        add_stock(self.a, self.wh, 100)
        add_stock(self.b, self.wh, 100)
        self.customers = iter([make_customer('C1', type='wholesale'), make_customer('C2', type='wholesale')])

    def order(self, *products):
        """A draft order for its own customer, so only the stock rows are shared."""
        items = [{'product_id': p.id, 'quantity': 5} for p in products]
        return SalesService.create_order(next(self.customers).id, self.wh.id, items, self.user)

    def run_together(self, *jobs):
        """Run each job in its own thread (its own DB connection) at the same moment; return their errors."""
        errors, start = [], threading.Barrier(len(jobs))
        organization = current_organization_id()    # a new thread starts outside any organization

        def worker(job):
            try:
                start.wait()
                with use_organization(organization):
                    job()
            except Exception as exc:  # noqa: BLE001 - collected and asserted on below
                errors.append(exc)
            finally:
                connection.close()

        threads = [threading.Thread(target=worker, args=(job,)) for job in jobs]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        return errors

    def test_orders_with_the_same_products_in_opposite_order_do_not_deadlock(self):
        first, second = self.order(self.a, self.b), self.order(self.b, self.a)
        record = InventoryService._record

        def slow_record(*args, **kwargs):
            # hold each stock row a moment, so row-by-row locking would interleave and deadlock
            record(*args, **kwargs)
            time.sleep(0.3)

        with mock.patch.object(InventoryService, '_record', side_effect=slow_record):
            errors = self.run_together(
                lambda: SalesService.confirm_order(first.id, self.user),
                lambda: SalesService.confirm_order(second.id, self.user),
            )

        self.assertEqual(errors, [])
        for product in (self.a, self.b):
            self.assertEqual(Inventory.objects.get(product=product, warehouse=self.wh).quantity, D('90'))
