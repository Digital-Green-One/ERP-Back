from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.finance.payments.serializers import PaymentCreateSerializer, PaymentSerializer
from ..models import PurchaseOrder, GoodsReceipt
from ..serializers import (
    PurchaseOrderSerializer, PurchaseOrderCreateSerializer, PurchaseOrderUpdateSerializer,
    ReceiveGoodsSerializer, PurchaseReturnCreateSerializer, GoodsReceiptSerializer, PurchaseReturnSerializer,
)
from ..filters import PurchaseOrderFilter
from ..services import PurchaseService
from .base import PURCHASE_ACCESS


class PurchaseOrderViewSet(viewsets.ModelViewSet):
    queryset = PurchaseOrder.objects.select_related(
        'supplier', 'warehouse'
    ).prefetch_related('items__product', 'payments').all()
    serializer_class = PurchaseOrderSerializer
    filterset_class = PurchaseOrderFilter
    search_fields = ['po_number', 'supplier__company_name']
    permission_entity = 'purchases.orders'
    permission_labels = {'returns': 'Returns to supplier (see and make)', 'receive': 'Receive goods'}
    role_access = PURCHASE_ACCESS
    action_role_access = {
        'receive': ['purchase', 'warehouse'],
        'returns': ['purchase', 'warehouse', 'accountant'],
        'make_payment': ['purchase', 'accountant'],
        'receive_refund': ['purchase', 'accountant'],
    }

    def create(self, request, *args, **kwargs):
        serializer = PurchaseOrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        po = PurchaseService.create_order(
            supplier_id=data['supplier_id'],
            warehouse_id=data['warehouse_id'],
            items_data=data['items'],
            user=request.user,
            notes=data['notes'],
            expected_date=data.get('expected_date'),
        )
        return Response(PurchaseOrderSerializer(po).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        """Edit a draft PO. Sending `items` replaces all lines."""
        po = self.get_object()
        serializer = PurchaseOrderUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        items = data.pop('items', None)
        po = PurchaseService.update_order(po.id, items_data=items, **data)
        return Response(PurchaseOrderSerializer(po).data)

    def destroy(self, request, *args, **kwargs):
        po = self.get_object()
        if po.status != 'draft' or po.payments.exists():
            return Response({'error': 'Only unpaid draft POs can be deleted. Cancel it instead.'}, status=400)
        po.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        po = PurchaseService.approve(self.get_object().id, request.user)
        return Response(PurchaseOrderSerializer(po).data)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        po = PurchaseService.cancel(self.get_object().id, request.user)
        return Response(PurchaseOrderSerializer(po).data)

    @action(detail=True, methods=['post'])
    def receive(self, request, pk=None):
        """Receive all pending goods, or part: {"items": [{"item_id", "quantity"}]}."""
        serializer = ReceiveGoodsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        po, grn = PurchaseService.receive_goods(
            self.get_object().id, request.user,
            items=serializer.validated_data.get('items'),
            notes=serializer.validated_data['notes'],
        )
        data = PurchaseOrderSerializer(po).data
        data['receipt'] = GoodsReceiptSerializer(grn).data
        return Response(data)

    @action(detail=True, methods=['get'])
    def receipts(self, request, pk=None):
        po = self.get_object()
        return Response(GoodsReceiptSerializer(po.receipts.prefetch_related('items__product'), many=True).data)

    @action(detail=True, methods=['get', 'post'])
    def returns(self, request, pk=None):
        """GET: returns of this PO. POST: return goods {"items": [{"item_id", "quantity"}], "reason"}."""
        po = self.get_object()
        if request.method == 'GET':
            return Response(PurchaseReturnSerializer(po.returns.select_related('created_by').prefetch_related('items__product'), many=True).data)
        serializer = PurchaseReturnCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ret = PurchaseService.create_return(
            po.id, serializer.validated_data['items'], request.user,
            reason=serializer.validated_data['reason'],
        )
        return Response(PurchaseReturnSerializer(ret).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='make-payment')
    def make_payment(self, request, pk=None):
        serializer = PaymentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment = PurchaseService.make_payment(
            po_id=self.get_object().id, user=request.user, **serializer.validated_data,
        )
        return Response(PaymentSerializer(payment).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='receive-refund')
    def receive_refund(self, request, pk=None):
        serializer = PaymentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment = PurchaseService.receive_refund(
            po_id=self.get_object().id, user=request.user, **serializer.validated_data,
        )
        return Response(PaymentSerializer(payment).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'])
    def payments(self, request, pk=None):
        po = self.get_object()
        payments = po.payments.all()
        return Response(PaymentSerializer(payments, many=True).data)


class GoodsReceiptViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = GoodsReceipt.objects.select_related('purchase_order').prefetch_related('items__product')
    serializer_class = GoodsReceiptSerializer
    filterset_fields = ['purchase_order', 'warehouse']
    search_fields = ['grn_number', 'purchase_order__po_number']
    permission_entity = 'purchases.receipts'
    role_access = PURCHASE_ACCESS
