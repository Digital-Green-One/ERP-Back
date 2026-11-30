from django.utils.text import slugify

from ..models import Account, AccountMapping


# purpose → code of the account the chart starts with (see migrations/0002_chart_of_accounts.py)
DEFAULT_CODES = {
    'receivable': '1200',
    'employee_advances': '1250',
    'inventory': '1300',
    'production': '1350',
    'payable': '2100',
    'tax': '2200',
    'salaries_payable': '2300',
    'opening_equity': '3900',
    'sales': '4100',
    'sales_returns': '4200',
    'stock_gain': '4900',
    'cogs': '5100',
    'stock_loss': '5800',
    'salary_expense': '6100',
    'expense_default': '6900',
    'money_type:cash': '1100',
    'money_type:bank': '1110',
    'money_type:mobile': '1120',
    'expense_parent': '6000',
}


MONEY_TYPES = {'cash': 'cash', 'mobile_banking': 'mobile', 'bank_transfer': 'bank', 'cheque': 'bank', 'card': 'bank'}


class ChartService:

    @staticmethod
    def get(key):
        """The account mapped to `key`; on first use, the chart's default account for it."""
        mapping = AccountMapping.objects.select_related('account').filter(key=key).first()
        if mapping:
            return mapping.account
        code = DEFAULT_CODES.get(key)
        if code is None:
            raise LookupError(f"No account for '{key}'.")
        account = Account.objects.filter(code=code).first()
        if account is None:
            # an organization without its chart yet (e.g. accounting was off when it was made)
            from ..starter import install
            install()
            account = Account.objects.get(code=code)
        AccountMapping.objects.get_or_create(key=key, defaults={'account': account})
        return account

    @staticmethod
    def money(money_account=None, method=None):
        """The ledger account of a cash drawer / bank / wallet: its own sub-account, made on first use."""
        if money_account is None:
            return ChartService.get(f"money_type:{MONEY_TYPES.get(method, 'cash')}")
        key = f"money_account:{money_account.id}"
        mapping = AccountMapping.objects.select_related('account').filter(key=key).first()
        if mapping:
            return mapping.account
        parent = ChartService.get(f"money_type:{money_account.type}")
        account = ChartService._child(parent, money_account.code, money_account.name)
        AccountMapping.objects.get_or_create(key=key, defaults={'account': account})
        return account

    @staticmethod
    def expense_category(category):
        """Each expense category gets its own expense account (made on first use) unless mapped elsewhere."""
        if category is None:
            return ChartService.get('expense_default')
        key = f"expense_category:{category.id}"
        mapping = AccountMapping.objects.select_related('account').filter(key=key).first()
        if mapping:
            return mapping.account
        account = ChartService._child(ChartService.get('expense_parent'),
                                      slugify(category.name).upper()[:40] or 'CATEGORY', category.name)
        AccountMapping.objects.get_or_create(key=key, defaults={'account': account})
        return account

    @staticmethod
    def _child(parent, suffix, name):
        code, n = f"{parent.code}.{suffix}"[:60], 1
        while Account.objects.filter(code=code).exists():
            n += 1
            code = f"{parent.code}.{suffix}-{n}"[:60]
        return Account.objects.create(code=code, name=name, type=parent.type, parent=parent, is_system=True)
