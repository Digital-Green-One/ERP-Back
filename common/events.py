"""
Domain events: a module announces what happened; other modules may react, without the first one
knowing they exist. This keeps optional modules (e.g. accounting) out of the core business code.

    # the module where it happens (stock, sales, payments …)
    from common.events import publish
    publish('sales.order_completed', order=order)

    # a module that reacts (in its AppConfig.ready)
    from common.events import subscribe
    subscribe('sales.order_completed', post_sale)

Handlers run straight away, in the same database transaction: if a handler fails, the whole
business action is rolled back, so the reacting module can never fall out of step.
Every event must be listed in EVENTS (a typo fails loudly instead of being silently ignored).
"""
from collections import defaultdict

EVENTS = {
    # organizations (apps/core/organizations) — runs inside the new organization: each module installs its starter data
    'tenancy.organization_created': 'organization: Organization (new; its admin is added after)',
    'tenancy.setup_completed': 'organization: Organization (its admin finished the setup wizard)',
    # stock (apps/scm/products) — every stock movement, and cost spread over stock on hand
    'products.stock_moved': 'entry: InventoryLedger row',
    'products.revalued': 'product_id, amount (value added to stock), reference',
    # money (apps/finance)
    'finance.payment_created': 'payment: Payment',
    'finance.money_account_saved': 'account: MoneyAccount (created, or opening balance / details changed)',
    'treasury.transfer_created': 'transfer: MoneyTransfer',
    'expenses.expense_posted': 'expense: Expense',
    'expenses.expense_voided': 'expense: Expense',
    # selling (apps/commerce)
    'sales.order_completed': 'order: SalesOrder (confirmed order; goods have left)',
    'sales.order_cancelled': 'order: SalesOrder, amount (what the customer no longer owes)',
    'sales.return_created': 'sales_return: SalesReturn',
    # people (apps/people)
    'payroll.run_approved': 'run: PayrollRun (salaries now owed; advances recovered)',
    # production (apps/scm/manufacturing)
    'manufacturing.run_started': 'run: ProductionRun (an operator started a machine run)',
}

_handlers = defaultdict(list)


def subscribe(event, handler):
    _check(event)
    if handler not in _handlers[event]:
        _handlers[event].append(handler)


def publish(event, **payload):
    _check(event)
    for handler in list(_handlers[event]):
        handler(**payload)


def _check(event):
    if event not in EVENTS:
        raise LookupError(f"Unknown event '{event}': add it to common/events.py EVENTS")
