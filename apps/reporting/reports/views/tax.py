from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import Coalesce
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.commerce.sales.models import SalesOrderItem
from apps.core.system.services import module_enabled
from apps.finance.accounting.models import Account, AccountMapping, JournalLine
from .base import REPORT_ACCESS, sales_in_range

ZERO = Decimal('0')
MONEY = DecimalField(max_digits=18, decimal_places=2)


def _tax_account():
    """The account sales tax is posted to (read only: nothing is created by looking)."""
    mapping = AccountMapping.objects.select_related('account').filter(key='tax').first()
    return mapping.account if mapping else Account.objects.filter(code='2200').first()


def _ledger(date_from, date_to):
    """What the ledger says about sales tax in the period, and what is still owed at its end."""
    account = _tax_account()
    if account is None:
        return None
    lines = JournalLine.objects.filter(account=account)
    in_period = lines.filter(entry__date__gte=date_from, entry__date__lte=date_to).aggregate(
        debit=Sum('debit'), credit=Sum('credit'))
    to_date = lines.filter(entry__date__lte=date_to).aggregate(debit=Sum('debit'), credit=Sum('credit'))
    collected, reversed_ = in_period['credit'] or ZERO, in_period['debit'] or ZERO
    return {
        'account': f"{account.code} {account.name}",
        'collected': collected,
        'reversed': reversed_,                       # cancelled orders and sales returns
        'net_for_period': collected - reversed_,
        'owed_at_end': (to_date['credit'] or ZERO) - (to_date['debit'] or ZERO),
    }


class TaxSummaryView(APIView):
    """
    Sales tax in a period. `by_rate` groups the lines of the period's orders (draft and cancelled left out) by
    the tax rate they were sold at: the taxable amount is the line value after line discounts. `ledger` is what
    the general ledger says (tax collected, taken back by cancellations and returns, and still owed); it is left
    out while accounting is off. Purchases carry no tax, so there is no input tax here.
    ?date_from=&date_to=&warehouse=&channel=
    """
    permission_entity = 'reports.tax_summary'
    role_access = REPORT_ACCESS

    def get(self, request):
        orders, date_from, date_to = sales_in_range(request)
        taxable = ExpressionWrapper(
            Coalesce(F('sale_quantity'), F('quantity')) * Coalesce(F('sale_unit_price'), F('unit_price'))
            - F('discount_amount'), output_field=MONEY)
        rows = (SalesOrderItem.objects.filter(sales_order__in=orders).values('tax_rate')
                .annotate(taxable_amount=Sum(taxable), tax=Sum('tax_amount'), lines=Count('id'))
                .order_by('tax_rate'))
        by_rate = [{'tax_rate': r['tax_rate'], 'taxable_amount': r['taxable_amount'] or ZERO,
                    'tax': r['tax'] or ZERO, 'lines': r['lines']} for r in rows]
        return Response({
            'from': date_from, 'to': date_to,
            'by_rate': by_rate,
            'taxable_total': sum((r['taxable_amount'] for r in by_rate), ZERO),
            'tax_total': sum((r['tax'] for r in by_rate), ZERO),
            'ledger': _ledger(date_from, date_to) if module_enabled('accounting') else None,
        })
