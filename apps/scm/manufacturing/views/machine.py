from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from ..models import Machine
from ..serializers import MachineSerializer
from .base import PRODUCTION_READ, SUPERVISORS


class MachineViewSet(viewsets.ModelViewSet):
    queryset = Machine.objects.select_related('warehouse').all()
    serializer_class = MachineSerializer
    filterset_fields = ['warehouse', 'is_active']
    search_fields = ['code', 'name']
    permission_entity = 'manufacturing.machines'
    role_access = {'read': PRODUCTION_READ, 'write': SUPERVISORS}

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=['is_active', 'updated_at'])

    @action(detail=True, methods=['post'], url_path='regenerate-key')
    def regenerate_key(self, request, pk=None):
        machine = self.get_object()
        machine.api_key = ''
        machine.save()
        return Response(MachineSerializer(machine, context={'request': request}).data)
