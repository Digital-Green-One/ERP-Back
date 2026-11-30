from django.db.models import Sum, Count
from rest_framework import viewsets, mixins, status
from rest_framework.decorators import action
from rest_framework.response import Response
from django.utils import timezone

from apps.commerce.sales.models import Customer
from ..models import DailyCollection
from ..serializers import DailyCollectionSerializer, CollectionCreateSerializer
from ..services import CollectionService


class DailyCollectionViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Due collections. They create payments, so they cannot be edited or deleted."""
    queryset = DailyCollection.objects.select_related(
        'customer', 'sales_order', 'collector'
    ).all()
    serializer_class = DailyCollectionSerializer
    filterset_fields = ['customer', 'method', 'date', 'collector', 'source']
    search_fields = ['collection_number', 'customer__name', 'customer__phone']
    permission_entity = 'collection.collections'
    role_access = {'read': ['collector', 'accountant', 'sales'], 'write': ['collector', 'accountant', 'sales']}

    def get_queryset(self):
        qs = super().get_queryset()
        # Filter by today if requested
        today = self.request.query_params.get('today')
        if today == 'true':
            qs = qs.filter(date=timezone.localdate())
        return qs

    def create(self, request, *args, **kwargs):
        serializer = CollectionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            collection = CollectionService.record_collection(
                customer_id=data['customer_id'],
                amount=data['amount'],
                method=data['method'],
                collector=request.user,
                sales_order_id=data.get('sales_order_id'),
                reference=data['reference'],
                notes=data['notes'],
                source=data['source'],
            )
        except ValueError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            DailyCollectionSerializer(collection).data,
            status=status.HTTP_201_CREATED,
        )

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

    @action(detail=False, methods=['get'], url_path='today-summary')
    def today_summary(self, request):
        """Today's collection summary."""
        today = timezone.localdate()
        todays = DailyCollection.objects.filter(date=today)
        summary = todays.aggregate(
            total_amount=Sum('amount'),
            total_entries=Count('id'),
        )
        by_method = todays.values('method').annotate(total=Sum('amount'), count=Count('id'))
        by_collector = todays.values('collector_id', 'collector__first_name').annotate(
            total=Sum('amount'), count=Count('id')
        )

        return Response({
            'summary': summary,
            'by_method': list(by_method),
            'by_collector': list(by_collector),
        })
