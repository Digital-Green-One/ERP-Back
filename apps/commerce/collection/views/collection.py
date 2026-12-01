from django.db.models import Count, Q, F
from django.http import Http404
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.commerce.sales.models import Customer
from ..serializers import CollectionCreateSerializer
from ..services import CollectionService


class CollectionViewSet(viewsets.GenericViewSet):
    """
    Due collections. A collection is the payments that share one COL number (see services/collection.py), so
    it is listed and read here but has no table, and (like any payment) cannot be edited or deleted.
    """
    lookup_field = 'pk'
    lookup_value_regex = '[^/]+'                       # the collection number, e.g. COL-0001
    permission_entity = 'collection.collections'
    permission_labels = {'customer_dues': 'See customer dues'}
    role_access = {'read': ['collector', 'accountant', 'sales'], 'write': ['collector', 'accountant', 'sales']}
    action_role_access = {'customer_dues': ['collector', 'accountant', 'sales']}

    def get_queryset(self):
        return CollectionService.payments()

    def list(self, request):
        rows = CollectionService.grouped(CollectionService.filtered(request.query_params))
        page = self.paginate_queryset(rows)
        return self.get_paginated_response(CollectionService.present(page))

    def retrieve(self, request, pk=None):
        collection = CollectionService.get(pk)
        if collection is None:
            raise Http404
        return Response(collection)

    def create(self, request):
        serializer = CollectionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            number = CollectionService.record_collection(
                customer_id=data['customer_id'],
                amount=data['amount'],
                method=data['method'],
                collector=request.user,
                sales_order_id=data.get('sales_order_id'),
                reference=data['reference'],
                notes=data['notes'],
            )
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(CollectionService.get(number), status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['get'], url_path='due-orders')
    def due_orders(self, request):
        """
        ?customer=<id>: what this customer owes, order by order (oldest first) with the products on each.
        Listed newest first; a collection without a chosen order still pays the OLDEST first.
        """
        customer = Customer.objects.get(id=request.query_params.get('customer'))
        orders = list(CollectionService.due_orders(customer).prefetch_related('items__product'))[::-1]
        return Response({
            'customer': {
                'id': customer.id, 'customer_code': customer.customer_code, 'name': customer.name,
                'phone': customer.phone, 'credit_limit': customer.credit_limit,
                'total_due': sum((o.balance for o in orders), 0),
            },
            'orders': [{
                'id': o.id, 'order_number': o.order_number, 'created_at': o.created_at, 'channel': o.channel,
                'status': o.status, 'total_amount': o.total_amount, 'returned_amount': o.returned_amount,
                'amount_paid': o.amount_paid, 'balance': o.balance,
                'items': [{
                    'product_name': i.product.name, 'sku': i.product.sku, 'sale_unit': i.sale_unit,
                    'sale_quantity': i.sale_quantity, 'quantity': i.quantity,
                    'returned_quantity': i.returned_quantity, 'total': i.total,
                } for i in o.items.all()],
            } for o in orders],
        })

    @action(detail=False, methods=['get'], url_path='customer-dues')
    def customer_dues(self, request):
        """Every customer with an outstanding balance (from the customer ledger), the biggest first."""
        customers = Customer.objects.filter(ledger_balance__gt=0)
        if request.query_params.get('type'):
            customers = customers.filter(type=request.query_params['type'])
        customers = customers.annotate(
            total_due=F('ledger_balance'),
            open_orders=Count(
                'sales_orders',
                filter=Q(sales_orders__balance__gt=0) & ~Q(sales_orders__status__in=['draft', 'cancelled']),
            ),
        ).values(
            'id', 'customer_code', 'name', 'phone', 'type', 'credit_limit', 'open_orders', 'total_due',
        ).order_by('-total_due')

        return Response(list(customers))

    @action(detail=False, methods=['get'], url_path='today-summary')
    def today_summary(self, request):
        """Today's collection summary."""
        return Response(CollectionService.today_summary())
