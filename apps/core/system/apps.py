from django.apps import AppConfig


class SystemConfig(AppConfig):
    name = 'apps.core.system'
    verbose_name = 'System: modules & features'

    def ready(self):
        # every app's manifest.py: modules, features, reports (see registry.py)
        from . import registry
        registry.load()
        from . import access  # noqa: F401  registers the permission checks (manage.py check)
