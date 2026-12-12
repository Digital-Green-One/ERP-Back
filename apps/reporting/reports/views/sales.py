from django.db.models import Sum, Count, Q
from django.db.models.functions import TruncDate
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.commerce.sales.models import SalesOrderItem
from apps.core.organizations.models import Membership
from common.tenancy import current_organization_id
from .base import REPORT_ACCESS, sales_in_range, SALES_TOTALS


def with_role_names(rows):
    """Add each seller's role in this organization (roles live on the membership, not the user)."""
    rows = list(rows)
    roles = dict(Membership.objects.filter(
        organization_id=current_organization_id(), user_id__in=[r['created_by_id'] for r in rows],
    ).values_list('user_id', 'role__name'))
    for row in rows:
        row['created_by__role__name'] = roles.get(row['created_by_id'])
    return rows


class SalesReportView(APIView):
    """?date_from=&date_to=&warehouse=&channel=&group_by=day|product|customer|channel|staff"""
    permission_entity = 'reports.sales'
    role_access = REPORT_ACCESS

    def get(self, request):
        orders, date_from, date_to = sales_in_range(request)
        group_by = request.query_params.get('group_by', 'day')
        if group_by == 'product':
            rows = SalesOrderItem.objects.filter(sales_order__in=orders).values(
                'product_id', 'product__sku', 'product__name'
            ).annotate(
                pieces=Sum('quantity'), returned=Sum('returned_quantity'),
                revenue=Sum('total'), cost=Sum('line_cost'), profit=Sum('line_profit'),
            ).order_by('-revenue')
        elif group_by == 'customer':
            rows = orders.values('customer_id', 'customer__name', 'customer__type').annotate(**SALES_TOTALS).order_by('-revenue')
        elif group_by == 'channel':
            rows = orders.values('channel').annotate(**SALES_TOTALS).order_by('channel')
        elif group_by == 'staff':
            # each staff member: everything they sold
            rows = orders.values(
                'created_by_id', 'created_by__first_name', 'created_by__last_name', 'created_by__email',
            ).annotate(
                **SALES_TOTALS,
            ).order_by('-revenue')
            rows = with_role_names(rows)
        else:
            rows = orders.annotate(day=TruncDate('created_at')).values('day').annotate(**SALES_TOTALS).order_by('-day')
        return Response({
            'from': date_from, 'to': date_to, 'group_by': group_by,
            'totals': orders.aggregate(**SALES_TOTALS),
            'rows': list(rows),
        })
