from django.db.models import Count, Q
from rest_framework import viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from common.permissions import IsAdmin
from apps.core.system import access as system_access
from apps.core.system.services import ModuleService
from ..models import AccessGroup, Role
from ..serializers import RoleSerializer, AccessGroupSerializer
from ..serializers.access import off_modules


class RoleViewSet(viewsets.ModelViewSet):
    """Roles: a user has one; a role has any number of access groups."""
    queryset = Role.objects.prefetch_related('groups').annotate(
        user_count=Count('memberships', filter=Q(memberships__user_type='general'))).order_by('name')
    serializer_class = RoleSerializer
    permission_classes = [IsAuthenticated, IsAdmin]
    pagination_class = None

    def perform_destroy(self, instance):
        if instance.memberships.filter(user_type='general').exists():
            raise ValidationError('Users still have this role: give them another role first.')
        instance.delete()


class AccessGroupViewSet(viewsets.ModelViewSet):
    """Access groups: a named set of permissions, given to roles. Groups of modules that are off are left out."""
    queryset = AccessGroup.objects.prefetch_related('roles').all()
    serializer_class = AccessGroupSerializer
    permission_classes = [IsAuthenticated, IsAdmin]
    pagination_class = None
    filterset_fields = ['module', 'for_everyone']
    search_fields = ['name', 'description']

    def get_queryset(self):
        return super().get_queryset().exclude(module__in=off_modules())


class PermissionCatalogView(APIView):
    """Every permission there is, by module and entity (modules that are off are left out)."""
    permission_classes = [IsAuthenticated, IsAdmin]

    def get(self, request):
        return Response(system_access.catalog_for(ModuleService.enabled_map()))
