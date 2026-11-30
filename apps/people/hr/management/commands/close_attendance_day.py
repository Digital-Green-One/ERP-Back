from datetime import date as date_type, timedelta

from django.utils import timezone

from common.commands import OrganizationCommand
from apps.core.system.services import module_enabled
from apps.people.hr.attendance import AttendanceService


class Command(OrganizationCommand):
    help = ("Fill in attendance for everyone without a record on a day (default: yesterday): "
            "leave, holiday, weekly off or absent. Run nightly from cron.")
    every_organization = True   # runs for each organization

    def add_arguments(self, parser):
        parser.add_argument('--date', help='YYYY-MM-DD (default: yesterday)')

    def handle(self, *args, date=None, **options):
        if not module_enabled('hr'):
            self.stdout.write('The HR module is off: nothing to do.')
            return
        day = date_type.fromisoformat(date) if date else timezone.localdate() - timedelta(days=1)
        result = AttendanceService.close_day(day)
        marked = ', '.join(f"{k}: {v}" for k, v in result['marked'].items()) or 'nobody missing'
        self.stdout.write(self.style.SUCCESS(f"{day} ({result['day']}): {marked}"))
