from apps.core.system.registry import Module, register

register(
    Module('audit', 'Audit & change logs', domain='core', required=False, depends=('accounts',),
           description='Who did what and when, and every change to major records (old → new).'),
)
