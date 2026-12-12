from apps.core.system.registry import Module, register

register(
    Module('organizations', 'Organizations', domain='core', required=True,
           description='The companies using the system, their settings and setup, and who belongs to which.'),
)
