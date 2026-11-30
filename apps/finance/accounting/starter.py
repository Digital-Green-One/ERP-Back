"""
The chart of accounts a new organization starts with. The first organization got the same chart from
migrations 0002 / 0003; accounts used by automatic posting are system accounts.
"""
from .models import Account

# code, name, type, parent code
CHART = [
    ('1000', 'Assets', 'asset', None),
    ('1100', 'Cash', 'asset', '1000'),
    ('1110', 'Bank accounts', 'asset', '1000'),
    ('1120', 'Mobile wallets', 'asset', '1000'),
    ('1200', 'Accounts receivable (customer dues)', 'asset', '1000'),
    ('1250', 'Employee advances', 'asset', '1000'),
    ('1300', 'Inventory', 'asset', '1000'),
    ('1350', 'Production in progress', 'asset', '1000'),
    ('2000', 'Liabilities', 'liability', None),
    ('2100', 'Accounts payable (owed to suppliers)', 'liability', '2000'),
    ('2200', 'VAT / tax payable', 'liability', '2000'),
    ('2300', 'Salaries payable', 'liability', '2000'),
    ('3000', 'Equity', 'equity', None),
    ('3100', "Owner's capital", 'equity', '3000'),
    ('3200', "Owner's drawings", 'equity', '3000'),
    ('3900', 'Opening balance equity', 'equity', '3000'),
    ('4000', 'Income', 'income', None),
    ('4100', 'Sales', 'income', '4000'),
    ('4200', 'Sales returns', 'income', '4000'),
    ('4900', 'Stock gains', 'income', '4000'),
    ('5000', 'Cost of sales', 'expense', None),
    ('5100', 'Cost of goods sold', 'expense', '5000'),
    ('5800', 'Stock losses', 'expense', '5000'),
    ('6000', 'Operating expenses', 'expense', None),
    ('6100', 'Salaries & wages', 'expense', '6000'),
    ('6900', 'Other expenses', 'expense', '6000'),
]
NOT_SYSTEM = {'3100', '3200'}


def install(**_):
    """The starting chart (skips accounts that exist). Returns how many were made."""
    by_code, made = {}, 0
    for code, name, type_, parent in CHART:
        by_code[code], new = Account.objects.get_or_create(code=code, defaults={
            'name': name, 'type': type_, 'parent': by_code.get(parent), 'is_system': code not in NOT_SYSTEM,
        })
        made += new
    return made
