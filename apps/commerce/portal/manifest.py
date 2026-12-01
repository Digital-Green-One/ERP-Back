from apps.core.system.registry import Module, Feature, register

register(
    Module('portal', 'Customer & vendor portal', domain='commerce', depends=('sales',),
           description='Self-service for customer and vendor logins.'),
    Feature('portal.customer_portal', 'Customer portal',
            description='Customers log in to see prices, order, and check their invoices, dues and ledger. '
                        'Also allows customer self-registration.'),
    Feature('portal.vendor_portal', 'Vendor portal', requires=('purchases',),
            description='Suppliers log in to see and acknowledge purchase orders, receipts and payments.'),
)
