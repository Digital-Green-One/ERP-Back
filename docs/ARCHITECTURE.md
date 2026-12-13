# Architecture & Connections

How the whole system fits together:
- which devices and people use it
- how a request travels through the code
- how the apps depend on each other
- which tables connect to which
- the four "single doors" through which stock, money and dues always change
- how the general ledger and payroll hang on those doors through events (§4, §7, §8)
- how several companies share one installation, each with only its own data (§11)

Related: [End-to-end flow](END_TO_END_FLOW.md) · [Money flow](MONEY_FLOW.md) · [Collection](COLLECTION.md) · [HR, payroll and the ledger](HRM_FLOW.md) · [Customer returns](CUSTOMER_RETURNS.md) · [Modularity](MODULARITY.md) · [README](../README.md)

---

## 1. Topology — who and what connects to the system

```mermaid
flowchart LR
    subgraph Clients
        ADM[Admin / manager / accountant / HR<br/>web app + Django admin]
        SHOP[Shop counters<br/>sales login per shop]
        SCAN[Factory scanners<br/>operator login or X-Machine-Key]
        COL[Collector phone<br/>collector login]
        CP[Customer portal<br/>customer login]
        VP[Vendor portal<br/>vendor login]
    end

    subgraph Server [Django backend]
        API["/api/v1/*  (JWT)"]
        DJA["/admin/  (session)"]
        APPS[Apps + services]
    end

    DB[(PostgreSQL<br/>or SQLite in dev)]
    CRON[Cron<br/>close_stock_month]

    ADM --> API
    ADM --> DJA
    SHOP --> API
    SCAN --> API
    COL --> API
    CP --> API
    VP --> API
    API --> APPS
    DJA --> APPS
    APPS --> DB
    CRON --> APPS
```

| Client | Logs in as | Main endpoints |
|---|---|---|
| Back-office web app | employee (any role) | everything their role allows |
| Shop counter | employee, role **sales** | `/sales-orders/`, `/customers/lookup/`, `/collections/` |
| Accounts office | employee, role **accountant** | `/money-accounts/`, `/treasury/*`, `/expenses/`, `/accounting/*`, `/reports/trial-balance/` and the other statements, payroll approve / pay |
| HR office | employee, role **hr** | `/hr/*`, `/payroll/*` (prepare payroll) |
| Staff self-service | any employee linked to an HR record | `/hr/me/*` (check in / out, own leave), `/payroll/me/payslips/` |
| Machine scanner | employee, role **operator**, or device key header `X-Machine-Key` | `/production-runs/scan/` |
| Live production screen | supervisor / operator | `/production/live/` |
| Collector's phone | employee, role **collector** | `/collections/`, `/collections/customer-dues/` |
| Customer portal | **customer** account | `/portal/customer/*` |
| Vendor portal | **vendor** account | `/portal/vendor/*` |
| Django admin | staff user | `/admin/`, `/admin/reports/` |

Deployment: gunicorn (3 workers) behind a reverse proxy; PostgreSQL in production
(row locks for stock and numbering); cron on the 1st of each month for `close_stock_month`. Dev ports: backend 8003, frontend 3008.

---

## 2. Request lifecycle — what happens on every API call

```mermaid
flowchart TB
    R[HTTP request] --> M1[CORS + security middleware]
    M1 --> MT[TenantMiddleware<br/>organization from the token]
    MT --> M2[AuditLogMiddleware<br/>remembers the request body]
    M2 --> T[Transaction starts<br/>ATOMIC_REQUESTS]
    T --> AU[JWT authentication]
    AU --> P[AccessPermission<br/>user type + permission code]
    P --> V[View<br/>validates input with a serializer]
    V --> S[Service<br/>business rules]
    S --> DBW[(Database writes)]
    S -- ValueError / not found --> E[Exception handler<br/>400 / 404 JSON, rollback]
    DBW --> OK[Response JSON]
    OK --> L[AuditLogMiddleware writes<br/>AuditLog row: who, what, IP, status]
    E --> L
```

- **One request = one organization.** TenantMiddleware reads it from the login token; every query is
  filtered to it and every new row belongs to it (see [Organizations](#11-organizations-multi-company)).
- **One request = one database transaction.** If any step fails, nothing is saved, for example
  checkout with too little stock leaves no half-made order.
- **Permissions**, in `common/permissions.py`:
  - customers and vendors are blocked from internal APIs
  - admin users can do everything
  - general users need the call's permission code, e.g. `sales.orders.confirm`, from their role's access
    groups ([MODULARITY.md](MODULARITY.md))
- **Errors** always look like `{"success": false, "status_code": 400, "error": {...}}`.
- **Audit**: every POST/PUT/PATCH/DELETE by anyone is logged after the response.
  Login and failed login are logged by the login view.

---

## 3. Apps and how they depend on each other

```mermaid
flowchart BT
    common[common<br/>BaseModel, permissions,<br/>numbering, events, tenancy]

    identity --> common
    warehouse --> common
    products --> warehouse
    payments[finance: payments] --> common
    purchases --> products
    purchases --> payments
    sales --> products
    sales --> payments
    manufacturing --> products
    manufacturing --> purchases
    collection --> sales
    collection --> payments
    expenses --> payments
    hr --> warehouse
    payroll --> hr
    payroll --> payments
    portal --> sales
    portal --> purchases
    reports --> sales
    reports --> purchases
    reports --> manufacturing
    reports --> collection
    accounting -. "listens to events" .-> common
```

An arrow means "uses". Read it bottom-up: `common` is the base, `reports` and `portal` sit on top.

| App | Owns (tables) | Uses |
|---|---|---|
| **common** | `DocumentSequence` | — |
| **identity** | `User`, `Role`, `AccessGroup` | common |
| **audit** | `AuditLog`, `ChangeLog` | common |
| **notifications** | `Notification` | identity |
| **warehouse** | `Warehouse`, `StockAdjustment(+Item)`, `StockTransfer(+Item)` | products (InventoryService) |
| **products** | `Category`, `Product`, `Inventory`, `InventoryLedger`, `LowStockAlert`, `MonthlyStockClosing` | warehouse, identity (notifications) |
| **finance** (payments) | **`Payment`**, `MoneyAccount` | common (links to purchase and sales orders by reference) |
| **treasury** (a module inside the payments app) | `MoneyTransfer`, `BankStatementLine` (+ balances, cash book and reconciliation views) | finance |
| **expenses** | `ExpenseCategory`, `Expense` | finance |
| **accounting** | `Account`, `AccountMapping`, `JournalEntry`, `JournalLine` | finance; **reacts to events** of sales, stock, payments, transfers, expenses and payroll |
| **purchases** | `Supplier`, `PurchaseOrder(+Item)`, `GoodsReceipt(+Item)`, `PurchaseReturn(+Item)` | products, finance |
| **sales** | `Customer`, `SalesOrder(+Item)`, `SalesReturn(+Item)`, `CustomerLedger`; due collection (no table of its own: a collection is the Payments that share one `COL-0001` number) | products, finance (Payment) |
| **manufacturing** | `BillOfMaterials`, `BOMItem`, `ProductionCostComponent`, `Machine`, `ProductionBatch`, `ProductionRun`, `ProductionScan`, `ProductionMismatch` | products |
| **hr** | `Department`, `Designation`, `Shift`, `Holiday`, `Employee`, `Attendance`, `LeaveType`, `LeaveRequest` | warehouse (where an employee works) |
| **payroll** | `SalaryComponent`, `SalaryStructure(+Line)`, `PieceRate`, `SalaryAdvance`, `PayrollRun`, `Payslip(+Line)` | hr, finance (Payment) |
| **portal** | *(no tables)* | sales, purchases |
| **reports** | *(no tables)* | everything (read only) |

> `Payment` lives in **finance** and holds **all** money movements with someone outside: supplier payments,
> customer receipts, both kinds of refund, expenses, salaries and salary advances. `Payment.type` says the
> direction and what it is; `Payment.source` (`manual`, `collection`, `return`, `portal`, `expense`, `payroll`)
> says where it came from.
> (Its table is still named `purchases_payment`, from when it lived in purchases.)

---

## 4. The four single doors

Each kind of change goes through **one service** only. That keeps the ledgers correct.

| Door | Service | Writes | Called by |
|---|---|---|---|
| **Stock** | `InventoryService` (`apps/scm/products/services/`) | `Inventory` + one `InventoryLedger` row per change; low-stock alerts; weighted average cost (`receive_at_cost`) | purchases, sales, manufacturing, warehouse |
| **Customer due** | `LedgerService` (`apps/commerce/sales/services/`) | `Customer.ledger_balance` + one `CustomerLedger` row; credit-limit check | sales, collection |
| **Money** | `PaymentService` (`apps/finance/payments/services/`) | `Payment` with type, method, source and the `MoneyAccount` it went through (picked automatically: the shop's cash drawer, the default bank / wallet) | purchases, sales, collection, expenses, payroll |
| **Document numbers** | `next_number()` (`common/sequences.py`) | `DocumentSequence` (row-locked counter) | every app that creates a numbered document |

Plus the ledger, when the **accounting** module is on: `JournalService` (`apps/finance/accounting/services/`)
writes every journal entry. It is never called by the other doors: it reacts to their events
(`common/events.py`, see [MODULARITY.md](MODULARITY.md) and §8 below).

Two helper doors:
- `notify_roles()` sends in-app notifications.
- `log_action()` writes audit rows.

### Lock order

Every write runs in one database transaction (`ATOMIC_REQUESTS`), and the doors lock the rows they
change (`SELECT … FOR UPDATE`) until it commits. On PostgreSQL, two requests that lock the same rows
in **different orders** can each hold one and wait for the other: a deadlock, and one of them fails.
So every operation takes its locks in this order:

1. **The document being changed**: the order, PO, transfer, payroll run, production batch.
2. **Products**, sorted by id, only when the average cost changes (receiving, supplier returns, production).
3. **Stock rows**, sorted by (product, warehouse): `InventoryService.lock(pairs)`, all at once, before the line loop.
4. **The customer**: `LedgerService.lock(customer_id)`. The shared walk-in customer is never locked.
5. **Document numbers and the journal** (`next_number()`, `JournalService`), always last.
   These counters are shared by every request, so nothing may wait for a row while holding one.

The per-line calls inside the loop (`remove_stock`, `LedgerService.post`, …) lock the same rows again,
which costs nothing inside one transaction. A new operation that touches several stock rows or a
customer follows the same steps; `apps/commerce/sales/tests_concurrency.py` shows the deadlock this
prevents (it runs on PostgreSQL only, as SQLite has no row locks).

Also: when a locked query joins other tables (`select_related`), lock only the main row with
`select_for_update(of=('self',))`. PostgreSQL otherwise locks the joined rows too, and refuses the
query outright when the join is to an optional (nullable) field.

---

## 5. Data model — how the main tables connect

```mermaid
erDiagram
    WAREHOUSE ||--o{ INVENTORY : holds
    PRODUCT ||--o{ INVENTORY : "stocked as"
    PRODUCT ||--o{ INVENTORY_LEDGER : "moves in"
    WAREHOUSE ||--o{ INVENTORY_LEDGER : "moves in"

    SUPPLIER ||--o{ PURCHASE_ORDER : receives
    PURCHASE_ORDER ||--|{ PO_ITEM : has
    PURCHASE_ORDER ||--o{ GOODS_RECEIPT : "received by"
    PURCHASE_ORDER ||--o{ PURCHASE_RETURN : "returned by"
    PURCHASE_ORDER ||--o{ PAYMENT : "paid by"

    CUSTOMER ||--o{ SALES_ORDER : places
    SALES_ORDER ||--|{ SO_ITEM : has
    SALES_ORDER ||--o{ SALES_RETURN : "returned by"
    SALES_ORDER ||--o{ PAYMENT : "paid by"
    CUSTOMER ||--o{ CUSTOMER_LEDGER : "due history"
    WAREHOUSE ||--o{ SALES_ORDER : "sold from"

    MONEY_ACCOUNT ||--o{ PAYMENT : "money in / out"
    MONEY_ACCOUNT ||--o{ MONEY_TRANSFER : "between own accounts"
    EXPENSE ||--o| PAYMENT : "paid by"

    WAREHOUSE ||--o{ EMPLOYEE : "works at"
    DEPARTMENT ||--o{ EMPLOYEE : has
    EMPLOYEE ||--o{ ATTENDANCE : "one per day"
    EMPLOYEE ||--o{ LEAVE_REQUEST : asks
    EMPLOYEE ||--o{ SALARY_STRUCTURE : "paid by"
    EMPLOYEE ||--o{ SALARY_ADVANCE : takes
    PAYROLL_RUN ||--|{ PAYSLIP : has
    EMPLOYEE ||--o{ PAYSLIP : gets
    PAYSLIP ||--o| PAYMENT : "paid by"

    ACCOUNT ||--o{ JOURNAL_LINE : "debited / credited"
    JOURNAL_ENTRY ||--|{ JOURNAL_LINE : has

    BOM ||--|{ BOM_ITEM : "made of"
    BOM ||--o{ COST_COMPONENT : "costs"
    MACHINE ||--o{ PRODUCTION_RUN : runs
    PRODUCTION_RUN ||--|| PRODUCTION_BATCH : "creates"
    PRODUCTION_RUN ||--o{ PRODUCTION_SCAN : "counted by"
    PRODUCTION_RUN ||--o{ PRODUCTION_MISMATCH : "flagged in"

    USER ||--o| CUSTOMER : "portal login"
    USER ||--o| SUPPLIER : "vendor login"
    USER ||--o{ AUDIT_LOG : "did"
```

Reference fields that are text, not foreign keys, tie the ledgers back to their source document:
`InventoryLedger.reference` (GRN-…, SO-… / RET-…, TRF-…, ADJ-…, BATCH-…, RUN-…),
`CustomerLedger.reference`, `Payment.reference`. A journal entry names its source the same way
(`source_type`, `source_id`, `event`).

---

## 6. Stock flow — every way stock moves

```mermaid
flowchart LR
    SUP[Supplier] -- GRN: purchase --> RAW[(Raw material stock)]
    RAW -- purchase_return --> SUP
    RAW -- production_out<br/>each scan / batch --> MACH[Machine]
    MACH -- production_in<br/>+1 per scan --> FG[(Finished stock<br/>factory)]
    FG -- transfer_out → transfer_in --> SHOP[(Shop stock)]
    SHOP -- sale<br/>order confirm --> CUST[Customer]
    CUST -- sale_return --> SHOP
    SHOP -. sale_cancel .-> SHOP
    ADJ[Stock count / damage] -- adjustment --> SHOP
```

| `movement_type` | Created by | Sign |
|---|---|---|
| `opening` | `POST /inventory/`, first migration | + |
| `purchase` | `POST /purchase-orders/{id}/receive/` | + (updates average cost) |
| `purchase_return` | `POST /purchase-orders/{id}/returns/` | − |
| `production_out` | each scan / manual entry / bulk produce | − (raw) |
| `production_in` | each scan / manual entry / bulk produce | + (finished, updates average cost) |
| `transfer_out` / `transfer_in` | transfer dispatch / receive (and cancel) | − / + |
| `sale` | `POST /sales-orders/{id}/confirm/` | − |
| `sale_return` | `POST /sales-orders/{id}/returns/` (with restock) | + |
| `sale_cancel` | `POST /sales-orders/{id}/cancel/` | + |
| `adjustment` | `POST /stock-adjustments/` | + or − |

---

## 7. Money and due flow

```mermaid
flowchart LR
    subgraph Out [Money out]
        PS[Pay supplier] --> P1[Payment<br/>pay_to_supplier]
        RF[Refund customer] --> P4[Payment<br/>refund_to_customer]
        EX[Expense] --> P7[Payment<br/>expense]
        SAL[Payroll pay / advance] --> P8[Payment<br/>salary / salary_advance]
    end
    subgraph In [Money in]
        OP[Order created with payment<br/>or make-payment] --> P3[Payment<br/>receive_from_customer<br/>source=manual]
        CL[Collection field / office / counter] --> P5[Payment<br/>source=collection]
        SR[Supplier refund] --> P6[Payment<br/>refund_from_supplier]
    end
    P3 --> LED[(Customer ledger)]
    P5 --> LED
    P4 --> LED
    SALE[Order confirm] -- debit --> LED
    RET[Sales return / cancel] -- credit --> LED
```

| `Payment.type` | `source` | Made by |
|---|---|---|
| `receive_from_customer` | `manual` | `/sales-orders/` (with `payment`), `/sales-orders/{id}/make-payment/` |
| `receive_from_customer` | `collection` | `/collections/` |
| `refund_to_customer` | `return` | sales return with a refund method |
| `pay_to_supplier` | `manual` | `/purchase-orders/{id}/make-payment/` |
| `refund_from_supplier` | `return` | `/purchase-orders/{id}/receive-refund/` |
| `expense` | `expense` | `/expenses/` |
| `salary` | `payroll` | `/payroll/runs/{id}/pay/` |
| `salary_advance` | `payroll` | `/payroll/advances/` |

| `CustomerLedger.entry_type` | Debit / credit | Created by |
|---|---|---|
| `opening` | either | migration (old dues) |
| `sale` | debit | order confirm |
| `payment` | credit | any customer payment (with the order, make-payment, collection) |
| `return` | credit | sales return |
| `refund` | debit | money paid back on a return |
| `cancel` | credit | order cancel |

The shared walk-in customer (`customer_code` `WALK-IN`) is never written to the ledger: cash sales to unknown
people are not tracked per person.

---

## 8. Events, the ledger and payroll

The **accounting** and **hr** modules are not called by the business code. A module announces what happened
(`publish('sales.order_completed', order=order)`) and whoever cares reacts, in the same database transaction;
if a reaction fails, the whole action is rolled back, so the books can never fall out of step.
Every event is listed in `common/events.py` (a typo fails loudly).

```mermaid
flowchart LR
    SALES[sales<br/>confirm / cancel / return] -- "sales.order_completed<br/>order_cancelled · return_created" --> ACC
    PAY[payments<br/>PaymentService.create] -- "finance.payment_created<br/>money_account_saved" --> ACC
    STK[products<br/>InventoryService] -- "products.stock_moved<br/>products.revalued" --> ACC
    TRF[treasury<br/>transfers] -- "treasury.transfer_created" --> ACC
    EXP[expenses] -- "expense_posted / voided" --> ACC
    PRL[payroll<br/>approve run] -- "payroll.run_approved" --> ACC
    ACC[accounting<br/>JournalService] --> J[(Journal entries and lines)]
    J --> ST[Trial balance · Income statement<br/>Balance sheet · Ledger check]
    MAN[manufacturing<br/>start a run] -- "manufacturing.run_started" --> HR[hr<br/>automatic check-in]
```

**Posting rules** (`apps/finance/accounting/services/posting.py`):

| Event | Debit | Credit |
|---|---|---|
| Order confirmed | Receivable (total) | Sales (net) + Tax payable |
| Order cancelled | Sales + Tax payable | Receivable |
| Sales return | Sales returns + Tax payable | Receivable |
| Customer receipt | Cash / bank / wallet | Receivable |
| Refund to customer | Receivable | Cash / bank / wallet |
| Supplier payment | Payable | Cash / bank / wallet |
| Refund from supplier | Cash / bank / wallet | Payable |
| Expense (void = reversal) | Expense account of its category | Cash / bank / wallet |
| Transfer between accounts | To account | From account |
| Stock in / out (every movement) | Inventory ↔ Payable · Production · Cost of goods sold · Stock gain / loss · Opening equity | the other side |
| Payroll approved | Salaries & wages | Salaries payable + Employee advances (recovered) |
| Salary paid | Salaries payable | Cash / bank / wallet |
| Salary advance | Employee advances | Cash / bank / wallet |
| Money account opening balance | Cash / bank / wallet | Opening balance equity |

- Each entry remembers its source, so it posts **once** (live or from `python manage.py post_missing_journals`,
  which catches up older records and is safe to repeat). Entries are never edited: a mistake is a **reversal**.
- Which account each purpose uses is a per-company mapping (`/accounting/mappings/`). Each money account and each
  expense category gets its own sub-account on first use.
- Features: `accounting.auto_posting` (on; off = nothing posted until you run the backfill) and
  `accounting.period_lock` (nothing can be posted on or before a lock date).
- Manual journals (`POST /accounting/journal-entries/`) exist for what no event covers (owner's capital,
  depreciation, corrections); only those can be reversed by hand.
- The **ledger check** (`/reports/ledger-check/`) compares the ledger with the records: customer dues,
  stock value and every money account's balance. All differences 0 = everything was posted.

**People and payroll**: HR keeps employees (each works at a warehouse), daily attendance and leave; payroll turns
a month of attendance into payslips; approving a run publishes `payroll.run_approved`, and paying creates one
`salary` Payment per payslip through the money door. Details: [HRM_FLOW.md](HRM_FLOW.md).

---

## 9. Cost flow — how the profit number is made

```mermaid
flowchart LR
    PO[Purchase receipt<br/>unit cost] --> AVG[Product.cost_price<br/>weighted average]
    RUN[Production scan<br/>BOM materials + cost lines<br/>+ source overrides] --> AVG
    CLOSE[Run close<br/>per-batch costs spread] --> AVG
    AVG --> LINE[SalesOrderItem.cost_price<br/>frozen at sale time]
    LINE --> PROFIT[Order profit =<br/>net price − qty × cost]
    PROFIT --> REP[Reports: P&L, sales by product]
```

---

## 10. Code layout

Apps are grouped by business domain:

| Domain folder | Apps | Role |
|---|---|---|
| `apps/core/` | tenancy, accounts, audit, notifications, system | platform used by every domain; `tenancy` keeps each company's data apart ([§11](#11-organizations-multi-company)), `system` turns modules and features on and off ([MODULARITY.md](MODULARITY.md)) |
| `apps/scm/` | products, warehouse, purchases, manufacturing | supply chain: buy, make, store, move |
| `apps/commerce/` | sales, portal | selling to customers (including collecting their dues), customer / vendor portal |
| `apps/finance/` | payments (with cash & bank), expenses, accounting | money: payments and accounts (core), cash & bank (the `treasury` module, inside the payments app), expenses, general ledger |
| `apps/people/` | hr, payroll | employees, attendance, leave; salaries, payslips, advances |
| `apps/reporting/` | reports | dashboard and reports |
| `apps/ai/` | assistant | the AI assistant: conversations and approvals; talks to the other services only through their REST API ([AI_ASSISTANT.md](AI_ASSISTANT.md)) |

A domain folder is a plain Python package, not a Django app. Each app keeps its short label
(`sales`, `purchases`, `finance` for payments, …), so table names, migrations, content types
and `'sales.SalesOrder'`-style references don't change when an app moves between folders.

Inside each app:

```
apps/<domain>/<app>/
  models.py        tables
  services/        business rules (the only place that changes stock / money / due)
  selectors/       read-only queries and aggregations (reports, summaries), where a view would otherwise hold them
  serializers/     input validation + JSON shape
  views/           thin: permission + serializer + service call
  urls.py          routes (DRF routers)
  admin.py         Django admin screens
  filters.py       list filters (date ranges, etc.), where needed
  tests/           API tests, one test_<feature>.py per feature, shared setup in factories.py (small apps may keep a tests.py)
```

`views/`, `serializers/` and `services/` are packages with one file per resource, e.g. `apps/commerce/sales/`:

```
views/        customer.py  order.py  returns.py
serializers/  customer.py  order.py  returns.py
services/     base.py  ledger.py  customer.py  order.py
```

- A file holds one resource (or a few that belong together); its views, serializers and services share
  the name where they exist.
- `base.py` holds what several files of the package share (constants, small helpers). Nothing else goes there.
- `__init__.py` re-exports every public name, so imports stay short and don't change when code moves
  between files: `from apps.commerce.sales.services import SalesService`, `from . import views`, and the
  dotted `view=` paths in manifests.
- Inside a package, import siblings by file (`from .base import ZERO`) and the app by `..`
  (`from ..models import SalesOrder`, `from ..services import SalesService`).
- New resource: add the file, then add its names to `__init__.py`.

Shared code in `common/`:

| File | What it does |
|---|---|
| `models.py` | `BaseModel` (UUID id, timestamps), `DocumentSequence` |
| `permissions.py` | `AccessPermission`, `IsStaff`, `IsCustomer`, `IsVendor`, `IsAdmin` |
| `sequences.py` | `next_number()` |
| `phone.py` | `normalize_phone()` |
| `exceptions.py` | one error format |
| `testing.py` | test factories |

Audit logging lives in `apps/core/audit/` and `notify_roles()` in `apps/core/notifications/services/`.

---

## 11. Organizations (multi-company)

Several companies of one group share one installation and one database. Each row of every business
table carries its `organization`; code never filters by it by hand.

**How a request gets its organization** (`apps/core/organizations/middleware.py`):

| Request | Organization |
|---|---|
| API call with a login token | the token's `org` claim (set at sign-in / switch); must still be openable, else 403 `{"organization_access": false}` |
| Scanner device (`X-Machine-Key`) | its machine's |
| No login, `X-Organization: <slug>` | that company (public pages: portal sign-up, its name) |
| Django admin (session) | the user's last organization |
| Anything else | none: no business rows at all (fail closed) |

**Rules for code** (`common/tenancy.py`):

- **Business models extend `TenantModel`** (or `TenantMixin` with `models.Model`). The `organization`
  column fills itself from the current organization; saving with none, or into another, raises
  `NoOrganization`.
- **Queries are filtered when the SQL is made** (`TenantQuery`), for the organization of that moment.
  So `queryset = Product.objects.all()` on a view class is safe, and subqueries are filtered too.
  `update()` / `delete()` are filtered as well. `Model._base_manager` is **not** filtered: use it only
  for a lookup across organizations you mean (e.g. a machine key).
- **Unique per organization**: `UniqueConstraint(fields=['organization', 'code'])`, never `unique=True`
  on a business field. `common.serializers.ModelSerializer` (every app uses it) checks these within the
  organization, so a duplicate is a normal 400.
- **Outside a request** (commands, the shell, threads) nothing is chosen: wrap the work in
  `with use_organization(org):`. Management commands extend `common.commands.OrganizationCommand`
  (`--org`). A new thread starts with no organization: pass it in.
- **Document numbers** count per organization (`common/sequences.py`) and use the organization's own
  prefix when it set one.
- **A new organization's starter data**: each app subscribes `install()` from its `starter.py` to the
  `tenancy.organization_created` event (`tenancy.setup_completed` when the wizard finishes), so a new
  module brings its own defaults without the tenancy app knowing about it.
- **Users are global, memberships are per organization**: `user.user_type`, `user.role`,
  `user.customer_profile`… answer for the current organization (`Membership`); superusers are platform
  admins (admin everywhere). Customer / supplier / employee records link to a login once per organization.
- **Tests** run inside the first organization (`common.testing.TenantTestRunner`); `api(user, org)` signs
  in with a real token for `org`, `make_organization()` makes another one with its starter data.
  A `TransactionTestCase` needs `serialized_rollback = True` (the first organization comes from a migration).

