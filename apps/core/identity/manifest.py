from apps.core.system.registry import Module, register

register(
    Module('identity', 'Users & roles', domain='core', required=True,
           description='Staff, customer and vendor logins; roles and what each role may do.'),
)
