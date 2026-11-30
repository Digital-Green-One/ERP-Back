from apps.core.system.registry import Entity, Module, register

register(
    Module('warehouse', 'Warehouses & transfers', domain='scm', required=True,
           description='Factories and shops, stock transfers between them, stock counts and adjustments.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('warehouse.adjustments', 'Stock adjustments'),
    Entity('warehouse.transfers', 'Stock transfers'),
    Entity('warehouse.warehouses', 'Warehouses'),
)
