from django.db.models import Sum
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.identity.serializers import PortalLoginSerializer
from apps.core.identity.services import create_portal_login, set_portal_login_active
from ..filters import CustomerLedgerFilter
from ..models import Customer, CustomerLedger
from ..serializers import CustomerSerializer, CustomerLedgerSerializer
from ..services import CustomerService


class CustomerViewSet(viewsets.ModelViewSet):
    queryset = Customer.objects.select_related('user').all()
    serializer_class = CustomerSerializer
    filterset_fields = ['type', 'is_active', 'auto_created']
    search_fields = ['customer_code', 'name', 'phone', 'phone_normalized', 'email']
    permission_entity = 'sales.customers'
    role_access = {'read': ['sales', 'accountant', 'collector'], 'write': ['sales']}

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == 'list' and 'is_active' not in self.request.query_params:
            qs = qs.filter(is_active=True)
        return qs

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=['is_active', 'updated_at'])

    @action(detail=False, methods=['get'])
    def lookup(self, request):
        """Is this buyer already a customer? ?phone=01712345678 or ?email=... → customer, or found=false."""
        customer = CustomerService.find(request.query_params.get('phone', ''), request.query_params.get('email', ''))
        if customer is None:
            return Response({'found': False})
        return Response({'found': True, 'customer': CustomerSerializer(customer).data})

    @action(detail=True, methods=['post'], url_path='create-login')
    def create_login(self, request, pk=None):
        """Give this customer a customer-portal login."""
        customer = self.get_object()
        serializer = PortalLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data.get('email') or customer.email
        if not email:
            raise ValueError('An email is required to create a login.')
        create_portal_login(
            customer, 'customer', email, serializer.validated_data['password'],
            first_name=customer.name, phone=customer.phone,
        )
        return Response(CustomerSerializer(customer).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='disable-login')
    def disable_login(self, request, pk=None):
        set_portal_login_active(self.get_object(), False)
        return Response({'status': 'login disabled'})

    @action(detail=True, methods=['post'], url_path='enable-login')
    def enable_login(self, request, pk=None):
        set_portal_login_active(self.get_object(), True)
        return Response({'status': 'login enabled'})

    @action(detail=True, methods=['get'])
    def ledger(self, request, pk=None):
        """Customer ledger: every due and collection with running balance."""
        customer = self.get_object()
        entries = CustomerLedgerFilter(
            request.query_params, queryset=customer.ledger_entries.select_related('sales_order')
        ).qs
        page = self.paginate_queryset(entries)
        return self.get_paginated_response(CustomerLedgerSerializer(page, many=True).data)

    @action(detail=True, methods=['get'])
    def statement(self, request, pk=None):
        return Response(customer_statement(self.get_object()))


def customer_statement(customer):
    orders = customer.sales_orders.exclude(status__in=['draft', 'cancelled'])
    totals = orders.aggregate(
        total=Sum('total_amount'), returned=Sum('returned_amount'), paid=Sum('amount_paid'),
    )
    open_orders = orders.filter(balance__gt=0).order_by('-created_at')
    return {
        'customer_id': str(customer.id),
        'customer_code': customer.customer_code,
        'name': customer.name,
        'phone': customer.phone,
        'type': customer.type,
        'credit_limit': customer.credit_limit,
        'current_due': customer.ledger_balance,
        'available_credit': (customer.credit_limit - customer.ledger_balance) if customer.credit_limit > 0 else None,
        'total_purchased': totals['total'] or 0,
        'total_returned': totals['returned'] or 0,
        'total_paid': totals['paid'] or 0,
        'unpaid_orders': [
            {'id': str(o.id), 'order_number': o.order_number, 'date': o.created_at,
             'total': o.total_amount, 'paid': o.amount_paid, 'balance': o.balance}
            for o in open_orders
        ],
    }


class CustomerLedgerViewSet(viewsets.ReadOnlyModelViewSet):
    """customer_ledgers for all customers."""
    queryset = CustomerLedger.objects.select_related('customer', 'sales_order', 'created_by').all()
    serializer_class = CustomerLedgerSerializer
    filterset_class = CustomerLedgerFilter
    search_fields = ['customer__name', 'customer__customer_code', 'reference']
    permission_entity = 'sales.customer_ledger'
    role_access = {'read': ['sales', 'accountant', 'collector']}
