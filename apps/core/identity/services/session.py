from django.contrib.auth.models import update_last_login
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.organizations.services import OrganizationService
from common.tenancy import use_organization


def issue_tokens(user, organization):
    """A token pair for working in `organization` (its id is the 'org' claim the middleware reads)."""
    refresh = RefreshToken.for_user(user)
    refresh['org'] = str(organization.id)
    refresh['user_type'] = user.user_type
    return {'refresh': str(refresh), 'access': str(refresh.access_token)}


def start_session(user, organization, audience=None):
    """
    What signing in and switching organization answer: tokens for `organization`, and the user as they
    are there (type, role, permissions), plus the organizations they can switch to.
    """
    from ..serializers import ProfileSerializer

    with use_organization(organization):
        user.forget_memberships()
        OrganizationService.remember(user, organization)
        update_last_login(None, user)
        data = issue_tokens(user, organization)
        data['user'] = ProfileSerializer(user, context={'audience': audience}).data
    return data
