# Modularity: one deployable today, services tomorrow

The ERP is a **modular monolith**: one Django project, one SQLite file (PostgreSQL in production), but every
app belongs to exactly one **service**, services talk to each other through a few narrow seams, and a test
stops new coupling from creeping in. The goal is that auth, SCM, HRM, finance and reporting can each be lifted
into their own deployable later without a rewrite. The AI assistant is one of these services (`ai`), living in the same
project; it is built to depend on nothing but `auth`.

Everything is **multi-tenant**: every business table has an `organization` column, the login token carries the
company, and each company has its own module / feature switches and settings (see [Dynamic configuration](#dynamic-configuration)).

## The services

| Service | Apps | URL prefixes (`/api/v1/…`) | Owns |
|---------|------|----------------------------|------|
| **auth** | `apps/core/*` | `auth/`, `organization`, `platform/`, `notifications`, `system/` | users, roles, access groups, companies (organizations), audit & change log, notifications, module / feature switches |
| **finance** | `apps/finance/*` | `money-accounts`, `money-transfers`, `treasury/`, `expenses`, `accounting/`, `reports/trial-balance` … | payments, cash / bank / wallet accounts, transfers, expenses, general ledger and statements |
| **hrm** | `apps/people/*` | `hr/`, `payroll/`, `reports/headcount` … | employees, attendance, leave, salary structures, payroll runs, advances |
| **scm** | `apps/scm/*`, `apps/commerce/*` (including the portal) | `products`, `purchase-orders`, `sales-orders`, `customers`, `warehouses`, `machines`, `collections`, `portal/` … | stock, purchasing, manufacturing, selling, due collection, customer / vendor portal |
| **reporting** | `apps/reporting/*` | `reports/` | dashboard and cross-service reports (a gateway / BFF later) |
| **ai** | `apps/ai/*` | `assistant/` | the assistant: conversations, the pending changes awaiting approval; it reaches every other service only through their REST API, called with the user's own token. See [AI_ASSISTANT.md](AI_ASSISTANT.md) |

The map lives in [`common/boundaries.py`](../common/boundaries.py); each registered module reports its service
(`Module.service`), and `/api/v1/system/manifest/` lists `services` with their modules and URLs.

### Who may depend on whom

```
            reporting
           /    |    \
        scm    hrm    (hrm → finance too)
          \     |
           finance
              |
             auth        ← everyone may use the shared kernel `common/`
```

`ALLOWED` in `common/boundaries.py`: auth → nothing · finance → auth · hrm → auth, finance · scm → auth, finance ·
reporting → all · **ai → auth only** (it imports no finance / hrm / scm code: it calls their API). A module's `depends=` in its manifest is checked against the same rule when the app starts.

## The three seams (the only legal ways across a boundary)

1. **The service's public API**: its REST routes, plus the `services` / `models` of a service you are allowed to use
   (e.g. payroll calls `PaymentService.create(...)` of finance).
2. **Domain events** ([`common/events.py`](../common/events.py)): a service announces what happened and others react
   without the first knowing they exist. Accounting is built entirely this way: it listens to
   `sales.order_completed`, `finance.payment_created`, `expenses.expense_posted`, `payroll.run_approved`,
   `products.stock_moved` … and writes journal entries. Today handlers run in the same transaction; when a service
   is split, the same event names become messages on a queue (outbox pattern), and the handlers stay as they are.
3. **The module registry** ([`apps/core/system/registry.py`](../apps/core/system/registry.py)): each app describes
   itself in its own `manifest.py` (module, features and their settings, reports, permission entities). A service that
   moves out brings its manifest with it.

## Rules a test enforces

`common/test_boundaries.py` (runs with the normal test suite):

- every app maps to a service;
- **no new** import from a service that may not depend on it;
- **no new** `ForeignKey` / `OneToOne` into such a service;
- every entry of the known-debt lists in `common/boundaries.py` must still be real: when you fix one, delete its line.

## Known debt (what blocks splitting today)

These are the couplings that point the "wrong way"; the lists in `common/boundaries.py` are the single source of truth.

| Coupling | Where | How to remove it when the time comes |
|----------|-------|--------------------------------------|
| auth knows customers and vendors | `core/accounts` models / serializers import `sales.Customer`, `purchases.Supplier` | portal logins: let scm own "create / link a portal login" and call auth's user API; keep `user_type` in auth |
| auth starts other services' data | `organizations/services/organization.py` imports payments / warehouse | already event-driven (`tenancy.organization_created`); drop the two direct imports |
| auth resolves scanner devices | `organizations/middleware.py` reads `manufacturing.Machine` | move machine-key auth into scm (a DRF authentication class) |
| finance points at shops, purchases, sales | FKs `MoneyAccount.warehouse`, `Payment.purchase_order`, `Payment.sales_order`, `Expense.warehouse`, `Expense.purchase_order` | replace by a plain id + reference number (`UUIDField`, `reference`); read them through the owning service's API |
| finance reads stock and sales to check the ledger | `accounting/services/reconciliation.py` | call the scm API (or have scm publish totals) |
| hrm points at the shop a person works in | FK `Employee.warehouse`, `PieceRate.product` | plain ids; look names up through the scm API |
| payroll reads production counts | `payroll/services/payroll.py` → `manufacturing.models` | scm publishes piece counts per employee and month; payroll consumes it |

## Extracting a service (recipe)

1. **Own database.** Give the service its own database and a DB router for its app labels (cross-database foreign
   keys are not allowed, so clear that service's rows of the table above first). SQLite works per service too.
2. **Own deployable.** Same codebase, narrowed `INSTALLED_APPS` and `config/urls.py` to the service's block (urls and
   settings are already grouped by service). Each service keeps `common/` as a small shared library.
3. **Identity.** Today one signing key issues and checks the JWT. Move the token to an asymmetric key (RS256): auth
   signs with the private key, every other service verifies with the public key and reads `org` and the user's access
   from the token / a cached call to auth.
4. **Events.** Replace the in-process `publish()` with a queue publisher for the events other services subscribe to.
5. **Routing.** Set `ERP_<SERVICE>_URL` (`ERP_HRM_URL=https://hrm.example.com`). The manifest then tells the frontend or
   gateway where each service lives; the frontend already has one API client per service
   (`NEXT_PUBLIC_<SERVICE>_URL`, falling back to the single base URL).

Suggested order, easiest first: **reporting** (read-only), **hrm** (small, talks to finance only), **finance**,
then **scm** last (it is the large core); **auth** is the last thing to leave because everyone depends on it.

## Dynamic configuration

Configuration is layered, and every layer is owned by the service that defines it:

| Layer | Who sets it | Where it lives | Example |
|-------|-------------|----------------|---------|
| Deploy-time | whoever runs the service | environment (`.env`) | `ERP_HRM_URL`, `DB_ENGINE`, `JWT_ACCESS_HOURS` |
| What a company may have | the **platform admin** (group owner) | `Organization` allow-list (`/api/v1/platform/organizations/<id>/`) | take `manufacturing` away from one company |
| What a company uses | the **company admin** | `ModuleState` / `FeatureState` rows, per company (`/api/v1/system/modules/`, `/system/features/`) | turn `payroll` off; `hr.weekly_off` → `["friday","saturday"]` |

A service declares its switches and settings in its own `manifest.py`; nothing else is needed for them to appear in
the API, the admin screens and the frontend menus:

```python
# apps/people/hr/manifest.py
register(
    Module('hr', 'HR: employees, attendance, leave', domain='people'),
    Feature('hr.weekly_off', 'Weekly off days', config={'days': ['friday']}),
)

# anywhere in the service
from apps.core.system.services import feature_enabled, feature_config
if feature_enabled('hr.weekly_off'):
    days = feature_config('hr.weekly_off')['days']
```

One app is one module, named by the app's label. A small module can instead be a **part** of a bigger app: Cash &
bank (`treasury`) lives in the payments app (label `finance`) and is declared there with
`Module('treasury', ..., app='finance', depends=('finance',))`. It keeps its own switch, features and permission
entities (`treasury.*`); its views are recognised by the entity they name, and a part must depend on its app's module.

A module that is off answers 403 on its API and disappears from the menus; its data stays. Defaults can be callables
(read at use time), settings are type-checked against the default, and every change is written to the change log.
When a service moves to its own host it keeps this: it reads its own switches from its own database for the company
in the token.

## Adding a new module

1. `apps/<domain>/<app>/` with `models`, `services`, `views`, `urls`, and a `manifest.py`.
2. Add the app to `INSTALLED_APPS` and its urls to the right service block in `config/urls.py`.
3. Talk to other services only through the seams above; run the tests: `common/test_boundaries.py` tells you if you
   crossed a line.
4. New domain event? Add it to `EVENTS` in `common/events.py` first (a typo fails loudly).
