from django.db.models import Sum, Count, F, DecimalField, ExpressionWrapper
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.notifications.models import Notification
from apps.scm.manufacturing.models import ProductionScan, ProductionMismatch
from apps.scm.products.models import Inventory, LowStockAlert
from apps.scm.purchases.models import PurchaseOrder
from apps.commerce.sales.models import SalesOrder, Customer
from .base import OPEN_SALES, SALES_TOTALS, ZERO


class DashboardView(APIView):
    """One call for the home screen."""
    permission_entity = 'reports.dashboard'
    role_access = {'read': ['accountant', 'sales', 'warehouse', 'supervisor']}

    def get(self, request):
        today = timezone.localdate()
        month_start = today.replace(day=1)
        open_sales = SalesOrder.objects.filter(OPEN_SALES)
        stock_value = Inventory.objects.aggregate(
            v=Sum(ExpressionWrapper(F('quantity') * F('product__cost_price'), output_field=DecimalField()))
        )['v'] or ZERO
        return Response({
            'today': open_sales.filter(created_at__date=today).aggregate(**SALES_TOTALS),
            'this_month': open_sales.filter(created_at__date__gte=month_start).aggregate(**SALES_TOTALS),
            'all_time': open_sales.aggregate(**SALES_TOTALS),
            'receivables': Customer.objects.filter(ledger_balance__gt=0).aggregate(total=Sum('ledger_balance'), customers=Count('id')),
            'payables': PurchaseOrder.objects.exclude(status__in=['draft', 'cancelled']).filter(balance__gt=0)
                        .aggregate(total=Sum('balance'), orders=Count('id')),
            'stock_value': round(stock_value, 2),
            'low_stock_alerts': LowStockAlert.objects.filter(is_resolved=False).count(),
            'purchase_orders_to_receive': PurchaseOrder.objects.filter(status__in=['ordered', 'partially_received']).count(),
            'sales_orders_to_confirm': SalesOrder.objects.filter(status='draft').count(),
            'production_today': ProductionScan.objects.filter(created_at__date=today).aggregate(total=Sum('quantity'))['total'] or 0,
            'open_production_mismatches': ProductionMismatch.objects.filter(is_resolved=False).count(),
            'my_unread_notifications': Notification.objects.filter(recipient=request.user, is_read=False).count(),
        })
