from apps.core.system.registry import Entity, Module, register

register(
    Module('collection', 'Due collection', domain='commerce', depends=('sales',),
           description='Collecting customer dues (field, counter, office), oldest due first. '
                       'A collection is a group of payments sharing one slip number.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('collection.collections', 'Due collections'),
)
