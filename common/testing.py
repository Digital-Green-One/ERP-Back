"""Small factories shared by the app test suites."""
import unittest
import zlib
from decimal import Decimal

from django.core.cache import cache
from django.test.runner import DiscoverRunner
from rest_framework.test import APIClient

from apps.core.identity.models import User, Role
from apps.scm.products.models import Product
from apps.scm.products.services import InventoryService
from apps.commerce.sales.models import Customer
from apps.scm.warehouse.models import Warehouse
from common.tenancy import DEFAULT_ORGANIZATION_ID, activate, current_organization, use_organization

D = Decimal


def default_organization():
    """The organization tests work in (made by a migration; made again after a TransactionTestCase flush)."""
    from apps.core.organizations.models import Organization
    return Organization.objects.get_or_create(id=DEFAULT_ORGANIZATION_ID, defaults={'name': 'Test company',
                                                                                     'slug': 'main'})[0]


def make_organization(name='Other company', admin_email=None):
    """A second organization, with the starter data a real one gets (and an admin, if an email is given)."""
    from apps.core.organizations.services import OrganizationService
    admin = {'email': admin_email or f"admin@{name.lower().replace(' ', '-')}.test", 'first_name': 'Admin',
             'password': 'pass12345'}
    return OrganizationService.create(name, admin)


def make_user(email='admin@test.com', role=None, superuser=False, user_type=None, password='pass12345',
              organization=None):
    """A login with a membership in `organization` (default: the one being worked in)."""
    role_obj = Role.objects.get_or_create(name=role)[0] if role else None
    user = User.objects.create_user(
        email=email, password=password, first_name=email.split('@')[0],
        role=role_obj, is_superuser=superuser, is_staff=superuser,
        user_type=user_type or ('admin' if superuser else 'general'), organization=organization,
    )
    return user


def api(user=None, organization=None):
    """
    A client signed in as `user` the way the app is: a token for `organization` (default: the current one).
    Without a user: a visitor of that company's public pages (X-Organization, e.g. its portal sign-up).
    """
    client = APIClient()
    org = organization or current_organization() or default_organization()
    if user is None:
        client.credentials(HTTP_X_ORGANIZATION=org.slug)
        return client
    from apps.core.identity.services import issue_tokens
    with use_organization(org):
        user.forget_memberships()
        access = issue_tokens(user, org)['access']
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
    return client


def make_warehouse(code='WH1'):
    return Warehouse.objects.create(code=code, name=f"Warehouse {code}")


def make_product(sku='P1', **kwargs):
    defaults = dict(
        name=f"Product {sku}", type='finished', retail_price=D('25'), wholesale_price=D('20'),
        cost_price=D('10'), pack_size=6, pack_price=D('130'), carton_size=24, carton_price=D('480'),
        barcode=f"BC-{sku}",
    )
    defaults.update(kwargs)
    return Product.objects.create(sku=sku, **defaults)


def add_stock(product, warehouse, qty, cost=None):
    return InventoryService.receive_at_cost(
        product.id, warehouse.id, qty, cost if cost is not None else product.cost_price,
        movement_type='opening', reference='TEST',
    )


def make_customer(code='C1', type='retail', credit_limit=0, phone=None):
    if phone is None:
        phone = '0171' + str(zlib.crc32(code.encode()) % 10_000_000).zfill(7)  # same every run (hash() is not)
    return Customer.objects.create(
        customer_code=code, name=f"Customer {code}", phone=phone, type=type, credit_limit=credit_limit,
    )


class _FreshCacheResult(unittest.TextTestResult):
    def startTest(self, test):
        cache.clear()   # e.g. sign-in throttle counts: one test's logins must not slow down the next
        super().startTest(test)


class TenantTestRunner(DiscoverRunner):
    """Tests run inside the first organization, the way a request does, each with an empty cache (settings.TEST_RUNNER)."""

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        activate(DEFAULT_ORGANIZATION_ID)

    def setup_databases(self, **kwargs):
        # a new database has the first company but no roles / access groups: install them in it, as
        # `manage.py install_starter` does (tests that need other starter data install it themselves)
        config = super().setup_databases(**kwargs)
        from apps.core.identity.starter import install
        with use_organization(DEFAULT_ORGANIZATION_ID):
            install()
        return config

    def get_resultclass(self):
        return super().get_resultclass() or _FreshCacheResult
