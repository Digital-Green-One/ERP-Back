from apps.core.system.registry import Entity, Module, register

register(
    Module('finance', 'Payments & money accounts', domain='finance', required=False,
           description='Every payment in or out (supplier payments, customer receipts, refunds, expenses) '
                       'and the cash drawers, bank accounts and wallets they go through.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('finance.money_accounts', 'Money accounts'),
)
