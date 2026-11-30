"""Monthly stock reconciliation built from the inventory ledger: opening + in − out = closing."""
from datetime import date, datetime, time
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum, Q
from django.utils import timezone

from .models import InventoryLedger, Inventory, MonthlyStockClosing, Product

ZERO = Decimal('0')


def month_bounds(month):
    """month: date or 'YYYY-MM' → (first day, first day of next month)."""
    if isinstance(month, str):
        year, mon = (int(x) for x in month.split('-')[:2])
        month = date(year, mon, 1)
    start = month.replace(day=1)
    end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return start, end


def _aware(d):
    return timezone.make_aware(datetime.combine(d, time.min))


def monthly_stock_ledger(month, warehouse_id=None, product_id=None):
    start, end = month_bounds(month)
    entries = InventoryLedger.objects.all()
    if warehouse_id:
        entries = entries.filter(warehouse_id=warehouse_id)
    if product_id:
        entries = entries.filter(product_id=product_id)

    rows = {}

    def row(product_id, warehouse_id):
        key = (product_id, warehouse_id)
        if key not in rows:
            rows[key] = {
                'product_id': product_id, 'warehouse_id': warehouse_id,
                'opening_qty': ZERO, 'in_qty': ZERO, 'out_qty': ZERO, 'breakdown': {},
            }
        return rows[key]

    for r in entries.filter(created_at__lt=_aware(start)).values('product_id', 'warehouse_id').annotate(q=Sum('quantity')):
        row(r['product_id'], r['warehouse_id'])['opening_qty'] = r['q'] or ZERO

    during = entries.filter(created_at__gte=_aware(start), created_at__lt=_aware(end))
    for r in during.values('product_id', 'warehouse_id', 'movement_type').annotate(
        q_in=Sum('quantity', filter=Q(quantity__gt=0)),
        q_out=Sum('quantity', filter=Q(quantity__lt=0)),
    ):
        target = row(r['product_id'], r['warehouse_id'])
        q_in, q_out = r['q_in'] or ZERO, -(r['q_out'] or ZERO)
        target['in_qty'] += q_in
        target['out_qty'] += q_out
        target['breakdown'][r['movement_type']] = str(q_in - q_out)

    products = Product.objects.in_bulk({k[0] for k in rows})
    from apps.scm.warehouse.models import Warehouse
    warehouses = Warehouse.objects.in_bulk({k[1] for k in rows})
    is_current = start <= timezone.localdate() < end
    current_qty = {}
    if is_current:
        current_qty = {
            (i.product_id, i.warehouse_id): i.quantity
            for i in Inventory.objects.filter(product_id__in=products.keys())
        }

    result = []
    for key, r in rows.items():
        product, warehouse = products[key[0]], warehouses[key[1]]
        closing = r['opening_qty'] + r['in_qty'] - r['out_qty']
        item = {
            'product_id': str(product.id), 'sku': product.sku, 'product': product.name,
            'warehouse_id': str(warehouse.id), 'warehouse': warehouse.code,
            'opening_qty': r['opening_qty'], 'in_qty': r['in_qty'], 'out_qty': r['out_qty'],
            'closing_qty': closing, 'breakdown': r['breakdown'],
            'average_cost': product.cost_price,
            'closing_value': round(closing * product.cost_price, 2),
        }
        if is_current:
            system = current_qty.get(key, ZERO)
            item['system_qty_now'] = system
            item['matches_system'] = system == closing
        result.append(item)
    result.sort(key=lambda x: (x['warehouse'], x['sku']))
    return {'month': start.strftime('%Y-%m'), 'from': start, 'to': end, 'rows': result}


@transaction.atomic
def close_stock_month(month, user=None):
    """Save the month's reconciliation as MonthlyStockClosing rows (re-running overwrites them)."""
    data = monthly_stock_ledger(month)
    start, _ = month_bounds(month)
    for r in data['rows']:
        MonthlyStockClosing.objects.update_or_create(
            month=start, product_id=r['product_id'], warehouse_id=r['warehouse_id'],
            defaults={
                'opening_qty': r['opening_qty'], 'in_qty': r['in_qty'], 'out_qty': r['out_qty'],
                'closing_qty': r['closing_qty'], 'breakdown': r['breakdown'],
                'average_cost': r['average_cost'], 'closing_value': r['closing_value'],
                'closed_by': user,
            },
        )
    return data
