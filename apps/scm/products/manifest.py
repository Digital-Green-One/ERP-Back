from apps.core.system.registry import Entity, Module, register

register(
    Module('products', 'Products & inventory', domain='scm', required=True, depends=('warehouse',),
           description='Item master, barcodes, prices, stock per warehouse, stock ledger, average cost.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('products.categories', 'Categories'),
    Entity('products.stock_ledger', 'Stock movements'),
    Entity('products.inventory', 'Stock levels'),
    Entity('products.low_stock', 'Low-stock alerts'),
    Entity('products.stock_closings', 'Monthly stock closings'),
    Entity('products.products', 'Products & prices'),
)
