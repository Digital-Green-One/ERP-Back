from apps.core.system.registry import Entity, Module, register

register(
    Module('manufacturing', 'Manufacturing', domain='scm', depends=('products',),
           description='Recipes (BOM), machines, production runs with scanning, production cost, mismatches.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('manufacturing.boms', 'Bills of materials'),
    Entity('manufacturing.live', 'Live production'),
    Entity('manufacturing.machines', 'Machines',
           actions={'api_key': 'See machine API keys'},
           defaults={'supervisor': ('api_key',)}),
    Entity('manufacturing.batches', 'Production batches'),
    Entity('manufacturing.mismatches', 'Production mismatches'),
    Entity('manufacturing.runs', 'Production runs',
           actions={'close_any': "Close other operators' runs"},
           defaults={'supervisor': ('close_any',)}),
)
