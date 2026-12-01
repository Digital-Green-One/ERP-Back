# Due collection

Plain guide: how a customer's old due (baki) is collected.
Related reading: [MONEY_FLOW.md](MONEY_FLOW.md) (where the money goes) · [END_TO_END_FLOW.md](END_TO_END_FLOW.md)

---

## 1. The idea in one minute

| Thing | What it is | API |
|---|---|---|
| **Collection** (`COL-0001`) | A customer pays **old due**: the real payments that share one slip number | `/collections/` |
| **Customer dues** | Everyone who still owes money | `/collections/customer-dues/` |

Selling is done with sales orders (`/sales-orders/`, see [END_TO_END_FLOW.md](END_TO_END_FLOW.md)). A customer
can also pay part or all of an order when it is made or later (`make-payment`). A **collection** is for the
other case: the money comes later, from the field, the office or the counter, and nobody wants to open each
order by hand.

---

## 2. Collection: old due

A collection has **no table of its own**. It is the group of ordinary payments (source `collection`) that were
taken together and carry the same slip number, such as `COL-0001`. So the money, the customer's ledger and the
books are the normal payment records, and the list of collections is those payments grouped by number.

### 2.1 Recording it

Nothing is automatic until someone **records** the payment, because the system cannot know the customer paid.

```json
POST /collections/
{ "customer_id": "<uuid>", "amount": "1500", "method": "cash",
  "reference": "", "notes": "" }
```

| Field | Notes |
|---|---|
| `customer_id`, `amount`, `method` | Required. `method`: `cash`, `bank_transfer`, `cheque`, `mobile_banking`, `card` |
| `sales_order_id` | Optional. Pay **only this order**. Left out = spread over the oldest unpaid orders |
| `reference`, `notes` | Free text (bKash TrxID, "paid by the owner's son"). The reference is kept as the first line of each payment's notes ("Ref: TRX1"); the slip number `COL-0001` is what the payments share |

The **collector** is always the logged-in user. Before saving, `GET /collections/due-orders/?customer=<id>`
lists the customer's unpaid orders with their products, so the collector can confirm with the customer.

### 2.2 What happens (all in one transaction)

- **One order chosen**: only that order's due goes down.
- **No order chosen**: **oldest order first (FIFO)**, then the next one, until the amount is used up.
- Each part is a real **payment** (`receive_from_customer`, source `collection`, the real method) taken into the
  money account of **that order's warehouse** for the method (see [MONEY_FLOW.md](MONEY_FLOW.md) §1.3).
- The customer's ledger gets a credit per part; their total due goes down.
- An order that reaches 0 becomes **paid**.
- The split is the payments themselves: `allocations` (order number and amount) lists them. `sales_order` and
  `order_number` are filled only when the collection paid exactly one order.
- The accounting module posts each payment automatically (cash/bank/wallet debit, receivables credit).

Example: the customer owes SO-0001 ৳1,000 (oldest) and SO-0002 ৳2,000, and pays ৳1,500 with no order chosen:
SO-0001 → ৳0 (paid), SO-0002 → ৳1,500.

### 2.3 Controls built in

- **A collection cannot be edited or deleted**: it made real payments. There is no undo, so check the
  customer and amount before saving.
- **More than the due is refused**: the amount may not exceed the customer's unpaid orders (or the chosen order).
- An amount of zero or less is refused.
- Every collection has a number (`COL-0001`, per company, from a counter): write it on the paper slip.
- `GET /collections/COL-0001/` reads one collection by its number (the response `id` is the number).
- Filters on `GET /collections/`: `customer`, `method`, `date`, `collector`, `?today=true`;
  search by number, customer name or phone.
- `GET /collections/today-summary/`: today's total, by method and by collector.
- `GET /collections/customer-dues/`: every customer who still owes money, highest due first, with the credit limit.

**Is the cash in a shop right?** There is no end-of-day report. Use the accounting module: the cash book of the
shop's money account (`/treasury/`), the trial balance and the ledger check ([MONEY_FLOW.md](MONEY_FLOW.md) §4).

---

## 3. Roles

Defaults of the starter roles (an admin can change them under Access; company admins can do everything):

| Role | Collections | Customer dues list |
|---|---|---|
| **collector** | Record and read | Yes |
| **sales** | Record and read | Yes |
| **accountant** | Record and read | Yes |
| **manager** | Everything (full access role) | Everything |

---

## 4. Recommended routine

**Field collection**

1. The collector visits the customer, opens due orders on the phone and confirms them with the customer.
2. If the customer names an order, choose it; otherwise leave it empty (oldest first).
3. Write the COL number on the customer's slip.
4. Evening: hand the cash to the office. The office filters collections by **collector + today** and checks the
   total against the cash handed over.

**Every week**: `GET /collections/customer-dues/` (who owes most, who is over the credit limit) and
collections per collector.

---

## 5. Quick answers

| Question | Answer |
|---|---|
| Does a customer's due go down by itself? | After you **record** the payment, yes: the chosen order, or the oldest first. |
| Wrong collection saved, can I delete it? | No, by design. Check before saving. |
| Customer pays more than they owe? | Refused. |
| Is a bKash or card collection in the cash drawer? | No, only cash. Each method goes to its own money account, so the cash book of the shop's cash account shows only cash. |
| How do I check a shop's cash? | The accounting cash book of the money account, the trial balance and the ledger check. |
| Where is the collector's reference (TrxID, cheque no.)? | In the payments' notes, first line "Ref: ...", and as `reference` in the collection. |

---

## 6. Upgrading an existing database

Run `python manage.py migrate` (migration `sales.0002` drops the two old collection tables; old collection payments are kept and still list as collections), then
`python manage.py seed_access --reset`: due collection is now part of the sales module, so its permission codes
changed (`collection.collections.*` → `sales.collections.*`) and the default groups must be refreshed.
There is no separate "Due collection" module switch any more: collection is on while **Sales** is on.
