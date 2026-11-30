from django.db.models import Q
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from common.permissions import IsAdmin
from apps.core.audit.models import AuditLog
from apps.core.system.permissions import module_required
from apps.core.audit.serializers import AuditLogSerializer
from common.tenancy import current_organization_id
from ..models import User
from ..serializers import UserSerializer, SetPasswordSerializer
from ..serializers.user import admins_left


class UserViewSet(viewsets.ModelViewSet):
    """The logins that are members of the current organization (staff, and customer / vendor portal logins)."""
    queryset = User.objects.all()
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated, IsAdmin]
    search_fields = ['first_name', 'last_name', 'email', 'employee_id', 'phone']

    def get_queryset(self):
        """Members here; ?user_type= / user_type__in= / role= / is_active= filter their membership here."""
        here = Q(memberships__organization_id=current_organization_id())
        params = self.request.query_params
        if params.get('user_type'):
            here &= Q(memberships__user_type=params['user_type'])
        if params.get('user_type__in'):
            here &= Q(memberships__user_type__in=params['user_type__in'].split(','))
        if params.get('role'):
            here &= Q(memberships__role_id=params['role'])
        if params.get('is_active') in ('true', 'false', 'True', 'False'):
            here &= Q(memberships__is_active=params['is_active'].lower() == 'true')
        qs = super().get_queryset().filter(here).distinct()
        if not self.request.user.is_superuser:
            # platform admins (superusers) are the platform's logins, not the company's: its admins neither
            # see them nor open, change or reset their passwords (they are still listed for platform admins)
            qs = qs.filter(is_superuser=False)
        return qs

    def perform_destroy(self, instance):
        # Users are referenced by orders, payments and logs: switch off their membership here instead
        m = instance.membership_in(current_organization_id())
        if m is None:
            return
        if m.user_type == 'admin' and not admins_left(m.organization_id, instance.id):
            raise ValidationError('This is the last active admin: make another admin first.')
        m.is_active = False
        m.save(update_fields=['is_active', 'updated_at'])

    @action(detail=True, methods=['post'], url_path='reset-password')
    def reset_password(self, request, pk=None):
        user = self.get_object()
        if user.memberships.exclude(organization_id=current_organization_id()).exists() and not request.user.is_superuser:
            raise ValidationError('This login is also used in another organization: only a platform admin can '
                                  'set its password.')
        serializer = SetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user.set_password(serializer.validated_data['new_password'])
        user.save(update_fields=['password', 'updated_at'])
        return Response({'status': 'password reset'})

    @action(detail=True, methods=['get'], permission_classes=[IsAuthenticated, IsAdmin, module_required('audit')])
    def activity(self, request, pk=None):
        user = self.get_object()
        logs = AuditLog.objects.filter(user=user)
        page = self.paginate_queryset(logs)
        return self.get_paginated_response(AuditLogSerializer(page, many=True).data)
