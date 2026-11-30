from rest_framework import viewsets

from ..models import PurchaseReturn
from ..serializers import PurchaseReturnSerializer
from .base import PURCHASE_ACCESS


class PurchaseReturnViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = PurchaseReturn.objects.select_related('purchase_order', 'created_by').prefetch_related('items__product')
    serializer_class = PurchaseReturnSerializer
    filterset_fields = ['purchase_order', 'warehouse']
    search_fields = ['return_number', 'purchase_order__po_number']
    permission_entity = 'purchases.returns'
    role_access = PURCHASE_ACCESS
