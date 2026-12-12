from django.db import transaction
from django.utils.decorators import method_decorator
from rest_framework import generics
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError, InvalidToken
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from apps.core.audit.request_log import log_action
from apps.core.system.permissions import feature_required
from apps.core.organizations.services import OrganizationService
from common.tenancy import activate, deactivate, use_organization
from ..models import User
from ..serializers import (
    RegisterSerializer, LoginSerializer, ProfileSerializer, ChangePasswordSerializer, LogoutSerializer,
    SwitchOrganizationSerializer,
)
from ..services import start_session


# Login must not be wrapped in the request transaction, otherwise the
# "login_failed" audit row is rolled back together with the failed request.
@method_decorator(transaction.non_atomic_requests, name='dispatch')
class LoginView(TokenObtainPairView):
    """Login for every account type: employee, customer and vendor."""
    serializer_class = LoginSerializer
    permission_classes = [AllowAny]
    throttle_scope = 'auth'

    def post(self, request, *args, **kwargs):
        email = str(request.data.get('email', ''))[:100]
        try:
            response = super().post(request, *args, **kwargs)
        except (AuthenticationFailed, InvalidToken):
            # in the organization they last worked in, so its admins see it (unknown email: in none)
            known = User.objects.filter(email__iexact=email).values_list('current_organization_id', flat=True).first()
            token = activate(known) if known else None
            try:
                log_action(None, 'login_failed', 'identity.User', email, request=request, status_code=401)
            finally:
                if token is not None:
                    deactivate(token)
            raise
        user = User.objects.filter(email__iexact=email).first()
        with use_organization(response.data['user']['organization']['id']):
            log_action(user, 'login', 'identity.User', user.id if user else email,
                       request=request, status_code=response.status_code)
        return response


@method_decorator(transaction.non_atomic_requests, name='dispatch')
class SwitchOrganizationView(APIView):
    """
    Work in another organization: {organization: id or short name} → a new token pair for it, and the
    user as they are there (same answer as login). Optional `refresh`: the old refresh token, retired.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = SwitchOrganizationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            org = OrganizationService.choose(request.user, serializer.validated_data['organization'])
        except PermissionError as e:
            raise PermissionDenied(str(e)) from None
        old = request.data.get('refresh')
        if old:
            try:
                RefreshToken(old).blacklist()
            except TokenError:
                pass
        data = start_session(request.user, org)
        with use_organization(org):
            log_action(request.user, 'switch_organization', 'organizations.Organization', org.id, request=request,
                       status_code=200)
        return Response(data)


class RegisterView(generics.CreateAPIView):
    """
    Public customer self-registration on one company's portal (header X-Organization: <its short name>).
    Staff and vendors are created by an admin.
    """
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny, feature_required('portal.customer_portal')]
    throttle_scope = 'auth'


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            RefreshToken(serializer.validated_data['refresh']).blacklist()
        except TokenError as e:
            return Response({'error': str(e)}, status=400)
        log_action(request.user, 'logout', 'identity.User', request.user.id, request=request, status_code=200)
        return Response({'status': 'logged out'})


class ProfileView(generics.RetrieveUpdateAPIView):
    """My profile — works for employees, customers and vendors."""
    serializer_class = ProfileSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ['get', 'patch']

    def get_object(self):
        return self.request.user


class ChangePasswordView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        request.user.set_password(serializer.validated_data['new_password'])
        request.user.save(update_fields=['password', 'updated_at'])
        return Response({'status': 'password changed'})
