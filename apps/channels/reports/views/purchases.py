from django.db.models import Sum, Count
from django.db.models.functions import TruncDate
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.scm.purchases.models import PurchaseOrder, PurchaseOrderItem
from .base import date_range


class PurchaseReportView(APIView):
    """?date_from=&date_to=&group_by=day|supplier|product"""
    permission_entity = 'reports.purchases'
    role_access = {'read': ['accountant', 'purchase']}

    def get(self, request):
        date_from, date_to = date_range(request)
        pos = PurchaseOrder.objects.exclude(status__in=['draft', 'cancelled']).filter(
            created_at__date__gte=date_from, created_at__date__lte=date_to,
        )
        totals = dict(orders=Count('id'), total=Sum('total_amount'), returns=Sum('return_amount'),
                      paid=Sum('amount_paid'), balance=Sum('balance'))
        group_by = request.query_params.get('group_by', 'supplier')
        if group_by == 'product':
            rows = PurchaseOrderItem.objects.filter(purchase_order__in=pos).values(
                'product_id', 'product__sku', 'product__name'
            ).annotate(ordered=Sum('quantity'), received=Sum('received_quantity'),
                       returned=Sum('returned_quantity'), value=Sum('total')).order_by('-value')
        elif group_by == 'day':
            rows = pos.annotate(day=TruncDate('created_at')).values('day').annotate(**totals).order_by('-day')
        else:
            rows = pos.values('supplier_id', 'supplier__company_name').annotate(**totals).order_by('-total')
        return Response({'from': date_from, 'to': date_to, 'group_by': group_by,
                         'totals': pos.aggregate(**totals), 'rows': list(rows)})
