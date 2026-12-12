"""
Management commands that work inside an organization.

    class Command(OrganizationCommand):
        def handle(self, *args, **options): ...     # runs inside the organization

    manage.py seed_products --org acme        # one organization (short name or id)
    manage.py close_stock_month --org all     # each active organization in turn

Without --org: commands that run on a schedule (every_organization = True) do every active
organization; the others use the only organization there is, or the first one made.
"""
from django.core.management.base import BaseCommand, CommandError

from common.tenancy import DEFAULT_ORGANIZATION_ID, use_organization


class OrganizationCommand(BaseCommand):
    every_organization = False

    def create_parser(self, prog_name, subcommand, **kwargs):
        parser = super().create_parser(prog_name, subcommand, **kwargs)
        parser.add_argument('--org', dest='org', default=None,
                            help="Organization short name or id, or 'all' for every active one.")
        return parser

    def organizations(self, wanted):
        from apps.core.organizations.models import Organization
        from apps.core.organizations.services import OrganizationService

        if wanted == 'all' or (wanted is None and self.every_organization):
            return list(Organization.objects.filter(is_active=True).order_by('name'))
        if wanted:
            org = OrganizationService.find(wanted)
            if org is None:
                raise CommandError(f"No organization '{wanted}'.")
            return [org]
        org = (Organization.objects.filter(id=DEFAULT_ORGANIZATION_ID).first()
               or Organization.objects.order_by('created_at').first())
        if org is None:
            raise CommandError('There is no organization yet: run migrate first.')
        return [org]

    def execute(self, *args, **options):
        orgs = self.organizations(options.get('org'))
        output = []
        for org in orgs:
            if len(orgs) > 1:
                self.stdout.write(self.style.MIGRATE_HEADING(f"── {org.name} ({org.slug})"))
            with use_organization(org):
                result = super().execute(*args, **options)
            if result:
                output.append(result)
        return '\n'.join(output)
