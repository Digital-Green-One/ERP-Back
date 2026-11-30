from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.scm.products.models import Inventory
from apps.scm.products.stock_ledger import monthly_stock_ledger, close_stock_month
from .base import ZERO


class StockValuationView(APIView):
    """Stock on hand × weighted average cost. ?warehouse="""
    permission_entity = 'reports.stock_valuation'
    role_access = {'read': ['accountant', 'warehouse']}

    def get(self, request):
        inv = Inventory.objects.filter(quantity__gt=0).select_related('product', 'warehouse')
        if request.query_params.get('warehouse'):
            inv = inv.filter(warehouse_id=request.query_params['warehouse'])
        rows, total = [], ZERO
        for i in inv.order_by('warehouse__code', 'product__sku'):
            value = round(i.quantity * i.product.cost_price, 2)
            total += value
            rows.append({
                'product_id': str(i.product_id), 'warehouse_id': str(i.warehouse_id),
                'warehouse': i.warehouse.code, 'sku': i.product.sku, 'product': i.product.name,
                'type': i.product.type, 'quantity': i.quantity, 'average_cost': i.product.cost_price,
                'value': value, 'retail_value': round(i.quantity * i.product.retail_price, 2),
            })
        return Response({'total_value': total, 'rows': rows})


class StockLedgerReportView(APIView):
    """
    Monthly stock reconciliation: ?month=2026-09&warehouse=&product=
    POST {"month": "2026-09"} saves it as the month-end closing.
    """
    permission_entity = 'reports.stock_ledger'
    permission_actions = {'POST': 'close_month'}
    permission_labels = {'close_month': 'Close the stock month'}
    role_access = {'read': ['accountant', 'warehouse'], 'write': ['accountant', 'warehouse']}

    def get(self, request):
        month = request.query_params.get('month') or timezone.localdate().strftime('%Y-%m')
        return Response(monthly_stock_ledger(
            month, request.query_params.get('warehouse'), request.query_params.get('product'),
        ))

    def post(self, request):
        month = request.data.get('month')
        if not month:
            return Response({'error': 'month (YYYY-MM) is required'}, status=400)
        data = close_stock_month(month, request.user)
        return Response({'month': data['month'], 'rows_saved': len(data['rows'])}, status=201)
