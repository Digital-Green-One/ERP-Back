from django.db import transaction

from common.tenancy import current_organization_id
from ..models import User


@transaction.atomic
def create_portal_login(profile, user_type, email, password, first_name, last_name='', phone=''):
    """
    Give an existing Customer or Supplier record a portal login in this organization. An email that
    already has a login (e.g. the same customer buys from another company of the group) is linked as it
    is: they sign in with their own password.
    """
    if profile.user_id:
        raise ValueError('This record already has a login.')
    user = User.objects.filter(email__iexact=email).first()
    if user is None:
        user = User.objects.create_user(
            email=email, password=password, first_name=first_name, last_name=last_name, phone=phone,
        )
    elif user.membership_in(current_organization_id()) is not None:
        raise ValueError(f"'{email}' already signs in to this organization.")
    user.join(None, user_type)
    profile.user = user
    profile.save(update_fields=['user', 'updated_at'])
    return user


def set_portal_login_active(profile, active):
    """Switch the portal login on / off for this organization only."""
    if not profile.user_id:
        raise ValueError('This record has no login.')
    membership = profile.user.membership_in(current_organization_id())
    if membership is None:
        raise ValueError('This record has no login.')
    membership.is_active = active
    membership.save(update_fields=['is_active', 'updated_at'])
    profile.user.forget_memberships()
    return profile.user


def portal_login_active(profile):
    """Can its portal login sign in to this organization? None when it has no login."""
    if not profile.user_id:
        return None
    membership = profile.user.membership_in(profile.organization_id)
    return bool(profile.user.is_active and membership is not None and membership.is_active)
