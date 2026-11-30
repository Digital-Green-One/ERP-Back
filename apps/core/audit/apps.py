from django.apps import AppConfig


class AuditConfig(AppConfig):
    name = 'apps.core.audit'
    verbose_name = 'Audit & change logs'

    def ready(self):
        # field-by-field change log for the major models (see changelog.py)
        from . import changelog
        changelog.connect()
