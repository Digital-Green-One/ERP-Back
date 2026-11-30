from django.core.management.base import BaseCommand

from apps.core.audit.log_retention import keep_days, prune


class Command(BaseCommand):
    help = 'Delete audit-log and change-log rows older than their keep period (run daily, e.g. from cron).'

    def handle(self, *args, **options):
        days = keep_days()
        deleted = prune()
        self.stdout.write(self.style.SUCCESS(
            f"Audit log: removed {deleted['audit_log']} rows older than {days['audit_log']} days. "
            f"Change log: removed {deleted['change_log']} rows older than {days['change_log']} days."
        ))
