"""
Posting rules: how each business event becomes a journal entry.

| Event                     | Debit                          | Credit                          |
|---------------------------|--------------------------------|---------------------------------|
| sale (sales order)        | Receivable (total)             | Sales (net) + Tax payable (tax) |
| order cancelled           | Sales + Tax payable            | Receivable                      |
| sales return              | Sales returns + Tax payable    | Receivable                      |
| customer receipt          | Cash / bank / wallet           | Receivable                      |
| refund to customer        | Receivable                     | Cash / bank / wallet            |
| supplier payment          | Payable                        | Cash / bank / wallet            |
| refund from supplier      | Cash / bank / wallet           | Payable                         |
| expense                   | Expense (its category)         | Cash / bank / wallet            |
| payroll approved          | Salaries & wages               | Salaries payable + Employee advances (recovered) |
| salary paid               | Salaries payable               | Cash / bank / wallet            |
| salary advance            | Employee advances              | Cash / bank / wallet            |
| transfer between accounts | To account                     | From account                    |
| stock in  (by movement)   | Inventory                      | Payable · Production · COGS · Stock gain · Opening equity |
| stock out (by movement)   | Payable · Production · COGS · Stock loss | Inventory             |
| production cost spread    | Inventory                      | Production                      |
| money account opening     | Cash / bank / wallet           | Opening equity                  |

Each rule names its source (type, id, event), so it posts once only, live or from the backfill.
"""
from decimal import Decimal

from django.utils import timezone

from apps.core.system.services import feature_enabled, module_enabled
from ..models import JournalEntry
from .chart import ChartService
from .journal import JournalService, money

ZERO = Decimal('0')

# stock movement → the account on the other side from Inventory (None = no entry: stock only moved place)
STOCK_COUNTER = {
    'opening': 'opening_equity',
    'purchase': 'payable',
    'purchase_return': 'payable',
    'sale': 'cogs',
    'sale_return': 'cogs',
    'sale_cancel': 'cogs',
    'production_in': 'production',
    'production_out': 'production',
    'transfer_in': None,
    'transfer_out': None,
}


def active():
    return module_enabled('accounting') and feature_enabled('accounting.auto_posting')


def _local_date(dt):
    return timezone.localtime(dt).date() if dt else timezone.localdate()


def _tax_part(order, amount):
    """The share of `amount` that was tax on this order."""
    if not order.total_amount or not order.tax_amount:
        return ZERO
    return money(amount * order.tax_amount / order.total_amount)


# ───────────────────────── selling ─────────────────────────

def post_sale(order):
    tax = money(order.tax_amount)
    return JournalService.post(
        _local_date(order.confirmed_at or order.created_at), f"Sale {order.order_number}", [
            (ChartService.get('receivable'), order.total_amount, 0, order.customer.name),
            (ChartService.get('sales'), 0, order.total_amount - tax, ''),
            (ChartService.get('tax'), 0, tax, ''),
        ], source_type='sales_order', source_id=order.id, event='completed', reference=order.order_number)


def post_cancel(order, amount):
    tax = _tax_part(order, amount)
    return JournalService.post(
        _local_date(order.cancelled_at), f"Cancelled {order.order_number}", [
            (ChartService.get('sales'), amount - tax, 0, ''),
            (ChartService.get('tax'), tax, 0, ''),
            (ChartService.get('receivable'), 0, amount, order.customer.name),
        ], source_type='sales_order', source_id=order.id, event='cancelled', reference=order.order_number)


def post_return(ret):
    order = ret.sales_order
    tax = _tax_part(order, ret.total_amount)
    return JournalService.post(
        _local_date(ret.created_at), f"Return {ret.return_number} on {order.order_number}", [
            (ChartService.get('sales_returns'), ret.total_amount - tax, 0, ''),
            (ChartService.get('tax'), tax, 0, ''),
            (ChartService.get('receivable'), 0, ret.total_amount, order.customer.name),
        ], source_type='sales_return', source_id=ret.id, event='created', reference=ret.return_number)


# ───────────────────────── money ─────────────────────────

PAYMENT_COUNTER = {
    'receive_from_customer': ('receivable', 'in'),
    'refund_to_customer': ('receivable', 'out'),
    'pay_to_supplier': ('payable', 'out'),
    'refund_from_supplier': ('payable', 'in'),
    'salary': ('salaries_payable', 'out'),
    'salary_advance': ('employee_advances', 'out'),
}


def post_payment(payment):
    if payment.type not in PAYMENT_COUNTER:
        return None          # expenses are posted from their expense (with the category)
    counter_key, direction = PAYMENT_COUNTER[payment.type]
    cash = ChartService.money(payment.money_account, payment.method)
    counter = ChartService.get(counter_key)
    debit, credit = (cash, counter) if direction == 'in' else (counter, cash)
    return JournalService.post(
        payment.date, f"{payment.get_type_display()} {payment.payment_number}", [
            (debit, payment.amount, 0, ''),
            (credit, 0, payment.amount, ''),
        ], source_type='payment', source_id=payment.id, event='created', reference=payment.payment_number)


def post_transfer(transfer):
    return JournalService.post(
        transfer.date, f"Transfer {transfer.from_account.code} → {transfer.to_account.code}", [
            (ChartService.money(transfer.to_account), transfer.amount, 0, ''),
            (ChartService.money(transfer.from_account), 0, transfer.amount, ''),
        ], source_type='transfer', source_id=transfer.id, event='created', reference=transfer.transfer_number)


def post_expense(expense):
    return JournalService.post(
        expense.date, f"{expense.category.name}: {expense.payee or expense.expense_number}", [
            (ChartService.expense_category(expense.category), expense.amount, 0, expense.payee),
            (ChartService.money(expense.money_account, expense.method), 0, expense.amount, ''),
        ], source_type='expense', source_id=expense.id, event='posted', reference=expense.expense_number)


def post_expense_void(expense):
    original = JournalService.find('expense', expense.id, 'posted')
    if original is None or hasattr(original, 'reversed_by'):
        return None
    return JournalService.reverse(
        original, user=expense.voided_by, date=_local_date(expense.voided_at),
        description=f"Void {expense.expense_number}: {expense.void_reason}",
        source_type='expense', source_id=expense.id, event='voided',
    )


def sync_money_account_opening(account):
    """Keep the ledger's opening entries equal to the account's opening balance (posts the difference)."""
    if account.opening_balance is None:
        return None
    previous = JournalEntry.objects.filter(source_type='money_account_opening', source_id=str(account.id))
    cash = ChartService.money(account)
    posted = sum(((l.debit - l.credit) for e in previous for l in e.lines.all() if l.account_id == cash.id), ZERO)
    difference = money(account.opening_balance) - posted
    if not difference:
        return None
    return JournalService.post(
        timezone.localdate(), f"Opening balance {account.code}", [
            (cash, difference, 0, ''),
            (ChartService.get('opening_equity'), 0, difference, ''),
        ], source_type='money_account_opening', source_id=account.id, event=f"opening-{previous.count() + 1}",
        reference=account.code)


# ───────────────────────── payroll ─────────────────────────

def post_payroll(run):
    """Salaries become owed: the cost is gross pay less fines / absence; advances recovered come back."""
    advances = run.total_advance_recovery
    cost = run.total_net + advances
    return JournalService.post(
        _local_date(run.approved_at), f"Payroll {run.month:%B %Y}", [
            (ChartService.get('salary_expense'), cost, 0, ''),
            (ChartService.get('salaries_payable'), 0, run.total_net, ''),
            (ChartService.get('employee_advances'), 0, advances, ''),
        ], source_type='payroll_run', source_id=run.id, event='approved', reference=run.run_number)


# ───────────────────────── stock ─────────────────────────

def post_stock_move(entry):
    kind = entry.movement_type
    if kind == 'adjustment':
        counter_key = 'stock_gain' if entry.quantity > 0 else 'stock_loss'
    else:
        counter_key = STOCK_COUNTER.get(kind)
    if counter_key is None:
        return None
    value = money(abs(entry.quantity) * (entry.unit_cost or 0))
    inventory, counter = ChartService.get('inventory'), ChartService.get(counter_key)
    debit, credit = (inventory, counter) if entry.quantity > 0 else (counter, inventory)
    return JournalService.post(
        _local_date(entry.created_at), f"{entry.get_movement_type_display()} {entry.product.sku}", [
            (debit, value, 0, ''),
            (credit, 0, value, ''),
        ], source_type='stock_move', source_id=entry.id, event='created', reference=entry.reference)


def post_revalue(product_id, amount, reference):
    return JournalService.post(
        timezone.localdate(), f"Production cost spread over stock ({reference})", [
            (ChartService.get('inventory'), amount, 0, ''),
            (ChartService.get('production'), 0, amount, ''),
        ], source_type='revalue' if reference else '', source_id=f"{reference}:{product_id}", event='created',
        reference=reference)


# ───────────────────────── event handlers ─────────────────────────

def _when_active(rule):
    def handler(**payload):
        if active():
            rule(**payload)
    handler.__name__ = f"accounting_{rule.__name__}"
    return handler


HANDLERS = {
    'sales.order_completed': _when_active(lambda order: post_sale(order)),
    'sales.order_cancelled': _when_active(lambda order, amount: post_cancel(order, amount)),
    'sales.return_created': _when_active(lambda sales_return: post_return(sales_return)),
    'finance.payment_created': _when_active(lambda payment: post_payment(payment)),
    'finance.money_account_saved': _when_active(lambda account: sync_money_account_opening(account)),
    'treasury.transfer_created': _when_active(lambda transfer: post_transfer(transfer)),
    'expenses.expense_posted': _when_active(lambda expense: post_expense(expense)),
    'expenses.expense_voided': _when_active(lambda expense: post_expense_void(expense)),
    'products.stock_moved': _when_active(lambda entry: post_stock_move(entry)),
    'payroll.run_approved': _when_active(lambda run: post_payroll(run)),
    'products.revalued': _when_active(lambda product_id, amount, reference: post_revalue(product_id, amount, reference)),
}
