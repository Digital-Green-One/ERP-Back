"""
Works out which organization each request is for, and works for it until the response is ready.

- API calls with a login token: the organization in the token ('org' claim, set at sign-in or when
  switching). Older tokens without one: the organization the user last worked in.
- A scanner device (X-Machine-Key): its machine's organization.
- The Django admin (session login): the organization the user last worked in (switch in the app).
- No login, but X-Organization: <slug> (a company's public pages, e.g. customer sign-up): that company.
- Anything else (sign-in): no organization — no business data at all.

A token for an organization the user can no longer open (membership switched off, organization
switched off) gets 403 {"organization_access": false}; the app then signs out.
"""
import zoneinfo

from django.http import JsonResponse
from django.utils import timezone
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken, AuthenticationFailed, TokenError

from common.tenancy import activate, current_organization, deactivate
from .services import OrganizationService

# what TenantJWTAuthentication hands DRF, so the token is checked and the user read only once
REQUEST_AUTH = '_tenant_jwt_auth'


def _jwt(request):
    try:
        result = JWTAuthentication().authenticate(request)
    except (InvalidToken, AuthenticationFailed, TokenError):
        return None    # DRF answers 401 itself
    setattr(request, REQUEST_AUTH, result)
    return result


def _machine_organization(key):
    from apps.scm.manufacturing.models import Machine
    row = Machine._base_manager.filter(api_key=key, is_active=True).values('organization_id').first()
    return row['organization_id'] if row else None


def resolve(request):
    """(organization id or None, refusal response or None)."""
    if request.path.startswith('/api/'):
        auth = _jwt(request) if request.META.get('HTTP_AUTHORIZATION') else None
        if auth is not None:
            user, token = auth
            claimed = token.get('org')
            if claimed:
                if OrganizationService.can_open(user, claimed):
                    return claimed, None
                return None, JsonResponse({
                    'detail': 'You no longer have access to this organization.', 'organization_access': False,
                }, status=403)
            if OrganizationService.can_open(user, user.current_organization_id):
                return user.current_organization_id, None
            return None, None
        key = request.headers.get('X-Machine-Key')
        if key:
            return _machine_organization(key), None
        # public endpoints of one company (e.g. customer sign-up on its portal): X-Organization: <slug>.
        # No login, so only what AllowAny views offer.
        named = OrganizationService.find(request.headers.get('X-Organization'))
        if named is not None and named.is_active:
            return named.id, None
        return None, None
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated and OrganizationService.can_open(user, user.current_organization_id):
        return user.current_organization_id, None
    return None, None


class TenantMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        organization_id, refusal = resolve(request)
        if refusal is not None:
            return refusal
        token = activate(organization_id, strict=True)
        request.organization_id = organization_id
        try:
            org = current_organization()
            if org is not None:
                try:
                    timezone.activate(zoneinfo.ZoneInfo(org.timezone))
                except (zoneinfo.ZoneInfoNotFoundError, ValueError):
                    pass
            return self.get_response(request)
        finally:
            timezone.deactivate()
            deactivate(token)
