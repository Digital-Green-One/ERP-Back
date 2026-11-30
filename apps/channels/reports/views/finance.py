from django.db.models import Sum
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.commerce.collection.models import DailyClosing
from apps.scm.purchases.models import PurchaseOrder
from apps.commerce.sales.models import SalesOrder, SalesReturn
from .base import OPEN_SALES, REPORT_ACCESS, sales_in_range, SALES_TOTALS, ZERO


class ProfitLossView(APIView):
    """Revenue, cost of goods sold (weighted average cost), gross profit, expenses, net profit."""
    permission_entity = 'reports.profit_loss'
    role_access = REPORT_ACCESS

    def get(self, request):
        orders, date_from, date_to = sales_in_range(request)
        t = orders.aggregate(**SALES_TOTALS)
        cost = t['cost'] or ZERO
        gross_profit = t['profit'] or ZERO
        expenses = DailyClosing.objects.filter(date__gte=date_from, date__lte=date_to).aggregate(
            total=Sum('total_expenses'))['total'] or ZERO
        net_revenue = gross_profit + cost
        returns = SalesReturn.objects.filter(
            created_at__date__gte=date_from, created_at__date__lte=date_to
        ).aggregate(total=Sum('total_amount'))['total'] or ZERO
        return Response({
            'from': date_from, 'to': date_to,
            'orders': t['orders'],
            'net_revenue_excl_tax': net_revenue,
            'discounts_given': t['discount'] or ZERO,
            'tax_collected': t['tax'] or ZERO,
            'returns_value': returns,
            'cost_of_goods_sold': cost,
            'gross_profit': gross_profit,
            'gross_margin_pct': round(gross_profit / net_revenue * 100, 2) if net_revenue else 0,
            'expenses': expenses,
            'net_profit': gross_profit - expenses,
        })


def aging_bucket(days):
    if days <= 30:
        return '0_30'
    if days <= 60:
        return '31_60'
    if days <= 90:
        return '61_90'
    return '90_plus'


class ReceivablesView(APIView):
    """Customer dues with aging (days since the order)."""
    permission_entity = 'reports.receivables'
    role_access = {'read': ['accountant', 'collector', 'sales']}

    def get(self, request):
        today = timezone.localdate()
        customers = {}
        orders = SalesOrder.objects.filter(OPEN_SALES, balance__gt=0).select_related('customer')
        for o in orders:
            c = customers.setdefault(o.customer_id, {
                'customer_id': str(o.customer_id), 'code': o.customer.customer_code, 'name': o.customer.name,
                'phone': o.customer.phone, 'credit_limit': o.customer.credit_limit,
                'ledger_balance': o.customer.ledger_balance,
                '0_30': ZERO, '31_60': ZERO, '61_90': ZERO, '90_plus': ZERO, 'total': ZERO,
            })
            bucket = aging_bucket((today - timezone.localtime(o.created_at).date()).days)
            c[bucket] += o.balance
            c['total'] += o.balance
        rows = sorted(customers.values(), key=lambda r: r['total'], reverse=True)
        totals = {k: sum((r[k] for r in rows), ZERO) for k in ('0_30', '31_60', '61_90', '90_plus', 'total')}
        return Response({'totals': totals, 'rows': rows})


class PayablesView(APIView):
    """What we owe suppliers, with aging."""
    permission_entity = 'reports.payables'
    role_access = {'read': ['accountant', 'purchase']}

    def get(self, request):
        today = timezone.localdate()
        suppliers = {}
        pos = PurchaseOrder.objects.exclude(status__in=['draft', 'cancelled']).filter(balance__gt=0).select_related('supplier')
        for po in pos:
            s = suppliers.setdefault(po.supplier_id, {
                'supplier_id': str(po.supplier_id), 'code': po.supplier.supplier_code, 'name': po.supplier.company_name,
                '0_30': ZERO, '31_60': ZERO, '61_90': ZERO, '90_plus': ZERO, 'total': ZERO,
            })
            bucket = aging_bucket((today - timezone.localtime(po.created_at).date()).days)
            s[bucket] += po.balance
            s['total'] += po.balance
        rows = sorted(suppliers.values(), key=lambda r: r['total'], reverse=True)
        totals = {k: sum((r[k] for r in rows), ZERO) for k in ('0_30', '31_60', '61_90', '90_plus', 'total')}
        return Response({'totals': totals, 'rows': rows})
