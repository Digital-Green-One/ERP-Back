from apps.core.system.registry import Module, register

register(
    Module('tenancy', 'Organizations', domain='core', required=True,
           description='The companies using the system, their settings and setup, and who belongs to which.'),
)
