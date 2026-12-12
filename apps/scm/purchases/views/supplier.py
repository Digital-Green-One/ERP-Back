from django.db.models import Sum
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.identity.serializers import PortalLoginSerializer
from apps.core.identity.services import create_portal_login, set_portal_login_active
from apps.finance.payments.models import Payment
from apps.finance.payments.serializers import PaymentSerializer
from ..models import Supplier
from ..serializers import SupplierSerializer, with_supplier_totals
from .base import PURCHASE_ACCESS


class SupplierViewSet(viewsets.ModelViewSet):
    queryset = Supplier.objects.select_related('user').all()
    serializer_class = SupplierSerializer
    filterset_fields = ['is_active']
    search_fields = ['supplier_code', 'company_name', 'contact_person', 'phone']
    permission_entity = 'purchases.suppliers'
    role_access = PURCHASE_ACCESS
    action_role_access = {'create_login': ['purchase'], 'disable_login': ['purchase'], 'enable_login': ['purchase']}

    def get_queryset(self):
        qs = with_supplier_totals(super().get_queryset())
        if self.action == 'list' and 'is_active' not in self.request.query_params:
            qs = qs.filter(is_active=True)
        return qs.order_by('-created_at')

    def perform_destroy(self, instance):
        # Suppliers are referenced by purchase orders and payments: deactivate instead of delete
        instance.is_active = False
        instance.save(update_fields=['is_active', 'updated_at'])

    @action(detail=True, methods=['post'], url_path='create-login')
    def create_login(self, request, pk=None):
        """Give this supplier a vendor-portal login."""
        supplier = self.get_object()
        serializer = PortalLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data.get('email') or supplier.email
        if not email:
            raise ValueError('An email is required to create a login.')
        create_portal_login(
            supplier, 'vendor', email, serializer.validated_data['password'],
            first_name=supplier.contact_person or supplier.company_name, phone=supplier.phone,
        )
        return Response(SupplierSerializer(supplier).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='disable-login')
    def disable_login(self, request, pk=None):
        set_portal_login_active(self.get_object(), False)
        return Response({'status': 'login disabled'})

    @action(detail=True, methods=['post'], url_path='enable-login')
    def enable_login(self, request, pk=None):
        set_portal_login_active(self.get_object(), True)
        return Response({'status': 'login enabled'})

    @action(detail=True, methods=['get'])
    def statement(self, request, pk=None):
        """What we ordered from, returned to and paid this supplier."""
        supplier = self.get_object()
        return Response(supplier_statement(supplier))


def supplier_statement(supplier):
    orders = supplier.purchase_orders.exclude(status__in=['draft', 'cancelled'])
    totals = orders.aggregate(
        total=Sum('total_amount'), returns=Sum('return_amount'),
        paid=Sum('amount_paid'), balance=Sum('balance'),
    )
    payments = Payment.objects.filter(purchase_order__supplier=supplier).order_by('-created_at')[:50]
    return {
        'supplier_id': str(supplier.id),
        'supplier': supplier.company_name,
        'total_purchased': totals['total'] or 0,
        'total_returned': totals['returns'] or 0,
        'total_paid': totals['paid'] or 0,
        'balance_payable': totals['balance'] or 0,
        'open_orders': orders.exclude(status='received').count(),
        'recent_payments': PaymentSerializer(payments, many=True).data,
    }
