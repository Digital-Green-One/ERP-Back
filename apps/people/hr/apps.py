from django.apps import AppConfig


class HrConfig(AppConfig):
    name = 'apps.people.hr'
    verbose_name = 'HR: employees, attendance, leave'

    def ready(self):
        # an operator starting a production run counts as checking in (see attendance.py)
        from common.events import subscribe
        from .services.attendance import HANDLERS
        for event, handler in HANDLERS.items():
            subscribe(event, handler)
        # a new organization starts with this app's usual setup (see starter.py)
        from .starter import install
        subscribe('tenancy.organization_created', install)
