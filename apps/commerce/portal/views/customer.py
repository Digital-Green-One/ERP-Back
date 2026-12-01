from rest_framework import generics, viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.finance.payments.models import Payment
from apps.finance.payments.serializers import PaymentSerializer
from apps.scm.products.models import Product
from apps.commerce.sales.serializers import (
    SalesOrderSerializer, CustomerLedgerSerializer, SalesReturnSerializer,
)
from apps.commerce.sales.services import SalesService
from apps.commerce.sales.views import customer_statement
from apps.scm.warehouse.models import Warehouse
from apps.core.system.permissions import feature_required
from common.permissions import IsCustomer
from ..serializers import (
    CustomerPortalProfileSerializer, CatalogProductSerializer, PortalOrderCreateSerializer,
)


CUSTOMER = [IsAuthenticated, IsCustomer, feature_required('portal.customer_portal')]


def hide_costs(data):
    """Customers must never see our cost or profit."""
    rows = data if isinstance(data, list) else [data]
    for order in rows:
        for key in ('total_cost', 'profit', 'margin_pct'):
            order.pop(key, None)
        for item in order.get('items', []):
            for key in ('cost_price', 'line_cost', 'line_profit'):
                item.pop(key, None)
    return data


class CustomerProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = CustomerPortalProfileSerializer
    permission_classes = CUSTOMER
    http_method_names = ['get', 'patch']

    def get_object(self):
        return self.request.user.customer_profile


class CustomerStatementView(APIView):
    """My due, credit limit and unpaid orders."""
    permission_classes = CUSTOMER

    def get(self, request):
        return Response(customer_statement(request.user.customer_profile))


class CustomerLedgerView(generics.ListAPIView):
    serializer_class = CustomerLedgerSerializer
    permission_classes = CUSTOMER

    def get_queryset(self):
        return self.request.user.customer_profile.ledger_entries.select_related('sales_order', 'customer')


class CustomerPaymentsView(generics.ListAPIView):
    serializer_class = PaymentSerializer
    permission_classes = CUSTOMER

    def get_queryset(self):
        return Payment.objects.filter(sales_order__customer=self.request.user.customer_profile)


class CustomerWarehousesView(APIView):
    """Shops / warehouses a customer can order from."""
    permission_classes = CUSTOMER

    def get(self, request):
        return Response(list(Warehouse.objects.filter(is_active=True).values('id', 'code', 'name', 'address')))


class CustomerCatalogView(generics.ListAPIView):
    """Products with MY price (retail / wholesale tier). ?search=&warehouse_id=&category="""
    serializer_class = CatalogProductSerializer
    permission_classes = CUSTOMER
    search_fields = ['name', 'sku']
    filterset_fields = ['category']

    def get_queryset(self):
        return Product.objects.filter(is_active=True, type='finished').prefetch_related('inventory_records').order_by('-created_at')

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['customer'] = self.request.user.customer_profile
        context['warehouse_id'] = self.request.query_params.get('warehouse_id')
        return context


class CustomerOrderViewSet(viewsets.ReadOnlyModelViewSet):
    """My orders. POST places a new order (draft until the shop confirms it)."""
    serializer_class = SalesOrderSerializer
    permission_classes = CUSTOMER
    filterset_fields = ['status', 'payment_status']
    search_fields = ['order_number']

    def get_queryset(self):
        return self.request.user.customer_profile.sales_orders.select_related(
            'customer', 'warehouse'
        ).prefetch_related('items__product')

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        hide_costs(response.data.get('results', response.data) if isinstance(response.data, dict) else response.data)
        return response

    def retrieve(self, request, *args, **kwargs):
        return Response(hide_costs(self.get_serializer(self.get_object()).data))

    def create(self, request):
        serializer = PortalOrderCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if not Warehouse.objects.filter(id=data['warehouse_id'], is_active=True).exists():
            raise ValueError('Unknown warehouse.')
        order = SalesService.create_order(
            customer_id=request.user.customer_profile.id,
            warehouse_id=data['warehouse_id'],
            items_data=data['items'],
            user=request.user,
            notes=data['notes'],
            shipping_address=data['shipping_address'],
            channel='portal',
            allow_price_override=False,   # customers always get the list price
        )
        return Response(hide_costs(SalesOrderSerializer(order).data), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        order = self.get_object()
        if order.status != 'draft':
            return Response({'error': 'Only orders not yet confirmed can be cancelled. Please contact the shop.'}, status=400)
        order = SalesService.cancel_order(order.id, request.user, 'Cancelled by customer')
        return Response(hide_costs(SalesOrderSerializer(order).data))

    @action(detail=True, methods=['get'])
    def invoice(self, request, pk=None):
        return Response(SalesService.build_invoice(self.get_object()))

    @action(detail=True, methods=['get'])
    def returns(self, request, pk=None):
        order = self.get_object()
        data = SalesReturnSerializer(order.returns.prefetch_related('items__product'), many=True).data
        for row in data:
            row.pop('total_cost', None)
            row.pop('created_by_name', None)  # staff names are not for customers
            for item in row.get('items', []):
                item.pop('cost', None)
        return Response(data)
