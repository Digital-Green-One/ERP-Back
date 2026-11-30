from apps.core.system.registry import Entity, Module, register

register(
    Module('collection', 'Due collection & daily closing', domain='commerce', depends=('sales',),
           description='Collecting customer dues (field, counter, office), oldest due first; '
                       'daily closing per shop with cash check.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('collection.closings', 'Daily closings'),
    Entity('collection.collections', 'Due collections'),
)
