import re

from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from common.events import publish
from common.tenancy import use_organization
from ..models import Membership, Organization

PORTAL_TYPES = ('customer', 'vendor')


class OrganizationService:
    """Organizations: who may open which, creating one (always with its first admin), and its setup."""

    # ── who may open which ──

    @staticmethod
    def memberships(user, audience=None):
        """Active memberships in active organizations. audience: 'staff' | 'portal' | None (both)."""
        rows = Membership.objects.filter(user=user, is_active=True, organization__is_active=True)
        if audience == 'staff':
            rows = rows.filter(user_type__in=Membership.STAFF_TYPES)
        elif audience == 'portal':
            rows = rows.filter(user_type__in=PORTAL_TYPES)
        return rows.select_related('organization', 'role').order_by('organization__name')

    @staticmethod
    def openable(user, audience=None):
        """The organizations this user may open. Platform admins: every organization (for staff work)."""
        if user.is_superuser and audience != 'portal':
            return Organization.objects.order_by('name')
        return Organization.objects.filter(
            id__in=OrganizationService.memberships(user, audience).values('organization_id')).order_by('name')

    @staticmethod
    def can_open(user, organization_id, audience=None):
        if organization_id is None or not user.is_active:
            return False
        return OrganizationService.openable(user, audience).filter(id=organization_id).exists()

    @staticmethod
    def find(value):
        """An organization by id or slug, or None."""
        if not value:
            return None
        value = str(value).strip()
        if re.fullmatch(r'[0-9a-fA-F-]{36}', value):
            return Organization.objects.filter(id=value).first()
        return Organization.objects.filter(slug=value.lower()).first()

    @staticmethod
    def choose(user, requested=None, audience=None):
        """
        The organization to open at sign-in or on a switch: the one asked for (if allowed), else the one
        they used last, else the first they belong to. None when there is none.
        """
        openable = OrganizationService.openable(user, audience)
        if requested:
            org = OrganizationService.find(requested)
            if org is None or not openable.filter(id=org.id).exists():
                raise PermissionError("You don't have access to that organization.")
            return org
        last = openable.filter(id=user.current_organization_id).first()
        if last is not None:
            return last
        active = openable.filter(is_active=True)
        return active.first() or openable.first()

    @staticmethod
    def remember(user, organization):
        """They are working in `organization` now: open it next time."""
        if user.current_organization_id != organization.id:
            user.current_organization = organization
            user.save(update_fields=['current_organization', 'updated_at'])
        Membership.objects.filter(user=user, organization=organization).update(last_used_at=timezone.now())

    # ── creating one ──

    @staticmethod
    def unique_slug(name, wanted=None):
        base = slugify(wanted or name)[:50] or 'company'
        slug, n = base, 1
        while Organization.objects.filter(slug=slug).exists():
            n += 1
            slug = f"{base}-{n}"
        return slug

    @staticmethod
    @transaction.atomic
    def create(name, admin, created_by=None, slug=None, **details):
        """
        A new organization, ready to use: its first admin (every organization has one) and the starter data
        each module installs (roles and access groups, chart of accounts, money accounts, …).

        admin: an existing User, or {'email', 'first_name', 'last_name', 'password'} for a new login
        (an email that already has a login just becomes a member).
        """
        from apps.core.accounts.models import User

        org = Organization.objects.create(name=name, slug=OrganizationService.unique_slug(name, slug),
                                          created_by=created_by, **details)
        with use_organization(org):
            publish('tenancy.organization_created', organization=org)
            if not isinstance(admin, User):
                email = admin['email'].strip()
                existing = User.objects.filter(email__iexact=email).first()
                if existing is None:
                    if not admin.get('password'):
                        raise ValueError('A password is needed for the new admin login.')
                    admin = User.objects.create_user(
                        email=email, password=admin['password'], first_name=admin.get('first_name') or email,
                        last_name=admin.get('last_name', ''), phone=admin.get('phone', ''))
                else:
                    admin = existing
            admin.join(org, 'admin')
        return org

    # ── setup ──

    @staticmethod
    def setup_checklist(org):
        """What a new organization still needs before it is ready (the setup wizard shows this)."""
        from apps.finance.payments.models import MoneyAccount
        from apps.scm.warehouse.models import Warehouse

        with use_organization(org):
            steps = [
                ('company', 'Company details', bool(org.legal_name or org.address or org.phone)),
                ('warehouse', 'A shop, store or factory', Warehouse.objects.filter(is_active=True).exists()),
                ('money', 'Cash and bank accounts', MoneyAccount.objects.filter(is_active=True).exists()),
                ('team', 'Another staff login',
                 Membership.objects.filter(organization=org, is_active=True).count() > 1),
            ]
        return [{'key': k, 'title': t, 'done': done} for k, t, done in steps]

    @staticmethod
    @transaction.atomic
    def complete_setup(org):
        """Setup is done; modules may finish their part (e.g. a cash drawer for each shop made in the wizard)."""
        if org.setup_completed_at is None:
            org.setup_completed_at = timezone.now()
            org.save(update_fields=['setup_completed_at', 'updated_at'])
        with use_organization(org):
            publish('tenancy.setup_completed', organization=org)
        return org
