"""
The assistant's tools: what it can ask of the ERP, declared once, as a table.

Every tool is one call of the ERP's own REST API (gateway.py). So a tool can never do more than the user may do in the
app: the API checks the permission, the company and the module switch on every call.

Which tools the model is OFFERED is worked out from the real routes, not from a second list that could drift:

    module  = the module of the view behind the tool's path       (apps.core.system.middleware.modules_for_view)
    perm    = the permission code that route needs for that method (apps.core.system.access.required_permission)

A tool is offered when its module is on for the company and the user holds its permission (admins hold all). A seller
is therefore never told about payroll tools, and a company with manufacturing switched off never hears of machines.
The API still decides: an offered tool can come back "not allowed" and the model explains it.

To add a tool: one row in TOOLS (and one in tests.py's table test, which fails if a tool is missing there).
"""
import json
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from types import SimpleNamespace
from typing import Any, Callable

from django.urls import Resolver404, resolve

from apps.core.accounts.access import has_perm
from apps.core.system import access as system_access
from apps.core.system.middleware import modules_for_view

from .context import SessionContext
from .gateway import API_ROOT, GatewayError

MAX_ROWS = 25                       # rows of a list shown to the model; the rest is "has_more"
METHODS = 'cash | bank_transfer | cheque | mobile_banking | card'
_PLACEHOLDER = uuid.UUID(int=1)


@dataclass(frozen=True)
class Param:
    name: str                       # what the model calls it
    description: str = ''
    type: str = 'string'            # string | integer | boolean | uuid | array
    required: bool = False
    api: str = ''                   # the API's own name (query string key or body key) when it differs
    enum: tuple[str, ...] = ()
    schema: dict | None = None      # full JSON schema, for arrays of objects

    @property
    def key(self) -> str:
        return self.api or self.name


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    path: str                       # '/customers/{customer_id}/statement/' (relative to /api/v1)
    params: tuple[Param, ...] = ()
    method: str = 'GET'
    paged: bool = False             # adds the `page` argument
    fixed: tuple[tuple[str, str], ...] = ()   # query parameters that are always sent
    run: Callable | None = None     # custom (gateway, args, ctx) -> data, when a plain call is not enough

    @property
    def write(self) -> bool:
        return self.method != 'GET'

    def all_params(self) -> tuple[Param, ...]:
        return self.params + ((Param('page', 'Page number, from 1', type='integer'),) if self.paged else ())

    def input_schema(self) -> dict:
        """The JSON schema the model sees for this tool's arguments."""
        properties, required = {}, []
        for p in self.all_params():
            if p.schema:
                prop = dict(p.schema)
            else:
                prop = {'type': 'string' if p.type == 'uuid' else p.type}
                if p.enum:
                    prop['enum'] = list(p.enum)
            if p.description:
                prop['description'] = p.description
            properties[p.name] = prop
            if p.required:
                required.append(p.name)
        return {'type': 'object', 'properties': properties, **({'required': required} if required else {})}

    def definition(self) -> dict:
        """The tool as the Anthropic API takes it."""
        return {'name': self.name, 'description': self.description, 'input_schema': self.input_schema()}


def P(name, description='', **kw) -> Param:
    return Param(name, description, **kw)


def ID(name, description, **kw) -> Param:
    return Param(name, description, type='uuid', **kw)


QUERY = P('query', 'Words to search for', api='search')
DATE_FROM = P('date_from', 'From date, YYYY-MM-DD')
DATE_TO = P('date_to', 'To date, YYYY-MM-DD')


# ─────────────────────────────────── custom runs ───────────────────────────────────

def _customer_dues(gateway, args, ctx):
    """Dues list plus the TOTAL of all customers (the list shown is trimmed, the total must not be)."""
    rows = gateway.get('/collections/customer-dues/', {'type': args.get('customer_type')})
    rows = rows if isinstance(rows, list) else []

    def amount(row) -> Decimal:
        try:
            return Decimal(str(row.get('total_due') or 0))
        except InvalidOperation:
            return Decimal(0)

    return {'customers_with_due': len(rows), 'total_due': str(sum((amount(r) for r in rows), Decimal(0))),
            'showing': min(len(rows), MAX_ROWS), 'has_more': len(rows) > MAX_ROWS, 'customers': rows[:MAX_ROWS]}


# the ERP answers 400 without both dates for these; the others default to the last 30 days themselves
_PERIOD_REQUIRED = {'expenses'}


def _report(gateway, args, ctx: SessionContext):
    """Any report of the ERP's report catalog: its real path and filters come from the catalog, not from a list here."""
    slug = args.get('report', '')
    entry = ctx.report(slug)
    if entry is None:
        raise GatewayError(f"Unknown or not permitted report '{slug}'. Available: {', '.join(sorted(ctx.report_slugs))}")
    params = {k: args.get(k) for k in ('date_from', 'date_to', 'month', 'group_by')}
    # one report names its shop filter `warehouse_id`, the others `warehouse`
    shop = 'warehouse_id' if 'warehouse_id' in (entry.get('filters') or []) else 'warehouse'
    params[shop] = args.get('warehouse_id')
    if slug in _PERIOD_REQUIRED and not (params['date_from'] or params['date_to']):
        from datetime import date, timedelta

        end = date.fromisoformat(ctx.today())
        params['date_from'], params['date_to'] = (end - timedelta(days=29)).isoformat(), end.isoformat()
    return gateway.get(entry['path'], params)


# ─────────────────────────────────────── the table ───────────────────────────────────────

TOOLS: tuple[Tool, ...] = (
    # inventory
    Tool('search_products', 'Search products by SKU, name or barcode. Leave query empty to list products.',
         '/products/', (QUERY,), paged=True),
    Tool('get_stock_levels', 'Current stock per product per warehouse. `query` matches product SKU or name.',
         '/inventory/', (QUERY, ID('warehouse_id', 'Only this warehouse', api='warehouse')), paged=True),
    Tool('get_low_stock_alerts', 'Unresolved low-stock alerts: products at or below their reorder level.',
         '/low-stock-alerts/', (ID('warehouse_id', 'Only this warehouse', api='warehouse'),),
         fixed=(('is_resolved', 'false'),)),
    Tool('list_warehouses', 'List warehouses and shops (use their ids to filter other tools).',
         '/warehouses/', paged=True),

    # sales
    Tool('list_sales_orders', 'Search sales orders by order number, customer name or phone.',
         '/sales-orders/', (QUERY,), paged=True),
    Tool('get_sales_order', 'One sales order in full: items, totals, payments, balance due.',
         '/sales-orders/{order_id}/', (ID('order_id', 'Order id from list_sales_orders', required=True),)),
    Tool('search_customers', 'Search customers by code, name, phone or email.', '/customers/', (QUERY,), paged=True),
    Tool('get_customer_statement', "A customer's statement: every due and payment with the running balance.",
         '/customers/{customer_id}/statement/', (ID('customer_id', 'Customer id from search_customers', required=True),)),

    # due collection
    Tool('get_customer_dues', 'Customers who still owe money, biggest due first, with the total due of all of them. '
                              'Use get_customer_due_orders for one customer\'s unpaid orders.',
         '/collections/customer-dues/', (P('customer_type', 'Narrow to one customer type, e.g. retail or wholesale',
                                           api='type'),), run=_customer_dues),
    Tool("get_customer_due_orders", "One customer's unpaid orders, order by order, with products and balance.",
         '/collections/due-orders/', (ID('customer_id', 'Customer id from search_customers', api='customer', required=True),)),
    Tool('list_collections', 'Collections recorded (COL-0001 …): money received against old due, one per payment. '
                             'Search by number, customer name or phone.',
         '/collections/', (QUERY, ID('customer_id', 'Only this customer', api='customer'),
                           P('method', f"Payment method: {METHODS}"),
                           P('date', 'One day, YYYY-MM-DD'),
                           P('today', 'true = only today', api='today')), paged=True),
    Tool('get_collections_today', "Today's collections in total, by method and by collector.",
         '/collections/today-summary/'),

    # purchasing
    Tool('list_purchase_orders', 'Search purchase orders.', '/purchase-orders/', (QUERY,), paged=True),
    Tool('get_purchase_order', 'One purchase order in full: items, received quantities, payments, balance.',
         '/purchase-orders/{po_id}/', (ID('po_id', 'Purchase order id from list_purchase_orders', required=True),)),
    Tool('search_suppliers', 'Search suppliers.', '/suppliers/', (QUERY,), paged=True),
    Tool('create_purchase_order', 'Create a purchase order for a supplier. The user must approve it first. Look up the '
                                  'ids with the search tools; never guess them.',
         '/purchase-orders/', (
             ID('supplier_id', 'Supplier id from search_suppliers', required=True),
             ID('warehouse_id', 'Receiving warehouse id from list_warehouses', required=True),
             P('items', 'Lines to order', type='array', required=True, schema={
                 'type': 'array', 'minItems': 1,
                 'items': {'type': 'object', 'required': ['product_id', 'quantity', 'unit_cost'], 'properties': {
                     'product_id': {'type': 'string', 'description': 'Product id from search_products'},
                     'quantity': {'type': 'number', 'description': 'Quantity, more than 0'},
                     'unit_cost': {'type': 'string', 'description': "Unit cost as a decimal string, e.g. '350.00'"}}}}),
             P('notes', 'Notes'),
             P('expected_date', 'Expected delivery, YYYY-MM-DD'),
         ), method='POST'),

    # money
    Tool('list_money_accounts', 'Cash drawers, bank and mobile-wallet accounts (ids are needed for the cash book).',
         '/money-accounts/', (QUERY, P('account_type', 'cash | bank | mobile', api='type'),
                              ID('warehouse_id', 'Only this shop', api='warehouse'))),
    Tool('get_cash_balances', 'Current balance of every money account, and the total.', '/treasury/balances/'),
    Tool('get_cash_book', 'The cash book of ONE money account: opening balance, every receipt and payment with a running '
                          'balance, closing balance. Default: the last 30 days.',
         '/treasury/cash-book/', (ID('account_id', 'Money account id from list_money_accounts', api='account',
                                     required=True), DATE_FROM, DATE_TO)),
    Tool('list_expenses', 'Expenses (rent, transport, electricity …). For totals by category, day or shop use get_report '
                          'with report=expenses.',
         '/expenses/', (QUERY, ID('category_id', 'Only this category', api='category'), P('method', f"{METHODS}"),
                        P('status', 'posted | voided'),
                        P('date_from', 'From date, YYYY-MM-DD', api='date__gte'),
                        P('date_to', 'To date, YYYY-MM-DD', api='date__lte')), paged=True),
    Tool('list_expense_categories', 'Expense categories (their ids are needed by record_expense).',
         '/expense-categories/', fixed=(('is_active', 'true'),)),
    Tool('record_expense', 'Record an expense paid now. The user must approve it first. The ERP picks the money account '
                           'from the method and the shop. It can be voided later by an accountant (not by you).',
         '/expenses/', (
             ID('category_id', 'Category id from list_expense_categories', api='category', required=True),
             P('amount', "Amount as a decimal string, e.g. '1500.00'", required=True),
             P('method', METHODS, required=True, enum=('cash', 'bank_transfer', 'cheque', 'mobile_banking', 'card')),
             P('payee', 'Who was paid'), P('notes', 'Notes'), P('date', 'Date, YYYY-MM-DD (default today)'),
             ID('warehouse_id', 'The shop it is for', api='warehouse'),
         ), method='POST'),

    # accounting
    Tool('list_ledger_accounts', 'The chart of accounts (code, name, type).', '/accounting/accounts/',
         (QUERY, P('account_type', 'asset | liability | equity | income | expense', api='type')), paged=True),
    Tool('get_account_ledger', 'The ledger of ONE chart-of-accounts account: its journal lines and running balance.',
         '/accounting/accounts/{account_id}/ledger/',
         (ID('account_id', 'Account id from list_ledger_accounts', required=True), DATE_FROM, DATE_TO)),
    Tool('list_journal_entries', 'Journal entries (JE-0001 …) with their lines. Search by number, reference or description.',
         '/accounting/journal-entries/', (QUERY, P('date_from', 'From date, YYYY-MM-DD', api='date__gte'),
                                          P('date_to', 'To date, YYYY-MM-DD', api='date__lte'),
                                          P('source_type', 'Where it came from, e.g. sale, purchase, payroll')), paged=True),

    # people
    Tool('list_employees', 'Employees. Search by code, name, phone or email.', '/hr/employees/',
         (QUERY, P('status', 'active | on_leave | left (as the ERP names them)'),
          ID('department_id', 'Only this department', api='department'),
          ID('warehouse_id', 'Only this shop', api='warehouse')), paged=True),
    Tool('get_attendance', 'Daily attendance rows. status: present | late | half_day | absent | leave | holiday | '
                           'weekly_off. For a month per employee use get_report with report=attendance-summary.',
         '/hr/attendance/', (P('date', 'One day, YYYY-MM-DD'), P('date_from', 'From date', api='date__gte'),
                             P('date_to', 'To date', api='date__lte'), ID('employee_id', 'Only this employee', api='employee'),
                             P('status', 'Attendance status')), paged=True),
    Tool('list_leave_requests', 'Leave requests. status: pending | approved | rejected | cancelled.',
         '/hr/leave-requests/', (P('status', 'Request status'), ID('employee_id', 'Only this employee', api='employee')),
         paged=True),

    # payroll (sensitive: only offered to roles that hold the permission)
    Tool('list_payroll_runs', 'Monthly payroll runs and their status (draft | approved | paid) with totals.',
         '/payroll/runs/', (P('status', 'Run status'),), paged=True),
    Tool('list_payslips', 'Payslips, optionally of one run or one employee.', '/payroll/payslips/',
         (ID('run_id', 'Run id from list_payroll_runs', api='run'), ID('employee_id', 'Only this employee', api='employee'),
          P('status', 'Payslip status')), paged=True),
    Tool('list_salary_advances', 'Salary advances given to employees and how much of each is still to be recovered.',
         '/payroll/advances/', (ID('employee_id', 'Only this employee', api='employee'), P('status', 'Advance status')),
         paged=True),

    # reports (offered when the user may open at least one report; the list comes from the report catalog)
    Tool('get_report', 'Fetch a business report by its slug. The session context lists the slugs this user may open and '
                       'the filters / group_by each supports. Dates are YYYY-MM-DD; `month` is YYYY-MM (HR and payroll '
                       'reports); omit dates for the last 30 days. Totals and trends come from here, not from lists.',
         '', (P('report', 'Report slug from the session context', required=True),
              DATE_FROM, DATE_TO, P('month', 'YYYY-MM, for monthly reports'),
              P('group_by', 'How to group, if the report allows it'),
              ID('warehouse_id', 'Only this shop')), run=_report),
)

BY_NAME = {t.name: t for t in TOOLS}
WRITE_TOOL_NAMES = frozenset(t.name for t in TOOLS if t.write)


# ───────────────────────────── what each tool needs (from the real routes) ─────────────────────────────

@lru_cache(maxsize=None)
def requirements(name: str) -> tuple[tuple[str, ...], str | None]:
    """(modules, permission code) of a tool, read from the route its path resolves to."""
    tool = BY_NAME[name]
    if not tool.path:
        return (), None
    path = re.sub(r'\{\w+\}', str(_PLACEHOLDER), tool.path)
    try:
        match = resolve(f"{API_ROOT}{path}")
    except Resolver404 as exc:                      # a tool pointing at nothing is a bug, and a test catches it
        raise LookupError(f"Tool {name}: no route for {tool.path}") from exc
    view = getattr(match.func, 'cls', None) or getattr(match.func, 'view_class', None)
    actions = getattr(match.func, 'actions', None)
    shim = SimpleNamespace(
        permission_entity=getattr(view, 'permission_entity', None),
        action=(actions or {}).get(tool.method.lower()) if actions else None,
        action_map=actions,
        permission_actions=getattr(view, 'permission_actions', {}),
        action_role_access=getattr(view, 'action_role_access', {}),
    )
    return modules_for_view(f"{view.__module__}.{view.__qualname__}"), system_access.required_permission(shim, tool.method)


def offered(user, ctx: SessionContext, module_states: dict[str, bool]) -> list[Tool]:
    """The tools to show the model for this user, in this company."""
    result = []
    for tool in TOOLS:
        if tool.write and not ctx.allow_changes:
            continue
        if tool.name == 'get_report':
            if ctx.reports:
                result.append(tool)
            continue
        modules, perm = requirements(tool.name)
        if all(module_states.get(m, True) for m in modules) and (perm is None or has_perm(user, perm)):
            result.append(tool)
    return result


# ───────────────────────────────────────── running ─────────────────────────────────────────

def _clean(tool: Tool, args: dict) -> dict:
    """Checks the model's arguments against the declaration (ids are ids: nothing else can reach a URL)."""
    if not isinstance(args, dict):
        raise ValueError('Arguments must be an object.')
    clean = {}
    for p in tool.all_params():
        value = args.get(p.name)
        if value in (None, ''):
            if p.required:
                raise ValueError(f"'{p.name}' is required.")
            continue
        if p.type == 'uuid':
            try:
                value = str(uuid.UUID(str(value)))
            except ValueError:
                raise ValueError(f"'{p.name}' must be an id from a search tool, got {value!r}.") from None
        elif p.type == 'integer':
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise ValueError(f"'{p.name}' must be a whole number.") from None
        elif p.type == 'boolean' or p.name == 'today':
            value = 'true' if value in (True, 'true', 'True', 1, '1') else ''
        elif p.type == 'array':
            if not isinstance(value, list) or not value:
                raise ValueError(f"'{p.name}' must be a non-empty list.")
            for line in value:
                if not isinstance(line, dict):
                    raise ValueError(f"Each of '{p.name}' must be an object.")
                if 'product_id' in line:
                    try:
                        line['product_id'] = str(uuid.UUID(str(line['product_id'])))
                    except ValueError:
                        raise ValueError(f"product_id must be an id from search_products, got {line['product_id']!r}.") from None
        else:
            value = str(value)
        if p.enum and value not in p.enum:
            raise ValueError(f"'{p.name}' must be one of: {', '.join(p.enum)}.")
        clean[p.name] = value
    return clean


def trim(data: Any) -> Any:
    """Lists (paged or bare) are cut so one call cannot flood the model's context."""
    if isinstance(data, list):
        return {'total_count': len(data), 'showing': min(len(data), MAX_ROWS), 'has_more': len(data) > MAX_ROWS,
                'results': data[:MAX_ROWS]}
    if isinstance(data, dict) and isinstance(data.get('results'), list):
        rows = data['results'][:MAX_ROWS]
        return {'total_count': data.get('count', len(rows)), 'showing': len(rows),
                'has_more': bool(data.get('next')) or len(data['results']) > MAX_ROWS, 'results': rows}
    return data


def execute(tool: Tool, args: dict, gateway, ctx: SessionContext) -> tuple[str, bool]:
    """Runs a tool. Returns (text for the model, is_error). Failures are text the model can explain, never exceptions."""
    try:
        clean = _clean(tool, args)
        if tool.run:
            data = tool.run(gateway, clean, ctx)
        else:
            path = tool.path.format(**{k: v for k, v in clean.items() if '{' + k + '}' in tool.path})
            by_key = {p.name: p.key for p in tool.all_params()}
            payload = {by_key[k]: v for k, v in clean.items() if '{' + k + '}' not in tool.path}
            if tool.method == 'GET':
                data = gateway.get(path, {**dict(tool.fixed), **payload})
            else:
                data = gateway.post(path, payload)
        return json.dumps(trim(data), default=str, ensure_ascii=False), False
    except (ValueError, GatewayError) as exc:
        return json.dumps({'error': str(exc)}, ensure_ascii=False), True
