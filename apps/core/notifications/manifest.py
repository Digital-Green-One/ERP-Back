from apps.core.system.registry import Module, register

register(
    Module('notifications', 'Notifications', domain='core', required=True, depends=('accounts',),
           description='In-app alerts: low stock, production problems, drawer short / over.'),
)
