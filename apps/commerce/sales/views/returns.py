from rest_framework import viewsets

from ..filters import SalesReturnFilter
from ..models import SalesReturn
from ..serializers import SalesReturnSerializer


class SalesReturnViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = SalesReturn.objects.select_related('sales_order__customer', 'created_by').prefetch_related('items__product')
    serializer_class = SalesReturnSerializer
    filterset_class = SalesReturnFilter
    search_fields = ['return_number', 'sales_order__order_number']
    permission_entity = 'sales.returns'
    role_access = {'read': ['sales', 'accountant', 'warehouse']}
