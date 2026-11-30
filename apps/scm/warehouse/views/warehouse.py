from rest_framework import viewsets

from common.permissions import ANY_EMPLOYEE
from ..models import Warehouse
from ..serializers import WarehouseSerializer


class WarehouseViewSet(viewsets.ModelViewSet):
    queryset = Warehouse.objects.filter(is_active=True)
    serializer_class = WarehouseSerializer
    search_fields = ['code', 'name']
    permission_entity = 'warehouse.warehouses'
    role_access = {'read': [ANY_EMPLOYEE], 'write': ['warehouse']}

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=['is_active', 'updated_at'])
