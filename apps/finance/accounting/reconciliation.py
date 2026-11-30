"""
Control check: does the ledger agree with the records it summarises?

- Receivable     = what customers owe (sum of customer ledger balances)
- Inventory      = stock on hand × average cost (stock valuation)
- each money account = opening balance + money in − money out ± transfers

A difference means something moved without being posted (e.g. while accounting was off: run
`manage.py post_missing_journals`), or rounding on average cost (inventory, usually cents).
"""
from decimal import Decimal

from django.db.models import F, Sum

from .models import AccountMapping, JournalLine
from .services import ChartService

ZERO = Decimal('0')


def _ledger_balance(account):
    sums = JournalLine.objects.filter(account=account).aggregate(debit=Sum('debit'), credit=Sum('credit'))
    debit, credit = sums['debit'] or ZERO, sums['credit'] or ZERO
    return debit - credit if account.debit_normal else credit - debit


def reconcile():
    from apps.commerce.sales.models import Customer
    from apps.finance.payments.models import MoneyAccount, Payment
    from apps.finance.treasury.models import MoneyTransfer
    from apps.scm.products.models import Inventory

    rows = []

    def add(name, account, records):
        ledger = _ledger_balance(account)
        rows.append({'check': name, 'account': account.code, 'ledger': ledger, 'records': records,
                     'difference': ledger - records})

    add('Customer dues', ChartService.get('receivable'),
        Customer.objects.aggregate(t=Sum('ledger_balance'))['t'] or ZERO)
    add('Stock value', ChartService.get('inventory'),
        (Inventory.objects.aggregate(t=Sum(F('quantity') * F('product__cost_price')))['t'] or ZERO)
        .quantize(Decimal('0.01')))

    mapped = {m.key.split(':', 1)[1]: m.account for m in
              AccountMapping.objects.filter(key__startswith='money_account:').select_related('account')}
    for account in MoneyAccount.objects.all():
        if str(account.id) not in mapped:
            continue
        records = account.opening_balance
        payments = Payment.objects.filter(money_account=account)
        records += payments.filter(type__in=Payment.MONEY_IN).aggregate(t=Sum('amount'))['t'] or ZERO
        records -= payments.filter(type__in=Payment.MONEY_OUT).aggregate(t=Sum('amount'))['t'] or ZERO
        records += MoneyTransfer.objects.filter(to_account=account).aggregate(t=Sum('amount'))['t'] or ZERO
        records -= MoneyTransfer.objects.filter(from_account=account).aggregate(t=Sum('amount'))['t'] or ZERO
        add(f"Money account {account.code}", mapped[str(account.id)], records)

    return {'rows': rows, 'all_agree': all(r['difference'] == 0 for r in rows)}
