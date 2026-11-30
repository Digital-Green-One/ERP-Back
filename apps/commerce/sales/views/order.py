from django.db import transaction
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.finance.payments.models import Payment
from apps.finance.payments.serializers import PaymentCreateSerializer, PaymentSerializer
from ..filters import SalesOrderFilter
from ..models import SalesOrder
from ..serializers import (
    SalesOrderSerializer, SalesOrderCreateSerializer, SalesOrderUpdateSerializer, ShipSerializer,
    CancelSerializer, SalesReturnCreateSerializer, SalesReturnSerializer,
)
from ..services import SalesService


SALES_ACCESS = {'read': ['sales', 'accountant', 'collector', 'warehouse'], 'write': ['sales']}


class SalesOrderViewSet(viewsets.ModelViewSet):
    queryset = SalesOrder.objects.select_related(
        'customer', 'warehouse', 'created_by'
    ).prefetch_related('items__product', 'payments').all()
    serializer_class = SalesOrderSerializer
    filterset_class = SalesOrderFilter
    search_fields = ['order_number', 'customer__name', 'customer__phone']
    permission_entity = 'sales.orders'
    permission_labels = {'invoice': 'Print invoice', 'returns': 'Returns (see and make)', 'make_payment': 'Take payment'}
    role_access = SALES_ACCESS
    action_role_access = {
        'ship': ['sales', 'warehouse'],
        'deliver': ['sales', 'warehouse'],
        'make_payment': ['sales', 'accountant'],
        'returns': ['sales', 'accountant', 'warehouse'],
        'invoice': ['sales', 'accountant', 'collector', 'warehouse'],
    }

    def create(self, request, *args, **kwargs):
        serializer = SalesOrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            order = self._create_with_payment(request, data)
        return Response(SalesOrderSerializer(order).data, status=status.HTTP_201_CREATED)

    @staticmethod
    def _create_with_payment(request, data):
        """Create the order and, if the customer pays now, record that payment — all or nothing."""
        order = SalesService.create_order(
            customer_id=data.get('customer_id'),
            customer_data=data.get('customer'),
            warehouse_id=data['warehouse_id'],
            items_data=data['items'],
            user=request.user,
            discount=data['discount'],
            notes=data['notes'],
            shipping_address=data['shipping_address'],
        )
        payment = data.get('payment')
        if payment:
            # rejects more than the order total, like any other payment
            SalesService.make_payment(order_id=order.id, user=request.user, **payment)
            order.refresh_from_db()
        return order

    def update(self, request, *args, **kwargs):
        """Edit a draft order. Sending `items` replaces all lines."""
        order = self.get_object()
        serializer = SalesOrderUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        order = SalesService.update_order(
            order.id, items_data=data.pop('items', None), discount=data.pop('discount', None), **data
        )
        return Response(SalesOrderSerializer(order).data)

    def destroy(self, request, *args, **kwargs):
        order = self.get_object()
        if order.status != 'draft' or order.payments.exists():
            return Response({'error': 'Only unpaid draft orders can be deleted. Cancel it instead.'}, status=400)
        order.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'])
    def confirm(self, request, pk=None):
        order = SalesService.confirm_order(self.get_object().id, request.user)
        return Response(SalesOrderSerializer(order).data)

    @action(detail=True, methods=['post'])
    def ship(self, request, pk=None):
        serializer = ShipSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = SalesService.ship_order(self.get_object().id, **serializer.validated_data)
        return Response(SalesOrderSerializer(order).data)

    @action(detail=True, methods=['post'])
    def deliver(self, request, pk=None):
        order = SalesService.deliver_order(self.get_object().id)
        return Response(SalesOrderSerializer(order).data)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        serializer = CancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = SalesService.cancel_order(self.get_object().id, request.user, serializer.validated_data['reason'])
        return Response(SalesOrderSerializer(order).data)

    @action(detail=True, methods=['post'], url_path='make-payment')
    def make_payment(self, request, pk=None):
        serializer = PaymentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment = SalesService.make_payment(
            order_id=self.get_object().id, user=request.user, **serializer.validated_data,
        )
        return Response(PaymentSerializer(payment).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'])
    def payments(self, request, pk=None):
        order = self.get_object()
        payments = Payment.objects.filter(sales_order=order)
        return Response(PaymentSerializer(payments, many=True).data)

    @action(detail=True, methods=['get', 'post'])
    def returns(self, request, pk=None):
        """GET: returns of this order. POST: return goods / refund."""
        order = self.get_object()
        if request.method == 'GET':
            return Response(SalesReturnSerializer(order.returns.select_related('created_by').prefetch_related('items__product'), many=True).data)
        serializer = SalesReturnCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ret = SalesService.create_return(order.id, request.user, **serializer.validated_data)
        return Response(SalesReturnSerializer(ret).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'])
    def invoice(self, request, pk=None):
        return Response(SalesService.build_invoice(self.get_object()))
