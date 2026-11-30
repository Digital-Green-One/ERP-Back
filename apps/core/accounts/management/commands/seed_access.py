from common.commands import OrganizationCommand
from apps.core.accounts.access import prune_unknown, seed_defaults
from apps.core.accounts.models import AccessGroup, Role


class Command(OrganizationCommand):
    help = ("Create the default access groups (Everyone, one per role, Full access, '<Module>: view/full') "
            "and give them to their roles. Groups that already exist are left alone; permissions that no "
            "longer exist are removed from every group.")
    every_organization = True   # runs for each organization

    def add_arguments(self, parser):
        parser.add_argument('--reset', action='store_true',
                            help='Also put the default groups back to their defaults, e.g. after adding new '
                                 'APIs (groups you made yourself are never touched).')

    def handle(self, *args, **options):
        pruned = prune_unknown(AccessGroup)
        if pruned:
            self.stdout.write(f"  Removed permissions that no longer exist from {pruned} groups.")
        touched = seed_defaults(AccessGroup, Role, reset=options['reset'])
        for name in touched:
            self.stdout.write(f"  {name}")
        self.stdout.write(self.style.SUCCESS(f"{len(touched)} access groups created or reset."))
