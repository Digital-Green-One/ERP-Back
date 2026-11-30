from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum, Count, Q
from django.utils import timezone

from apps.commerce.sales.models import SalesOrder


ZERO = Decimal('0')


REPORT_ACCESS = {'read': ['accountant']}


OPEN_SALES = ~Q(status__in=['draft', 'cancelled'])


def date_range(request, default_days=30):
    today = timezone.localdate()
    params = request.query_params
    date_to = date.fromisoformat(params['date_to']) if params.get('date_to') else today
    date_from = date.fromisoformat(params['date_from']) if params.get('date_from') else date_to - timedelta(days=default_days - 1)
    if date_from > date_to:
        raise ValueError('date_from must be before date_to.')
    return date_from, date_to


def sales_in_range(request):
    date_from, date_to = date_range(request)
    orders = SalesOrder.objects.filter(OPEN_SALES, created_at__date__gte=date_from, created_at__date__lte=date_to)
    if request.query_params.get('warehouse'):
        orders = orders.filter(warehouse_id=request.query_params['warehouse'])
    if request.query_params.get('channel'):
        orders = orders.filter(channel=request.query_params['channel'])
    return orders, date_from, date_to


SALES_TOTALS = dict(
    orders=Count('id'),
    revenue=Sum('total_amount'),
    discount=Sum('discount_amount'),
    tax=Sum('tax_amount'),
    returns=Sum('returned_amount'),
    cost=Sum('total_cost'),
    profit=Sum('profit'),
    paid=Sum('amount_paid'),
    due=Sum('balance'),
)
