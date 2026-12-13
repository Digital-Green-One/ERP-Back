from apps.core.system.registry import Entity, Feature, Module, Report, register

register(
    Module('finance', 'Payments & money accounts', domain='finance', required=False,
           description='Every payment in or out (supplier payments, customer receipts, refunds, expenses) '
                       'and the cash drawers, bank accounts and wallets they go through.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('finance.money_accounts', 'Money accounts'),

    # Cash & bank: a part of this app with its own on/off switch (see registry.Module.app)
    Module('treasury', 'Cash & bank', domain='finance', app='finance', depends=('finance',),
           description='Balances of cash drawers, bank accounts and mobile wallets; transfers between them '
                       '(e.g. shop cash to the bank); cash book per account; bank statement import and reconciliation.'),
    Feature('treasury.allow_negative_balance', 'Allow transfers below zero', default=False,
            description='On = a transfer may take an account below zero (e.g. a bank overdraft). '
                        'Off = transfers are limited to what the account holds.'),
    Report('cash-balances', 'Cash & bank balances', module='treasury',
           view='apps.finance.payments.views.BalancesView', url_name='treasury-balances',
           description='What every cash drawer, bank account and mobile wallet holds now.'),
    Entity('treasury.balances', 'Cash & bank balances'),
    Entity('treasury.cash_book', 'Cash book'),
    Entity('treasury.transfers', 'Money transfers'),
    Entity('treasury.statement_lines', 'Bank statement lines'),
    Entity('treasury.reconciliation', 'Bank reconciliation'),
)
