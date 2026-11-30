from apps.core.system.registry import Entity, Module, register

register(
    Module('purchases', 'Purchasing', domain='scm', depends=('products',),
           description='Suppliers, purchase orders, goods receipts, purchase returns, supplier payments.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('purchases.receipts', 'Goods receipts'),
    Entity('purchases.orders', 'Purchase orders'),
    Entity('purchases.returns', 'Purchase returns'),
    Entity('purchases.suppliers', 'Suppliers'),
)
