"""
Service boundaries of the modular monolith.

One codebase, one database today; every app already belongs to exactly one **service**, and a service may
only reach into the services below it. That keeps each one liftable into its own deployable later
(auth, scm, hrm, finance, reporting, ai; the AI assistant is part of this project but reaches the other services
only through their REST API, called in-process with the caller's own token). See docs/MODULARITY.md.

    auth      apps/core        identity, companies (tenancy), access, audit, notifications, module / feature switches
    finance   apps/finance     payments, money accounts, cash & bank, expenses, accounting (general ledger)
    hrm       apps/people      employees, attendance, leave, payroll
    scm       apps/scm, apps/commerce (including the portal)
                               products, stock, purchases, manufacturing, sales, due collection, customer / vendor portal
    ai        apps/ai                 the assistant: depends on auth only, everything else through the REST API
    reporting apps/reporting          dashboard and reports; reads from every service (a gateway / BFF later)

The only legal ways across a boundary are
  1. the service's public API (its REST routes, and `services` / `models` of a service it is allowed to use),
  2. domain events (common/events.py): a service announces what happened, others react,
  3. the module registry (apps/core/system/registry.py): each service describes itself in its manifests.

`common/test_boundaries.py` enforces ALLOWED; what is still wrong today is listed in KNOWN_DEBT so it can only shrink.
"""

# app path (apps/<domain>[/<app>]) → service; the longest match wins
SERVICE_OF_PATH = {
    'apps.core': 'auth',
    'apps.finance': 'finance',
    'apps.people': 'hrm',
    'apps.scm': 'scm',
    'apps.commerce': 'scm',
    'apps.reporting': 'reporting',
    'apps.ai': 'ai',
    'common': 'common',          # shared kernel: base models, events, tenancy context, sequences
}

SERVICES = {
    'auth': 'Identity, companies, access, audit, notifications, module & feature switches',
    'finance': 'Payments, money accounts, cash & bank, expenses, accounting',
    'hrm': 'Employees, attendance, leave, payroll',
    'scm': 'Products, stock, purchases, manufacturing, sales (with due collection), portal',
    'reporting': 'Dashboard and reports across the other services',
    'ai': 'AI assistant: answers and proposes changes through the other services\' REST API',
}

# who may depend on whom (a service may always use the shared kernel `common`)
ALLOWED = {
    'auth': set(),
    'finance': {'auth'},
    'hrm': {'auth', 'finance'},
    'scm': {'auth', 'finance'},
    'reporting': {'auth', 'finance', 'hrm', 'scm'},
    # the assistant imports nothing of finance / hrm / scm / reporting: it calls their REST API (apps/ai/assistant/gateway.py)
    'ai': {'auth'},
}


def service_of(dotted):
    """'apps.finance.payments.models' → 'finance'. None when it is not one of our apps."""
    best = None
    for prefix, service in SERVICE_OF_PATH.items():
        if (dotted == prefix or dotted.startswith(prefix + '.')) and (best is None or len(prefix) > len(best[0])):
            best = (prefix, service)
    return best[1] if best else None


def service_of_module(key, domain):
    """The service of a registered module (see registry.Module): the one its domain belongs to."""
    return {'core': 'auth', 'finance': 'finance', 'people': 'hrm', 'reporting': 'reporting', 'ai': 'ai'}.get(domain, 'scm')


# ─────────────────────────────────────────────────────────────────────────────────────────────
# Known debt: couplings that break ALLOWED today. New ones fail the test; fixing one means deleting its line
# (a line that no longer applies also fails the test, so the list can only get shorter).
# Each line is  'importing file': 'imported module'  or  'app.Model.field' for a database foreign key.
# How to fix each kind is in docs/MODULARITY.md.
# ─────────────────────────────────────────────────────────────────────────────────────────────
KNOWN_IMPORT_DEBT = {
    # auth knows customers and vendors (portal logins are made / linked here) and a few starter / middleware details
    ('apps/core/identity/models.py', 'apps.commerce.sales.models'),
    ('apps/core/identity/models.py', 'apps.scm.purchases.models'),
    ('apps/core/identity/serializers/auth.py', 'apps.commerce.sales.models'),
    ('apps/core/identity/serializers/auth.py', 'apps.commerce.sales.services'),
    ('apps/core/organizations/middleware.py', 'apps.scm.manufacturing.models'),
    ('apps/core/organizations/services/organization.py', 'apps.finance.payments.models'),
    ('apps/core/organizations/services/organization.py', 'apps.scm.warehouse.models'),
    # finance reads sales / stock to check the ledger, and expenses can be tied to a purchase
    ('apps/finance/accounting/services/reconciliation.py', 'apps.commerce.sales.models'),
    ('apps/finance/accounting/services/reconciliation.py', 'apps.scm.products.models'),
    ('apps/finance/expenses/services/expense.py', 'apps.scm.purchases.models'),
    ('apps/finance/payments/starter.py', 'apps.scm.warehouse.models'),
    # payroll reads piece-rate production counts
    ('apps/people/payroll/services/payroll.py', 'apps.scm.manufacturing.models'),
}

KNOWN_FK_DEBT = {
    # money accounts / payments / expenses point at what they were made for (a shop, a purchase, a sale)
    'finance.MoneyAccount.warehouse',
    'finance.Payment.purchase_order',
    'finance.Payment.sales_order',
    'expenses.Expense.warehouse',
    'expenses.Expense.purchase_order',
    # HR points at the shop / factory a person works in, payroll at the product a piece-rate is for
    'hr.Employee.warehouse',
    'payroll.PieceRate.product',
}
