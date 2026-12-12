# ERP API Tests — REST Client Files

> **Tool:** [VS Code REST Client](https://marketplace.visualstudio.com/items?itemName=humao.rest-client) (`humao.rest-client`)  
> **Alternative:** JetBrains HTTP Client (works natively in IntelliJ / PyCharm / WebStorm)

---

## 📁 File Structure

```
api_tests/
├── 00_config.http          ← Shared variables reference (read this first)
├── 01_auth.http            ← Authentication (login, register, JWT, roles, users)
├── 02_warehouse.http       ← Warehouses CRUD
├── 03_products.http        ← Categories, Products, Inventory, Low-stock alerts
├── 04_purchases.http       ← Suppliers, Purchase Orders, Payments
├── 05_sales.http           ← Customers, Sales Orders, Payments, Status workflow
├── 06_manufacturing.http   ← Bill of Materials, Production runs, Cost summary
├── 08_collection.http      ← Due Collections, Customer Dues
├── 09_auth_portal.http     ← Logins (employee/customer/vendor), logout, activity logs, notifications, portals
├── 10_inventory_purchase_sales_ops.http ← Ledger, adjustments, transfers, GRN, returns, cancel, customer ledger
├── 12_production_reports.http ← Costing, machine scanning, live dashboard, mismatch log, reports
├── 13_organizations.http   ← Companies: switch, settings, setup wizard, platform admin list
├── 14_accounting_hr_payroll.http ← Ledger statements, chart of accounts, journals, HR (employees, attendance, leave), payroll
└── README.md               ← This file
```

The numbering has gaps (07 and 11 no longer exist); the file names are kept so links and habits do not break.

---

## 🚀 Quick Start

### Step 1 — Install Extension
In VS Code open Extensions (`Ctrl+Shift+X`) → search **REST Client** → Install.

### Step 2 — Start the Server
```bash
cd backend            # the folder with manage.py
python manage.py runserver 8003
```

### Step 3 — Login & Copy Token
Open **`01_auth.http`** → click **Send Request** above the `POST /auth/login/` block.  
Copy the `access` value from the response.

### Step 4 — Paste Token
Either:
- **Per-file:** Replace `YOUR_ACCESS_TOKEN_HERE` in the `@token` variable at the top of each file.
- **Global (recommended):** Create `.vscode/settings.json` in the project root:

```json
{
  "rest-client.environmentVariables": {
    "local": {
      "token": "PASTE_YOUR_TOKEN_HERE",
      "baseUrl": "http://127.0.0.1:8003/api/v1",
      "authUrl": "http://127.0.0.1:8003/api/v1/auth"
    }
  }
}
```
Then select environment via `Ctrl+Shift+P` → **Rest Client: Switch Environment** → `local`.

---

## 🗺️ API Endpoint Map

### 🔐 Auth  `api/v1/auth/`
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/auth/login/` | Login → returns `access` + `refresh` tokens |
| POST | `/auth/register/` | Public **customer** sign-up (role is ignored) |
| POST | `/auth/refresh/` | Refresh access token |
| POST | `/auth/logout/` | Blacklist refresh token |
| GET/PATCH | `/auth/profile/` | My profile (any account type) |
| POST | `/auth/change-password/` | Change my password |
| GET | `/auth/my-activity/` | My login history / actions |
| POST | `/auth/users/{id}/reset-password/` | Admin resets a password |
| GET | `/auth/users/{id}/activity/` | One user's activity |
| GET | `/auth/users/` | List all users |
| CRUD | `/auth/users/{id}/` | User detail |
| CRUD | `/auth/roles/` | Role management |
| GET | `/auth/audit-logs/` | Audit trail of every write by employees, customers, vendors (+ logins) |
| GET | `/notifications/` | My notifications · `/unread-count/` · `POST /{id}/read/` · `POST /read-all/` |

### 🏭 Warehouse  `api/v1/warehouses/`
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/warehouses/` | List all |
| POST | `/warehouses/` | Create |
| CRUD | `/warehouses/{id}/` | Detail / Update / Delete |

### 📦 Products  `api/v1/`
| Method | Endpoint | Description |
|--------|----------|-------------|
| CRUD | `/categories/` | Category tree (supports parent) |
| CRUD | `/products/` | Product catalogue |
| CRUD | `/inventory/` | Stock per warehouse (POST = opening stock; quantity read-only after) |
| GET | `/products/{id}/ledger/` · `/products/{id}/pricing/` | Stock movements · price tiers |
| GET | `/inventory-ledger/` | Every stock in/out with running balance |
| GET/POST | `/stock-adjustments/` | Stock count / damage / loss |
| GET/POST | `/stock-transfers/` | Transfer → `/dispatch/` → `/receive/` (`/cancel/`) |
| GET | `/monthly-stock-closings/` | Saved month-end stock snapshots |
| GET | `/low-stock-alerts/` | Low stock alerts (`POST /{id}/resolve/`), auto-resolve on restock |

### 🛒 Purchases  `api/v1/`
| Method | Endpoint | Description |
|--------|----------|-------------|
| CRUD | `/suppliers/` | Supplier management |
| GET/POST | `/purchase-orders/` | List / Create PO |
| GET | `/purchase-orders/{id}/` | PO detail with items |
| POST | `/purchase-orders/{id}/approve/` | Draft → Ordered |
| PATCH/DELETE | `/purchase-orders/{id}/` | Edit / delete drafts only |
| POST | `/purchase-orders/{id}/receive/` | Receive all or part (GRN, weighted average cost) |
| GET | `/purchase-orders/{id}/receipts/` | Goods receipts |
| GET/POST | `/purchase-orders/{id}/returns/` | Purchase returns |
| POST | `/purchase-orders/{id}/cancel/` | Cancel draft / ordered PO |
| POST | `/purchase-orders/{id}/make-payment/` | Record payment (≤ balance) |
| POST | `/purchase-orders/{id}/receive-refund/` | Supplier refunds us |
| GET | `/purchase-orders/{id}/payments/` | Payment history |
| GET | `/goods-receipts/` · `/purchase-returns/` | All GRNs / returns |
| POST | `/suppliers/{id}/create-login/` | Vendor portal login (`/disable-login/`, `/enable-login/`) |
| GET | `/suppliers/{id}/statement/` | Purchased / returned / paid / payable |

### 💰 Sales  `api/v1/`
| Method | Endpoint | Description |
|--------|----------|-------------|
| CRUD | `/customers/` | Customer management |
| GET/POST | `/sales-orders/` | List / Create sales order (optional `payment {amount, method}` and `customer {phone, name}` instead of `customer_id`; `unit_type` piece / pack / carton) |
| POST | `/sales-orders/{id}/confirm/` | Draft → Confirmed (deducts stock) |
| POST | `/sales-orders/{id}/ship/` | Confirmed → Shipped |
| POST | `/sales-orders/{id}/deliver/` | Shipped → Delivered |
| POST | `/sales-orders/{id}/cancel/` | Cancel, stock goes back |
| GET/POST | `/sales-orders/{id}/returns/` | Sales return / refund |
| GET | `/sales-orders/{id}/invoice/` | Invoice data |
| POST | `/sales-orders/{id}/make-payment/` | Record payment (≤ balance) |
| GET | `/sales-orders/{id}/payments/` | Payment history |
| GET | `/sales-returns/` | All sales returns |
| GET | `/customers/lookup/?phone=` | Find a customer by phone |
| GET | `/customers/{id}/ledger/` · `/statement/` | Customer ledger and due summary |
| GET | `/customer-ledger/` | All customer ledger entries |
| POST | `/customers/{id}/create-login/` | Customer portal login |

### ⚙️ Manufacturing  `api/v1/`
| Method | Endpoint | Description |
|--------|----------|-------------|
| CRUD | `/bom/` | Bill of Materials |
| POST | `/bom/{id}/add-cost-component/` | Add labor/packaging/machine cost |
| POST | `/bom/produce/` | Bulk production without scans (supervisor, flagged) |
| GET | `/bom/{id}/check-availability/` | Material shortages / max producible |
| GET | `/production-batches/` · `/cost-summary/` | Batches, cost per source, weighted average |
| CRUD | `/machines/` | Machines (+ scanner api_key) |
| POST | `/production-runs/start/` | Start a machine run |
| POST | `/production-runs/scan/` | Scan finished piece → +1 count, +1 stock |
| POST | `/production-runs/{id}/manual-entry/` | Supervisor manual entry (flagged) |
| POST | `/production-runs/{id}/close/` | Close with physical count |
| GET | `/production/live/` | Live dashboard: per machine / operator per minute & hour |
| GET | `/production-mismatches/` | Mismatch log (`POST /{id}/resolve/`) |

### 💵 Collection  `api/v1/`
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET/POST | `/collections/` | Due collections (`?today=true`); a collection is the payments sharing one `COL-0001` number; oldest unpaid order first unless `sales_order_id` is given |
| GET | `/collections/{COL-0001}/` | One collection by its number, with the orders it paid (`allocations`) |
| GET | `/collections/due-orders/?customer=` | A customer's unpaid orders with products |
| GET | `/collections/today-summary/` | Today's totals by method & collector |
| GET | `/collections/customer-dues/` | All customers with outstanding dues |

### 📊 Reports  `api/v1/reports/`
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/reports/dashboard/` | Home screen numbers |
| GET | `/reports/sales/` | `?date_from&date_to&group_by=day\|product\|customer\|channel\|staff` |
| GET | `/reports/purchases/` | `?group_by=supplier\|product\|day` |
| GET | `/reports/profit-loss/` | Revenue, COGS (weighted average), gross & net profit |
| GET | `/reports/tax-summary/` | Sales tax by rate for a period, with what the ledger says was collected and is still owed |
| GET | `/reports/stock-valuation/` | Stock × average cost |
| GET/POST | `/reports/stock-ledger/` | Monthly opening + in − out = closing (POST saves month-end) |
| GET | `/reports/receivables/` · `/reports/payables/` | Dues with 0-30/31-60/61-90/90+ aging |
| GET | `/reports/production/` | Output and cost by machine, operator, source |
| GET | `/reports/expenses/` | Expenses by category / day / warehouse / payee / method |
| GET | `/reports/headcount/` · `/reports/attendance-summary/` · `/reports/payroll-summary/` | People reports |
| GET | `/reports/trial-balance/` · `/income-statement/` · `/balance-sheet/` · `/ledger-check/` | Ledger statements (accountant) |

### 📒 Accounting  `api/v1/`
| Method | Endpoint | Description |
|--------|----------|-------------|
| CRUD | `/accounting/accounts/` | Chart of accounts (`/{id}/ledger/` = one account's entries) |
| GET/PATCH | `/accounting/mappings/` | Which account automatic posting uses for each purpose |
| GET/POST | `/accounting/journal-entries/` | Journal (automatic entries + manual ones); `POST /{id}/reverse/` for manual ones |
| GET/POST | `/accounting/fiscal-years/` (`POST /{id}/close/`, `/{id}/reopen/`) | Financial years; closing moves the profit to retained earnings and locks the books to the last day |

### 👥 HR  `api/v1/hr/`
| Method | Endpoint | Description |
|--------|----------|-------------|
| CRUD | `/hr/departments/` · `/designations/` · `/shifts/` · `/holidays/` · `/leave-types/` | HR lists |
| GET/POST/PATCH | `/hr/employees/` | Employees (`/{id}/leave-company/`, `/rejoin/`, `/leave-balances/`) |
| GET | `/hr/attendance/` | Daily attendance; `POST /mark/`, `/check-in/`, `/check-out/`, `/close-day/` |
| GET/POST | `/hr/leave-requests/` | Leave; `POST /{id}/approve/` · `/reject/` · `/cancel/` |
| GET/POST | `/hr/me/` · `/hr/me/check-in/` · `/hr/me/check-out/` · `/hr/me/leave-requests/` | Self-service for the logged-in employee |

### 💼 Payroll  `api/v1/payroll/`
| Method | Endpoint | Description |
|--------|----------|-------------|
| CRUD | `/payroll/components/` · `/salaries/` · `/piece-rates/` | Salary components, salary structures, piece rates |
| GET/POST | `/payroll/advances/` | Salary advances (paid when created, recovered from payslips) |
| GET/POST | `/payroll/runs/` | Monthly run (`{"month": "YYYY-MM"}`); `/{id}/recalculate/` · `/approve/` · `/pay/` |
| GET | `/payroll/payslips/` | Payslips; `POST /{id}/lines/` adds a bonus / fine to a draft |
| GET | `/payroll/me/payslips/` | My own payslips |

### 💳 Money  `api/v1/`
| Method | Endpoint | Description |
|--------|----------|-------------|
| CRUD | `/money-accounts/` | Cash boxes, bank accounts, wallets |
| GET/POST | `/money-transfers/` | Move money between own accounts |
| GET | `/treasury/balances/` · `/treasury/cash-book/` | Balances; one account's movements |
| GET/POST | `/treasury/statement-lines/` (`import/`, `{id}/match/`, `{id}/unmatch/`) · `/treasury/reconciliation/` | Import a bank statement and reconcile it with the books |
| GET/POST | `/expenses/` · `/expense-categories/` | Expenses (`POST /{id}/void/`) |

### 🧑‍💼 Portals  `api/v1/portal/`
Customer login: `customer/profile/`, `customer/statement/`, `customer/ledger/`, `customer/payments/`,
`customer/catalog/`, `customer/warehouses/`, `customer/orders/` (list, place, `/{id}/invoice/`, `/{id}/cancel/`).

Vendor login: `vendor/profile/`, `vendor/statement/`, `vendor/payments/`,
`vendor/purchase-orders/` (list, `/{id}/acknowledge/`, `/{id}/receipts/`, `/{id}/returns/`).

---

## 👥 Roles

| Role | Can do |
|------|--------|
| admin / superuser | Everything, incl. users, roles, audit logs |
| manager | Everything except user/role admin |
| sales | Customers, sales orders, collections |
| purchase | Suppliers, purchase orders, returns |
| warehouse | Products, stock, adjustments, transfers, receiving, BOM |
| accountant | Payments, expenses, collections, ledger and reports; approves and pays payroll |
| hr | Employees, attendance, leave, salary structures, payroll runs (prepares; cannot approve or pay) |
| collector | Due collections, customer dues |
| supervisor | Machines, runs, bulk production, manual entry, mismatch log |
| operator | Start runs and scan finished products |

Customers and vendors can only use `/auth/*` and their `/portal/*` endpoints.

---

## 🔒 Authentication

Every write request is recorded in the audit log (who, what, IP, status code), as are logins and failed logins.

All endpoints (except login/register/refresh) require:
```
Authorization: Bearer <access_token>
```
Tokens expire — use `/auth/refresh/` to get a new access token.

---

## 🔄 Typical Workflow

```
1. Register/Login  →  get JWT token
2. Create Warehouse
3. Create Category → Create Products
4. Create Supplier → Create Purchase Order → Approve → Receive Goods
5. Create Customer → Create Sales Order → Confirm → Ship → Deliver → Payment
6. Manufacturing:   Create BOM → Produce (batch)
7. Counter sale:    Create Sales Order (with payment) → Confirm
8. Collection:      Record Collection → Check Customer Dues
9. HR & payroll:    Employee → Attendance → Leave → Salary → Payroll Run → Approve → Pay
10. Ledger:         Trial Balance → Income Statement → Balance Sheet → Ledger Check
```

---

## 💡 Tips

- **`###`** separates requests in REST Client — click "Send Request" above each block.
- **Filters** go in query string: `GET /sales-orders/?status=draft&payment_status=unpaid`
- **UUIDs** — after creating a resource, copy its `id` to the `@variable` at the top of the file.
- **`__all__`** fields: Supplier, Customer, Warehouse — all model fields are exposed.
