# Due collection and daily closing

Plain guide: how a customer's old due (baki) is collected, and how a shop's day is closed.
Related reading: [MONEY_FLOW.md](MONEY_FLOW.md) (where the money goes) · [END_TO_END_FLOW.md](END_TO_END_FLOW.md)

---

## 1. The idea in one minute

| Thing | What it is | API |
|---|---|---|
| **Collection** (`COL-0001`) | A customer pays **old due**: one record that becomes real payments | `/collections/` |
| **Daily closing** | One warehouse / shop's money for one day, checked against the cash counted | `/daily-closings/` |
| **Customer dues** | Everyone who still owes money | `/daily-closings/customer-dues/` |

Selling is done with sales orders (`/sales-orders/`, see [END_TO_END_FLOW.md](END_TO_END_FLOW.md)). A customer
can also pay part or all of an order when it is made or later (`make-payment`). A **collection** is for the
other case: the money comes later, from the field, the office or the counter, and nobody wants to open each
order by hand.

---

## 2. Collection: old due

### 2.1 Recording it

Nothing is automatic until someone **records** the payment, because the system cannot know the customer paid.

```json
POST /collections/
{ "customer_id": "<uuid>", "amount": "1500", "method": "cash",
  "reference": "", "notes": "", "source": "field" }
```

| Field | Notes |
|---|---|
| `customer_id`, `amount`, `method` | Required. `method`: `cash`, `bank_transfer`, `cheque`, `mobile_banking`, `card` |
| `sales_order_id` | Optional. Pay **only this order**. Left out = spread over the oldest unpaid orders |
| `source` | `field` (default) or `office`. Only a label, for filtering |
| `reference`, `notes` | Free text (bKash TrxID, "paid by the owner's son") |

The **collector** is always the logged-in user. Before saving, `GET /collections/due-orders/?customer=<id>`
lists the customer's unpaid orders with their products, so the collector can confirm with the customer.

### 2.2 What happens (all in one transaction)

- **One order chosen**: only that order's due goes down.
- **No order chosen**: **oldest order first (FIFO)**, then the next one, until the amount is used up.
- Each part is a real **payment** (`receive_from_customer`, source `collection`, the real method) taken into the
  money account of **that order's warehouse** for the method (see [MONEY_FLOW.md](MONEY_FLOW.md) §1.3).
- The customer's ledger gets a credit per part; their total due goes down.
- An order that reaches 0 becomes **paid**.
- The split is saved on the collection (`allocations`: order number and amount) and shown on it.
- The accounting module posts each payment automatically (cash/bank/wallet debit, receivables credit).

Example: the customer owes SO-0001 ৳1,000 (oldest) and SO-0002 ৳2,000, and pays ৳1,500 with no order chosen:
SO-0001 → ৳0 (paid), SO-0002 → ৳1,500.

### 2.3 Controls built in

- **A collection cannot be edited or deleted**: it made real payments. There is no undo, so check the
  customer and amount before saving.
- **More than the due is refused**: the amount may not exceed the customer's unpaid orders (or the chosen order).
- An amount of zero or less is refused.
- Every collection has a number (`COL-0001`, per company): write it on the paper slip.
- Filters on `GET /collections/`: `customer`, `method`, `date`, `collector`, `source`, `?today=true`;
  search by number, customer name or phone.
- `GET /collections/today-summary/`: today's total, by method and by collector.

---

## 3. Daily closing: one warehouse for one day

`POST /daily-closings/close-day/` (accountant):

```json
{ "date": "2026-10-04", "warehouse_id": "<uuid>", "cash_in_drawer": "45000.00",
  "bank_deposits": "30000.00", "total_expenses": "2500.00", "notes": "" }
```

| Field | Notes |
|---|---|
| `date`, `warehouse_id` | The day and the shop / warehouse |
| `cash_in_drawer` | What was **counted**. Type the real count, not what it should be |
| `bank_deposits` | Optional (default 0). Cash taken to the bank that day. Only a number here: move the money with a transfer ([MONEY_FLOW.md](MONEY_FLOW.md) §4.2) |
| `total_expenses` | Optional. Left out (null) = the warehouse's **cash expenses recorded for the day** (feature `expenses.in_daily_closing`, on by default), else 0 |

It works out, from the payments and orders **of that warehouse and day**:

```
cash sales      = customer receipts by cash or mobile banking, not from collections
card sales      = customer receipts by bank transfer / cheque / card, not from collections
collections     = receipts with source "collection"
refunds         = money paid back to customers
due sales       = unpaid balance of the day's orders (draft and cancelled left out)
total sales     = total of the day's orders
outstanding     = the warehouse's unpaid orders in total, all days

net cash        = cash sales + collections − refunds − expenses
expected cash   = CASH-method receipts (sales and collections) − cash refunds − expenses − bank deposits
difference      = cash in drawer − expected cash
```

- It is a **report**: it moves no money and posts nothing. It can be run again for the same day and warehouse
  (`unique per date + warehouse`): the new figures replace the old ones.
- `expected cash` counts method **cash** only. Mobile banking is in *cash sales* and *net cash* but not in the
  drawer, so a bKash collection never makes the drawer look short.
- A collection is counted on the warehouse of the orders it paid, whoever collected it. This is where field
  collectors' money is checked.
- `GET /daily-closings/` (filters `warehouse`, `date`) and `GET /daily-closings/{id}/` read the saved closings.

Worked example (SHOP, one day): cash sales 6,000; bKash sales 2,000; old due collected in cash 1,000 (office);
cash refund 500; cash expense 200; bank deposit 0.

| Line | Amount |
|---|---|
| Cash sales (cash + bKash) | 8,000 |
| Collections | 1,000 |
| Expected cash | 6,000 + 1,000 − 500 − 200 − 0 = **6,300** |

Counted ৳6,300 → difference 0; counted ৳6,000 → **৳300 short**; counted ৳6,400 → ৳100 over.

---

## 4. Roles

Defaults of the starter roles (an admin can change them under Access; company admins can do everything):

| Role | Collections | Daily closing |
|---|---|---|
| **collector** | Record and read | Customer dues list |
| **sales** | Record and read | Read closings, customer dues |
| **accountant** | Record and read | Read, **close the day**, customer dues |
| **manager** | Everything (full access role) | Everything |

---

## 5. Recommended routine

**Field collection**

1. The collector visits the customer, opens due orders on the phone and confirms them with the customer.
2. If the customer names an order, choose it; otherwise leave it empty (oldest first).
3. Write the COL number on the customer's slip.
4. Evening: hand the cash to the office. The office filters collections by **collector + today** and checks the
   total against the cash handed over.

**Every day, per shop**: the accountant counts the cash, runs **close-day**, and looks at the difference.

**Every week**: `GET /daily-closings/customer-dues/` (who owes most, who is over the credit limit) and
collections per collector.

---

## 6. Quick answers

| Question | Answer |
|---|---|
| Does a customer's due go down by itself? | After you **record** the payment, yes: the chosen order, or the oldest first. |
| Wrong collection saved, can I delete it? | No, by design. Check before saving. |
| Customer pays more than they owe? | Refused. |
| Is a bKash or card collection in the drawer count? | No, only cash. |
| Who may close the day? | Accountant (and manager / admin). Sales can read. |
| Closed the wrong figure? | Run close-day again for the same date and warehouse: it replaces the old closing. |
