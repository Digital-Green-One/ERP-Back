from rest_framework_simplejwt.authentication import JWTAuthentication

from .middleware import REQUEST_AUTH


class TenantJWTAuthentication(JWTAuthentication):
    """JWT, reusing what TenantMiddleware already checked for this request (one user lookup, not two)."""

    def authenticate(self, request):
        cached = getattr(request._request, REQUEST_AUTH, None)
        if cached is not None:
            return cached
        return super().authenticate(request)
