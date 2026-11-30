"""The money accounts a new organization starts with (also: manage.py setup_money_accounts)."""
from common.events import publish
from .models import MoneyAccount


def install(**_):
    """A cash drawer per warehouse, a main cash box, one bank and one mobile wallet, where none exist."""
    from apps.scm.warehouse.models import Warehouse

    created = []
    for wh in Warehouse.objects.filter(is_active=True):
        if not MoneyAccount.objects.filter(type='cash', warehouse=wh).exists():
            created.append(MoneyAccount.objects.create(
                code=f"CASH-{wh.code}"[:30], name=f"Cash - {wh.name}", type='cash', warehouse=wh))
    if not MoneyAccount.objects.filter(type='cash', warehouse__isnull=True).exists():
        created.append(MoneyAccount.objects.create(code='CASH-MAIN', name='Main cash', type='cash', is_default=True))
    if not MoneyAccount.objects.filter(type='bank').exists():
        created.append(MoneyAccount.objects.create(code='BANK-MAIN', name='Main bank account', type='bank',
                                                   is_default=True))
    if not MoneyAccount.objects.filter(type='mobile').exists():
        created.append(MoneyAccount.objects.create(code='MOBILE-MAIN', name='bKash / Nagad', type='mobile',
                                                   is_default=True))
    for account in created:
        publish('finance.money_account_saved', account=account)
    return created
