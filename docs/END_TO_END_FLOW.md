# End-to-End Flow — from product setup to reports

This guide follows **one product through the whole system**, as the admin and staff would do it:

> set up → buy raw material → produce on the machine (scanning) → move to the shop →
> sell at the counter and wholesale → collect dues → close the day → reports → payroll and the ledger

Every step shows **who** does it, **where** (API or admin screen), and **what changes**
(stock, cost, customer due, cash). The numbers carry through from step to step, so you can
check every result yourself.

API paths start with `/api/v1`. Full request bodies are in [`api_tests/`](../api_tests/README.md).
Module details are in the main [README](../README.md). How everything connects is in
[ARCHITECTURE.md](ARCHITECTURE.md); collection and daily closing in [COLLECTION.md](COLLECTION.md); money in
[MONEY_FLOW.md](MONEY_FLOW.md); people, payroll and the ledger in [HRM_FLOW.md](HRM_FLOW.md).

```mermaid
flowchart LR
    A[0. Setup<br/>users, warehouses,<br/>products, supplier, customer] --> B[1. Purchase<br/>raw material]
    B --> C[2. Production<br/>machine scanning]
    C --> D[3. Transfer<br/>factory → shop]
    D --> E[4. Counter sales<br/>sales orders]
    D --> F[5. Wholesale order<br/>customer portal]
    E --> G[6. Collection<br/>of dues]
    F --> G
    G --> H[7. Daily closing]
    H --> I[8. Reports &<br/>monthly stock]
    I --> J[9. Payroll &<br/>ledger statements]
```

---

## The example business

| | |
|---|---|
| Product | **Bottle 500ml** (`BTL-500`), made on a machine |
| Raw materials | **PET resin** (kg) and **bottle caps** (pcs) |
| Warehouses | **FAC** (factory) and **SHOP** (Dhaka shop) |
| Supplier | **Resin Traders** |
| Customers | **Rahim Store** (wholesale, buys on due) and walk-in customers |
| Prices (SRS) | Retail **3.00** per piece · Wholesale **2.50** (10+ pcs) · Pack of 10 = **25.00** · Carton of 100 = **240.00** |

---

## Step 0 — Setup (one time)

### 0.1 Users and roles — *Admin*

| Where | `POST /auth/users/` or **Admin › Accounts › Users** |
|---|---|

Create one login per staff member and give each a role:

| Person | Role | Will do |
|---|---|---|
| Karim | warehouse | products, stock, transfers |
| Nasir | purchase | supplier, purchase orders |
| Majed | operator | runs the machine, scans bottles |
| Shahadat | supervisor | machines, manual entries, mismatches |
| Rafi | sales | counter sales, wholesale orders |
| Babul | collector | collects dues in the market |
| Jamal | accountant | payments, daily closing, reports |

> Quick demo: `python manage.py seed_all` creates a small paper and stationery shop (owner, manager, seller, products, orders).

### 0.2 Warehouses — *Admin / warehouse*

`POST /warehouses/` → **FAC** (Factory) and **SHOP** (Dhaka shop).

### 0.3 Catalog: category and products — *warehouse*

`POST /categories/` → "Bottles".

`POST /products/` — the two raw materials:

| SKU | Name | type | unit | min_stock_level |
|---|---|---|---|---|
| PET-RESIN | PET Resin | raw | kg | 50 |
| CAP-28 | Bottle cap | raw | pcs | 500 |

…and the finished product:

```json
{
  "sku": "BTL-500", "name": "Bottle 500ml", "type": "finished", "category": "<Bottles id>",
  "unit": "pcs",
  "barcode":        "8900000000011",   // printed on each bottle  → scanned in production (1 piece)
  "pack_barcode":   "8900000000103",   // printed on the pack of 10 → 1 pack
  "carton_barcode": "8900000001001",   // printed on the carton of 100
  "retail_price": "3.00",
  "wholesale_price": "2.50", "wholesale_min_qty": 10,
  "pack_size": 10,   "pack_price": "25.00",
  "carton_size": 100, "carton_price": "240.00",
  "tax_rate": "0", "min_stock_level": 200
}
```

You do **not** enter a cost price for BTL-500. The system calculates it from production
(weighted average).

### 0.4 Supplier and customer — *purchase / sales*

- `POST /suppliers/` → Resin Traders (`SUP-001`).
  Optional vendor login: `POST /suppliers/{id}/create-login/`.
- `POST /customers/` → Rahim Store, `type: wholesale`, `credit_limit: 5000`.
  Optional portal login: `POST /customers/{id}/create-login/`.
- Un-named cash buyers: send `customer: {phone, name}` (the customer is created on the spot, Step 4.4) or create one shared
  record with `customer_code: "WALK-IN"`, which is never written to the customer ledger (so sell to it for full payment only).

### 0.5 Recipe (BOM) and machine — *supervisor / warehouse*

`POST /bom/` for BTL-500. Per bottle:

| Line | Amount | Basis |
|---|---|---|
| PET resin | 0.02 kg | material (taken from stock) |
| Bottle cap | 1 pc | material (taken from stock) |
| Coating / chemical | 0.30 | per unit |
| Labor | 0.20 | per unit |
| Electricity | 0.10 | per unit |
| Packaging | 0.20 | per unit |

`POST /machines/` → machine **M-01** in FAC, default BOM = BTL-500.
The response contains an **api_key** for a scanner device that has no user login.

✅ **After setup:** no stock, no money moved. Everything is ready.

---

## Step 1 — Buy raw material (Purchase)

### 1.1 Create and approve the purchase order — *Nasir (purchase)*

`POST /purchase-orders/` (warehouse **FAC**):

| Item | Qty | Unit cost | Total |
|---|---|---|---|
| PET resin | 100 kg | 50.00 | 5,000 |
| Bottle cap | 2,000 pcs | 0.20 | 400 |
| | | **PO total** | **5,400** |

Status **draft** → `POST /purchase-orders/{id}/approve/` → **ordered**.
A draft can still be edited (`PATCH`); after approval it can't.

### 1.2 Supplier confirms — *Resin Traders (vendor portal)*

The vendor logs in and sees the PO in `GET /portal/vendor/purchase-orders/`, then
`POST …/{id}/acknowledge/` with a note such as "delivering Monday".

### 1.3 Receive the goods — *Karim (warehouse)*

The first truck brings 60 kg resin and all the caps:

`POST /purchase-orders/{id}/receive/` with `items: [{item_id: resin, quantity: 60}, {item_id: caps, quantity: 2000}]`
→ status **partially_received**, goods receipt **GRN-0001** created.

The second truck brings the remaining 40 kg:
`POST /purchase-orders/{id}/receive/` with an empty body (receive everything pending)
→ status **received**, **GRN-0002**.

| What changes | Value |
|---|---|
| FAC stock | resin **100 kg**, caps **2,000** |
| Average cost | resin **50.00**, caps **0.20** |
| Inventory ledger | 3 "purchase" lines |
| Owed to supplier | **5,400** |

> Bad goods? `POST /purchase-orders/{id}/returns/` sends them back. Stock goes down and the
> amount owed goes down.

### 1.4 Pay the supplier — *Jamal (accountant)*

`POST /purchase-orders/{id}/make-payment/` with `{ "amount": 3000, "method": "bank_transfer" }`
→ payment status **partial**, balance **2,400**. Paying more than the balance is refused.

---

## Step 2 — Produce on the machine (scanning)

### 2.1 Morning shift: Majed's batch — *Majed (operator)*

`POST /production-runs/start/` with `{ "machine_id": "<M-01>", "source_name": "Majed", "target_quantity": 1000 }`
→ run **RUN-0001** (status *running*), batch **BATCH-0001**.

Each finished bottle that comes off the machine is scanned:

```
POST /production-runs/scan/   { "run_id": "<RUN-0001>", "code": "8900000000011" }
   — or from the scanner device —
POST /production-runs/scan/   header X-Machine-Key: <api_key>   { "code": "8900000000011" }
```

**Every scan instantly:**
1. adds **+1** to the run count
2. adds **+1 BTL-500** to FAC stock
3. takes **0.02 kg resin + 1 cap** out of FAC stock
4. records the cost of that bottle

Cost of one Majed bottle:

| | |
|---|---|
| Resin 0.02 kg × 50 | 1.00 |
| Cap | 0.20 |
| Coating + labor + electricity + packaging | 0.80 |
| **Cost per bottle** | **2.00** |

**Live screen** for the office or factory, `GET /production/live/` (or **Admin › Reports › Live Production**):
bottles per minute / per hour for each machine and operator, last scan time, idle/producing.

### 2.2 Something went wrong — *Shahadat (supervisor)*

| Problem | What happens |
|---|---|
| Wrong product scanned | Rejected (409); a *wrong_product* mismatch is logged |
| Same QR serial scanned twice | Rejected (409); a *duplicate_scan* mismatch is logged |
| Scanner was off, 5 bottles not scanned | Only the supervisor can add them: `POST /production-runs/{id}/manual-entry/` with `{ "quantity": 5, "reason": "scanner off 10:00-10:05" }`. The stock is added **and** a *manual_entry* mismatch is logged |
| Raw material ran out but the machine kept going | Bottles are still counted; a *material_shortage* mismatch is logged |

All flags appear in `GET /production-mismatches/`, and the supervisor gets a notification.
They mark each one checked with `POST /production-mismatches/{id}/resolve/`.

### 2.3 Close the run — *Majed*

Total = 995 scanned + 5 manual = **1,000**.
`POST /production-runs/{id}/close/` with `{ "counted_quantity": 1000 }`.
If the physical count were different (e.g. 990), a *count_mismatch* would be logged.

### 2.4 Evening shift: Shahadat's batch at a different cost

The same product sometimes costs more, for example when the resin comes from a dearer source.
Start the run with a different source and its own raw-material cost:

```json
POST /production-runs/start/
{ "machine_id": "<M-01>", "source_name": "Shahadat", "cost_overrides": { "raw_material": "1.80" } }
```

500 bottles are scanned. Cost per bottle = 1.80 + 0.80 = **2.60**.

### 2.5 Weighted average cost (automatic)

```
(1,000 × 2.00  +  500 × 2.60) / 1,500  =  3,300 / 1,500  =  2.20
```

BTL-500 cost price is now **2.20**. Every sale from now on uses 2.20 to calculate profit.
`GET /production-batches/cost-summary/` shows each source's cost and the average.

| After production | FAC stock |
|---|---|
| BTL-500 | **1,500** (avg cost 2.20) |
| PET resin | 100 − 1,500 × 0.02 = **70 kg** |
| Caps | 2,000 − 1,500 = **500** |

> **No machine?** A supervisor can enter a whole batch at once with `POST /bom/produce/`.
> It is always flagged as *no_scan_entry* in the mismatch log, because the stock changed without scans.

---

## Step 3 — Move stock from the factory to the shop

*Karim (warehouse)*

```json
POST /stock-transfers/
{ "from_warehouse_id": "<FAC>", "to_warehouse_id": "<SHOP>",
  "items": [ { "product_id": "<BTL-500>", "quantity": 800 } ] }
```

`POST /stock-transfers/{id}/dispatch/` → FAC **−800** (goods are on the truck, status *in_transit*)
`POST /stock-transfers/{id}/receive/` → SHOP **+800** (status *received*)

| BTL-500 | FAC | SHOP |
|---|---|---|
| Stock | **700** | **800** |

> Stock count, damage or expiry: `POST /stock-adjustments/` (with `adjusted_at`, the date and time it happened, which is mandatory) with `counted_quantity` (set to the counted
> number) or `quantity_change` (e.g. −3 broken).

---

## Step 4 — Sell at the shop counter (sales orders)

*Rafi (sales) at SHOP*

A counter sale is an ordinary sales order, made and confirmed in two calls. Nothing special happens at the
counter: the order, its payment, the stock and the customer's due all go through the same code as a wholesale
order, so the numbers are the same everywhere.

1. `POST /sales-orders/` creates the draft **with the price worked out** (retail, wholesale or pack / carton
   price) and, in the same request, records the money the customer hands over (`payment`).
2. `POST /sales-orders/{id}/confirm/` takes the stock out of SHOP and puts any unpaid part on the customer's due.

Retail customers' orders are numbered `RET-0001`, …; wholesale and distributor customers' `SO-0001`, ….
Optional afterwards: `ship/` and `deliver/` (a counter sale usually stays *confirmed*).

> **Customer for a cash sale.** Use a registered customer, or send `customer: {phone, name}` (§4.5). For
> un-named cash buyers, create a shared record once with `customer_code: "WALK-IN"`: it is never written to the
> customer ledger, so **take such a sale in full**: an unpaid part would be tracked nowhere. It also can't be
> credited on a return.

### 4.1 Sale 1 — walk-in buys 3 loose bottles

The customer gives 20 tk; the order is 9.00 and the seller gives 11.00 back by hand (the system records only what
is kept).

```json
POST /sales-orders/
{ "customer_id": "<WALK-IN>", "warehouse_id": "<SHOP>",
  "items": [ { "product_id": "<BTL-500>", "quantity": 3, "unit_type": "piece" } ],
  "payment": { "amount": "9.00", "method": "cash" } }
```

→ `RET-0001`, total **9.00**, `unit_price` 3.00 (retail, fewer than 10), profit 9.00 − 3 × 2.20 = **2.40** (after
confirm). Then `POST /sales-orders/{id}/confirm/`.
A payment **larger than the order total is refused**, which is why the amount is 9.00, not 20.

### 4.2 Sale 2 — walk-in buys 1 pack

`"items": [{ "product_id": "<BTL-500>", "quantity": 1, "unit_type": "pack" }]`, `payment` 25.00 cash →
price **25.00** (the pack price; 2.50 per bottle). Profit 25 − 10 × 2.20 = **3.00**.

> If a customer takes 10 **loose** bottles, they also get the wholesale price automatically
> (`wholesale_min_qty = 10`). The pack / carton barcodes printed on the goods are for scanning in production and
> stock work; at the counter you simply choose the unit.

### 4.3 Sale 3 — Rahim Store takes 2 cartons, pays part, rest on due

```json
POST /sales-orders/
{ "customer_id": "<Rahim Store>", "warehouse_id": "<SHOP>",
  "items": [ { "product_id": "<BTL-500>", "quantity": 2, "unit_type": "carton" } ],
  "payment": { "amount": "200", "method": "cash" } }
```

→ `SO-0001`, total **480.00** (2 × 240), paid 200, **due 280.00**. Profit 480 − 200 × 2.20 = **40.00**.
The credit limit is checked at **confirm**: Rahim's ledger (−200 for the payment) + 480 = 280 ≤ 5,000 ✔.
After confirm his ledger shows **280** due.

> Due (baki) needs a registered customer: the shared `WALK-IN` record is never written to the ledger, so an unpaid
> part on a walk-in sale would not be tracked anywhere. Take walk-in sales in full.

### 4.4 A new buyer gives their phone number

Instead of `customer_id`, send the phone and name:

```json
"customer": { "phone": "01712345678", "name": "Karim Mia" }
```

- **Phone already known** (typed in any format: `01712…`, `+880 1712…`): that customer is used.
- **Phone not known:** a customer is **created automatically** (`CUS-0007`, `auto_created = true`).
- An auto-created customer must **pay in full**. To allow due (baki), staff set a credit limit
  (`PATCH /customers/{id}/` with `credit_limit`) or turn on the feature *Due for customers added at checkout*.
- If Karim later signs up in the customer portal with the same phone, his login is linked to this
  record and he sees all his earlier purchases.

To check before selling: `GET /customers/lookup/?phone=01712345678`.

### 4.5 Other counter needs

| Need | API |
|---|---|
| Customer brings an item back | `POST /sales-orders/{id}/returns/`: stock back, money back by the chosen method ([CUSTOMER_RETURNS.md](CUSTOMER_RETURNS.md)) |
| Customer goes to the ATM, keep the cart | Leave the order as a **draft**; edit it with `PATCH /sales-orders/{id}/`, then confirm |
| Customer pays an old due at the counter | `POST /collections/` with `"source": "office"` ([COLLECTION.md](COLLECTION.md)) |
| Part payment later on one order | `POST /sales-orders/{id}/make-payment/` |
| Take 100 tk out of the drawer for delivery | Record an **expense**, or a **money transfer** to another account ([MONEY_FLOW.md](MONEY_FLOW.md) §4) |
| Print the memo | `GET /sales-orders/{id}/invoice/` (`sold_by` is the staff member who made the order) |
| How much sold so far? | `GET /reports/sales/?group_by=staff` or `GET /reports/dashboard/` |

### 4.6 End of the day

The day is closed **per warehouse** in Step 7 by the accountant. Cash in the drawer should be: 9 + 25 + 200 = **234**
(the opening float is not counted).

| After the counter sales | |
|---|---|
| SHOP stock | 800 − 3 − 10 − 200 = **587** |
| Sales | **514.00** (cash 234, due 280) |

---

## Step 5 — Wholesale order from the customer portal

### 5.1 Customer places the order — *Rahim Store (customer login)*

- `GET /portal/customer/catalog/` shows Rahim's prices: **2.50 per bottle** (wholesale customer).
  Cost and profit are never shown to customers.
- `POST /portal/customer/orders/` with `{ "warehouse_id": "<SHOP>", "items": [{ "product_id": "<BTL-500>", "quantity": 300 }] }`
  → order **SO-0002**, total **750.00**, status **draft**.

> Staff can also create the same order themselves: `POST /sales-orders/`.

### 5.2 Shop confirms and delivers — *Rafi (sales)*

`POST /sales-orders/{id}/confirm/`:
- credit limit check: 280 + 750 = 1,030 ≤ 5,000 ✔
- SHOP stock 587 − 300 = **287**
- Rahim Store's ledger **+750** → due **1,030**
- profit 750 − 300 × 2.20 = **90.00**

`POST /sales-orders/{id}/ship/` (carrier, tracking no.) → `POST /sales-orders/{id}/deliver/`.
Invoice: `GET /sales-orders/{id}/invoice/` (the customer sees the same one in the portal).

> Customer changed their mind before delivery? `POST /sales-orders/{id}/cancel/` puts the stock back
> and removes the due. After delivery, use a return: `POST /sales-orders/{id}/returns/`. Steps and rules: [CUSTOMER_RETURNS.md](CUSTOMER_RETURNS.md).

---

## Step 6 — Collect the due (next day)

*Babul (collector) visits Rahim Store in the market and receives 700 tk by bKash*

```json
POST /collections/
{ "customer_id": "<Rahim Store>", "amount": "700", "method": "mobile_banking", "reference": "bKash TrxID 8H2K..." }
```

The system pays off the **oldest dues first**:

| Order | Due before | Paid now | Due after |
|---|---|---|---|
| SO-0001 (2 cartons) | 280 | 280 | 0 |
| SO-0002 | 750 | 420 | 330 |
| **Rahim Store total** | **1,030** | **700** | **330** |

Rahim Store's **customer ledger** (`GET /customers/{id}/ledger/`, also in the customer portal):

| Date | Entry | Debit | Credit | Balance |
|---|---|---|---|---|
| Day 1 | Cash paid when SO-0001 was made | | 200 | −200 (advance) |
| Day 1 | SO-0001 confirmed | 480 | | 280 |
| Day 1 | SO-0002 confirmed | 750 | | 1,030 |
| Day 2 | Collection (bKash) | | 280 | 750 |
| Day 2 | Collection (bKash) | | 420 | 330 |

> Amounts larger than the due are refused. A customer paying at the shop counter is recorded with the
> same `POST /collections/` (source `office`), which goes into the same ledger. Details: [COLLECTION.md](COLLECTION.md).

---

## Step 7 — Close the day

*Jamal (accountant), at the end of each day for each shop*

```json
POST /daily-closings/close-day/
{ "date": "<day 1>", "warehouse_id": "<SHOP>", "cash_in_drawer": "234", "total_expenses": "0" }
```

> `cash_in_drawer` = the cash **counted** at closing. Expected cash is cash received − cash refunds − expenses − bank
> deposits for that warehouse and day (a float kept in the drawer is not part of it).

**Day 1 — SHOP**

| Line | Amount |
|---|---|
| Total sales | 1,264 (9 + 25 + 480 + 750) |
| Cash sales (cash + mobile) | 234 |
| Card / bank sales | 0 |
| Due sales (sold but unpaid today) | 1,030 |
| Collections of old dues | 0 |
| Expected cash / in drawer / difference | 234 / 234 / **0** |
| Total outstanding dues | 1,030 |

**Day 2 — SHOP**: collections **700** (bKash, so not in the drawer), outstanding **330**.

`GET /daily-closings/customer-dues/` lists every customer who still owes money: Rahim Store 330.

---

## Step 8 — Reports (admin, manager, accountant)

All reports are available as API (`/reports/...`) and in **Admin › Reports** with date filters.

| Report | What it shows for our example |
|---|---|
| **Dashboard** | today's sales and profit, dues 330, payable 2,400, stock value, low-stock count, production today |
| **Sales** (`group_by=product`) | BTL-500: 513 pcs, revenue 1,264.00 |
| **Profit & Loss** | revenue 1,264.00 − cost of goods 1,128.60 (513 × 2.20) = **gross profit 135.40** |
| **Stock valuation** | SHOP 287 × 2.20 = 631.40 · FAC 700 × 2.20 = 1,540.00 · resin 70 kg × 50 = 3,500.00 · caps 500 × 0.20 = 100.00 |
| **Receivables (aging)** | Rahim Store 330 (0–30 days) |
| **Payables (aging)** | Resin Traders 2,400 |
| **Production** | M-01: 1,500 (1,495 scanned + 5 manual) · Majed 1,000 @ 2.00 · Shahadat 500 @ 2.60 · 1 mismatch |

### Monthly stock ledger — "how many came in, how many went out"

`GET /reports/stock-ledger/?month=2026-10`

| Product @ Warehouse | Opening | In | Out | Closing |
|---|---|---|---|---|
| BTL-500 @ FAC | 0 | 1,500 (production) | 800 (transfer) | **700** |
| BTL-500 @ SHOP | 0 | 800 (transfer) | 513 (sales) | **287** |
| PET resin @ FAC | 0 | 100 (purchase) | 30 (production) | **70** |
| Caps @ FAC | 0 | 2,000 (purchase) | 1,500 (production) | **500** |

For the current month each row also says whether the closing figure **matches the live stock**.
On the 1st of every month the cron job `python manage.py close_stock_month` saves last month's
figures (or `POST /reports/stock-ledger/` with `{"month": "2026-10"}`).

### Low-stock alerts (automatic)

BTL-500 alert level is 200. When SHOP stock falls from 287 to 200 or below, a **low-stock alert**
is created and warehouse/purchase staff get a **notification** (`GET /notifications/`).
When stock goes back above 200 (e.g. a new transfer), the alert closes by itself.

In this example it already happened once: **caps at FAC** dropped to **500**, which is their
alert level, during production. An alert was raised and Nasir (purchase) was notified to buy more
caps. The next purchase receipt closes it.

---

## Step 9 — Month end: payroll and the ledger

### 9.1 Payroll — *Nusrat (hr) prepares, Jamal (accountant) approves and pays*

Full detail in [HRM_FLOW.md](HRM_FLOW.md). In short, for October:

1. HR keeps **employees** (with the warehouse where they work), **attendance** and approved **leave** up to date.
   Majed's check-in comes by itself when he starts a production run (feature `hr.auto_attendance`).
2. Each employee has a **salary structure**: Majed 20,000 a month (basic + allowances), Rafi 18,000.
3. Majed took a **salary advance** of 2,000 earlier, recovered 1,000 a month.
4. `POST /payroll/runs/` with `{ "month": "2026-10" }` (`PR-0001`) builds one payslip per employee:
   gross 38,000, advance recovery 1,000, **net 37,000**. HR can add a bonus or fine line to a draft payslip.
5. `POST /payroll/runs/{id}/approve/` (accountant): salaries are now owed.
6. `POST /payroll/runs/{id}/pay/`: one `salary` payment per payslip, out of the money account chosen, or the
   account of the employee's payment method at the employee's warehouse.

### 9.2 What the ledger holds — *Jamal (accountant)*

No one types debit or credit. Each event above wrote its journal entry **in the same transaction**:

| Event | Debit | Credit |
|---|---|---|
| Goods received (purchase), 5,400 | Inventory | Accounts payable |
| Supplier paid by bank, 3,000 | Accounts payable | Bank account |
| Rahim's order confirmed, 480 | Accounts receivable | Sales |
| ...and its stock leaving, 200 × 2.20 = 440 | Cost of goods sold | Inventory |
| Cash taken when the order was made, 200 | Cash drawer of SHOP | Accounts receivable |
| Collection by bKash, 280 + 420 (two payments) | Mobile wallet | Accounts receivable |
| Payroll approved | Salaries & wages 38,000 | Salaries payable 37,000 + Employee advances 1,000 |
| Salaries paid | Salaries payable 37,000 | Cash / bank / wallet |

(Production moves value between Inventory and Production in progress; the average cost of the finished bottles
comes from there.) Then:

- `GET /reports/trial-balance/`: every account's balance; **total debit = total credit** (`balanced: true`).
- `GET /reports/income-statement/?date_from=2026-10-01&date_to=2026-10-31`: sales, cost of sales, gross profit,
  operating expenses (the salaries are here), net profit.
- `GET /reports/balance-sheet/?date_to=2026-10-31`: assets, liabilities and equity.
- `GET /reports/ledger-check/`: does the ledger agree with the customer dues, the stock value and every money
  account? `all_agree: true` and every `difference` 0 = yes.

> The two profit figures are different on purpose. **Profit & Loss** (`/reports/profit-loss/`, Step 8) is built from
> sales orders and the expenses in daily closings; **Income statement** is built from the journal, so it also
> has salaries, rent paid from the bank, stock gains and losses. Use the income statement for the books.

---

## Step 10 — Checking who did what (admin)

- **Every change** made by any employee, customer or vendor is in **Admin › Accounts › Audit logs**
  (or `GET /auth/audit-logs/`): who, when, what, from which IP. Logins and failed logins are there too.
- **Every stock movement** is in **Admin › Products › Inventory ledger**, with its reference
  (GRN-0001, RUN-0001, TRF-0001, RET-0001, SO-0002 …).
- **Every due movement** is in **Admin › Sales › Customer ledger**.
- **Production problems** are in **Admin › Manufacturing › Production mismatches**.

---

## The same story from the customer's side

1. **Sign up** with `POST /auth/register/` (or the shop creates the login) → log in.
2. **See prices**: `GET /portal/customer/catalog/` — my price (retail or wholesale), in stock or not.
3. **Order**: `POST /portal/customer/orders/` → the shop confirms → goods delivered.
4. **Invoice**: `GET /portal/customer/orders/{id}/invoice/`.
5. **My dues**: `GET /portal/customer/statement/` (current due, credit left, unpaid orders).
6. **Pay** the collector or at the counter → **my ledger** `GET /portal/customer/ledger/` updates at once.

## The same story from the supplier's side

1. The shop gives them a login → **see purchase orders** `GET /portal/vendor/purchase-orders/`.
2. **Acknowledge** → deliver → see **goods receipts** and any **returns** for each PO.
3. **Payments and balance**: `GET /portal/vendor/statement/`, `GET /portal/vendor/payments/`.

---

## Summary: what each step changes

| Step | Stock | Average cost | Customer due | Supplier payable | Cash |
|---|---|---|---|---|---|
| Purchase receive | ⬆ raw material | set | | ⬆ | |
| Supplier payment | | | | ⬇ | ⬇ |
| Production scan | ⬆ finished, ⬇ raw | recalculated | | | |
| Transfer | ⬇ FAC, ⬆ SHOP | | | | |
| Counter sale (retail order) | ⬇ | used for profit | ⬆ if part unpaid | | ⬆ |
| Wholesale confirm | ⬇ | used for profit | ⬆ | | |
| Collection | | | ⬇ | | ⬆ |
| Expense / salary payment | | | | | ⬇ |
| Sales return | ⬆ | | ⬇ | | ⬇ if refunded |
| Purchase return | ⬇ | | | ⬇ | |
