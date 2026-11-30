from rest_framework import viewsets, mixins, status
from rest_framework.response import Response

from ..filters import StockAdjustmentFilter
from ..models import StockAdjustment
from ..serializers import StockAdjustmentSerializer, StockAdjustmentCreateSerializer
from ..services import StockAdjustmentService
from .base import STOCK_OPS_ACCESS


class StockAdjustmentViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Stock counts and corrections. Adjustments are permanent (make a new one to correct)."""
    queryset = StockAdjustment.objects.select_related('warehouse', 'created_by').prefetch_related('items__product')
    serializer_class = StockAdjustmentSerializer
    filterset_class = StockAdjustmentFilter
    search_fields = ['adjustment_number', 'notes']
    permission_entity = 'warehouse.adjustments'
    role_access = STOCK_OPS_ACCESS

    def create(self, request, *args, **kwargs):
        serializer = StockAdjustmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        adjustment = StockAdjustmentService.create(
            warehouse_id=data['warehouse_id'],
            reason=data['reason'],
            items=data['items'],
            user=request.user,
            notes=data['notes'],
            adjusted_at=data['adjusted_at'],
        )
        return Response(StockAdjustmentSerializer(adjustment).data, status=status.HTTP_201_CREATED)
