from django.db.models import Count, Q, F
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.commerce.sales.models import Customer
from ..models import DailyClosing
from ..serializers import DailyClosingSerializer, CloseDaySerializer
from ..services import DailyClosingService


class DailyClosingViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = DailyClosing.objects.select_related(
        'warehouse', 'closed_by'
    ).all()
    serializer_class = DailyClosingSerializer
    filterset_fields = ['warehouse', 'date']
    ordering_fields = ['date']
    permission_entity = 'collection.closings'
    permission_labels = {'customer_dues': 'See customer dues', 'close_day': 'Close the day'}
    role_access = {'read': ['accountant', 'sales'], 'write': ['accountant']}
    action_role_access = {'customer_dues': ['collector', 'accountant', 'sales']}

    @action(detail=False, methods=['post'], url_path='close-day')
    def close_day(self, request):
        """Generate daily closing report."""
        serializer = CloseDaySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        closing = DailyClosingService.close_day(
            date=data['date'],
            warehouse_id=data['warehouse_id'],
            cash_in_drawer=data['cash_in_drawer'],
            bank_deposits=data['bank_deposits'],
            total_expenses=data['total_expenses'],
            notes=data['notes'],
            user=request.user,
        )
        return Response(DailyClosingSerializer(closing).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['get'], url_path='customer-dues')
    def customer_dues(self, request):
        """List all customers with outstanding balances (from the customer ledger)."""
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
