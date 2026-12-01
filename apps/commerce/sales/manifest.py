from django.conf import settings

from apps.core.system.registry import Entity, Feature, Module, register

register(
    Module('sales', 'Sales & customers', domain='commerce', depends=('products',),
           description='Customers, wholesale orders, returns, invoices, customer due ledger, credit limits, '
                       'and collecting customers\' dues (oldest due first).'),
    Feature('sales.auto_customer_due', 'Due for customers added at checkout',
            description='Customers created automatically from a phone number at checkout may buy on due '
                        'without a credit limit. Off = they must pay in full until staff set a limit.',
            default=lambda: settings.AUTO_CUSTOMER_ALLOW_DUE),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('sales.customer_ledger', 'Customer ledger'),
    Entity('sales.collections', 'Due collections'),
    Entity('sales.customers', 'Customers'),
    Entity('sales.orders', 'Sales orders'),
    Entity('sales.returns', 'Sales returns'),
)
