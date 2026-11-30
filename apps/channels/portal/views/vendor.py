from django.utils import timezone
from rest_framework import generics, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.finance.payments.models import Payment
from apps.finance.payments.serializers import PaymentSerializer
from apps.scm.purchases.serializers import (
    PurchaseOrderSerializer, GoodsReceiptSerializer, PurchaseReturnSerializer,
)
from apps.scm.purchases.views import supplier_statement
from apps.core.system.permissions import feature_required
from common.permissions import IsVendor
from ..serializers import VendorPortalProfileSerializer, AcknowledgeSerializer


VENDOR = [IsAuthenticated, IsVendor, feature_required('portal.vendor_portal')]


class VendorProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = VendorPortalProfileSerializer
    permission_classes = VENDOR
    http_method_names = ['get', 'patch']

    def get_object(self):
        return self.request.user.vendor_profile


class VendorStatementView(APIView):
    """What I supplied, what was returned, what I've been paid, what is still payable."""
    permission_classes = VENDOR

    def get(self, request):
        return Response(supplier_statement(request.user.vendor_profile))


class VendorPurchaseOrderViewSet(viewsets.ReadOnlyModelViewSet):
    """Purchase orders sent to me (drafts are internal and hidden)."""
    serializer_class = PurchaseOrderSerializer
    permission_classes = VENDOR
    filterset_fields = ['status', 'payment_status']
    search_fields = ['po_number']

    def get_queryset(self):
        return self.request.user.vendor_profile.purchase_orders.exclude(status='draft').select_related(
            'supplier', 'warehouse'
        ).prefetch_related('items__product')

    @action(detail=True, methods=['post'])
    def acknowledge(self, request, pk=None):
        """Vendor confirms they received the PO (optionally with a note, e.g. delivery date)."""
        po = self.get_object()
        serializer = AcknowledgeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        po.vendor_acknowledged_at = timezone.now()
        po.vendor_note = serializer.validated_data['note']
        po.save(update_fields=['vendor_acknowledged_at', 'vendor_note', 'updated_at'])
        return Response(PurchaseOrderSerializer(po).data)

    @action(detail=True, methods=['get'])
    def receipts(self, request, pk=None):
        po = self.get_object()
        return Response(GoodsReceiptSerializer(po.receipts.prefetch_related('items__product'), many=True).data)

    @action(detail=True, methods=['get'])
    def returns(self, request, pk=None):
        po = self.get_object()
        data = PurchaseReturnSerializer(po.returns.prefetch_related('items__product'), many=True).data
        for row in data:
            row.pop('created_by_name', None)  # staff names are not for vendors
        return Response(data)


class VendorPaymentsView(generics.ListAPIView):
    serializer_class = PaymentSerializer
    permission_classes = VENDOR

    def get_queryset(self):
        return Payment.objects.filter(purchase_order__supplier=self.request.user.vendor_profile)
