from rest_framework import viewsets, mixins, status
from rest_framework.decorators import action
from rest_framework.response import Response

from ..models import StockTransfer
from ..serializers import StockTransferSerializer, StockTransferCreateSerializer
from ..services import StockTransferService
from .base import STOCK_OPS_ACCESS


class StockTransferViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Move stock between warehouses: create (draft) → dispatch → receive."""
    queryset = StockTransfer.objects.select_related('from_warehouse', 'to_warehouse', 'created_by', 'dispatched_by', 'received_by').prefetch_related('items__product')
    serializer_class = StockTransferSerializer
    filterset_fields = ['status', 'from_warehouse', 'to_warehouse']
    search_fields = ['transfer_number']
    permission_entity = 'warehouse.transfers'
    permission_labels = {'dispatch_transfer': 'Dispatch', 'receive': 'Receive'}
    role_access = STOCK_OPS_ACCESS

    def create(self, request, *args, **kwargs):
        serializer = StockTransferCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        transfer = StockTransferService.create(
            from_warehouse_id=data['from_warehouse_id'],
            to_warehouse_id=data['to_warehouse_id'],
            items=data['items'],
            user=request.user,
            notes=data['notes'],
        )
        if data['dispatch_now']:
            transfer = StockTransferService.dispatch(transfer.id, request.user)
        return Response(StockTransferSerializer(transfer).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='dispatch')
    def dispatch_transfer(self, request, pk=None):
        transfer = StockTransferService.dispatch(self.get_object().id, request.user)
        return Response(StockTransferSerializer(transfer).data)

    @action(detail=True, methods=['post'])
    def receive(self, request, pk=None):
        transfer = StockTransferService.receive(self.get_object().id, request.user)
        return Response(StockTransferSerializer(transfer).data)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        transfer = StockTransferService.cancel(self.get_object().id, request.user)
        return Response(StockTransferSerializer(transfer).data)
