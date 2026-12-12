# Money Flow — how money comes in and goes out

This explains, area by area (the same order as the app's menu), **when money moves, where it goes,
and what the records show**. One worked example runs through the whole document with the same numbers.

Related reading: [END_TO_END_FLOW.md](END_TO_END_FLOW.md) (the business story, step by step),
[COLLECTION.md](COLLECTION.md) (due collection), [ARCHITECTURE.md](ARCHITECTURE.md) §11 (companies). Everything here happens **inside one company**: each
company has its own money accounts and payments.

> This edition has **HR, payroll and an accounting module (general ledger)**. Salaries and salary advances are
> payments like any other (section 4.3), and every money movement is also posted to the ledger automatically
> (section 4.4). Two profit reports exist: **Profit & Loss** (from sales orders and the posted expenses) and
> the ledger's **Income statement** (see section 7). The people side is in [HRM_FLOW.md](HRM_FLOW.md).

---

## 1. The three things to know first

### 1.1 Money accounts — *where* money is kept
A **money account** is a real place that holds money (`apps/finance/payments/models.py`):

| Type | Example | Made automatically for a new company |
|---|---|---|
| cash | a shop's cash drawer | `CASH-<shop code>` for every shop / factory, plus `CASH-MAIN` (the default) |
| bank | a bank account | `BANK-MAIN` (the default) |
| mobile | bKash / Nagad wallet | `MOBILE-MAIN` (the default) |

Each account has an **opening balance** (the money it had on the day you started using the ERP).

### 1.2 Payments — *every* money movement with someone outside
Every time money goes to or comes from a customer, supplier or a bill (rent, salaries, …), the system makes one
**Payment** (`PAY-0001`, …). A payment says:

- **type** — the direction:

  | Money IN ⬆ | Money OUT ⬇ |
  |---|---|
  | `receive_from_customer` | `pay_to_supplier` |
  | `refund_from_supplier` | `refund_to_customer` |
  | | `expense` |
  | | `salary` |
  | | `salary_advance` |

- **method** — cash, bank transfer, cheque, card, mobile banking
- **money account** — which account it went into / came out of
- **source** — which part of the system made it: `manual`, `collection`, `return`, `portal`, `expense`, `payroll`

Moving money **between your own accounts** (cash drawer → bank) is not a payment: it is a
**money transfer** (`MT-0001`, section 4.2).

### 1.3 Which account a payment lands in (automatic)
You normally don't pick the account; the system does (`MoneyAccountService.resolve`):

1. The **method** decides the account type: cash → cash · mobile banking → mobile ·
   bank transfer / cheque / card → bank.
2. The **shop** decides which one: the shop of the order (or of the expense, or the warehouse where the employee works for a salary).
3. It takes, in order: *that shop's* account of that type → the company-wide **default** of that type →
   any default → the only account of that type.

So a **cash** sale at SHOP-01 goes into `CASH-SHOP-01`; a **bKash** sale at the same shop goes into
`MOBILE-MAIN` (the shop has no wallet of its own); a **bank** payment to a supplier comes out of `BANK-MAIN`.
The Expenses screen can name an account instead.

### 1.4 The balance of an account
```
balance = opening balance + money IN payments − money OUT payments + transfers in − transfers out
```
See it in **Cash & bank → Balances**, and every movement with a running balance in the **Cash book**.

> ⚠️ Payments do **not** check the balance: a payment can take an account below zero (the system records
> what happened in real life). Only **transfers** are checked (section 4.2).

---

## 2. PURCHASE & PRODUCTION

### 2.1 Buying from a supplier
```
Purchase order ──► Approve ──► Receive goods (GRN) ──► Pay supplier (one or more times)
   no money          no money     stock ⬆, you OWE        money OUT ⬇
```

| Step | Money moves? | What changes |
|---|---|---|
| Create / approve the PO | No | Nothing owed yet |
| **Receive goods** | No | Stock goes up at the PO price; average cost updated. **You now owe** the supplier. |
| **Pay supplier** (`purchase-orders/<id>/make-payment/`) | **OUT** `pay_to_supplier` | PO `amount_paid` ⬆, `balance` ⬇, status unpaid → partial → paid. |

Rules:
- You can pay **in parts**, and even **in advance** (before receiving).
- You **cannot pay more** than the PO's balance.
- A PO that has payments **cannot be cancelled**.
- Who: roles *purchase* and *accountant*.

### 2.2 Returning goods to the supplier
| Step | Money moves? | What changes |
|---|---|---|
| **Purchase return** (`PRN-…`) | No | Stock goes down at cost; the PO's balance goes down. If you had already paid, the balance goes **negative** = the supplier owes you |
| **Receive refund** (`purchase-orders/<id>/receive-refund/`) | **IN** `refund_from_supplier` | Up to what the supplier owes you. |

**How much do we owe a supplier?** Suppliers → open one → **Statement**: purchased, returned, paid, and
`balance_payable` (worked out from the POs; there is no supplier opening balance field).

### 2.3 Production — no money at all
Production **never makes a payment**. It only turns material value into product value:

- raw material goes out at its average cost, finished goods come in at the batch's **cost per unit**
  (materials + the recipe's cost lines: labour, electricity, packaging, machine, overhead);
- fixed per-batch costs are spread over the stock on hand when a machine run closes.

The *labour* cost line is only a cost figure: operators' wages are paid through **payroll** (section 4.3), as piece-rate or monthly salaries.

---

## 3. SELLING

### 3.1 Selling with a sales order (counter or wholesale)

The shop counter and a wholesale deal use the same sales order; only the customer, the quantity and the payment differ.

```
Create order (priced, optionally with money received) ──► Confirm (stock out, due) ──► Take payments / Ship / Deliver
```

| Step | Money moves? | What changes |
|---|---|---|
| **Create** (`sales-orders/`) | Optional | The draft is priced (retail, wholesale, pack or carton). If `payment {amount, method}` is sent, it is recorded at once (the customer shows money in hand). More than the order total is refused |
| **Confirm** | No | Stock goes out; the order total is added to the customer's **due** (credit limit checked on what is still unpaid). |
| **Take payment** (`sales-orders/<id>/make-payment/`) | **IN** `receive_from_customer` | Order balance ⬇, customer due ⬇. Not more than the balance |
| **Cancel** | No | Only if nothing was paid; the due is taken back |
| **Return** (`SR-…`) | **OUT** if they had paid more than they now owe | The due goes down by the return; if the customer has paid more than the order now costs, the extra is refunded (`refund_to_customer`) unless the refund method is *credit* (kept as advance). See [CUSTOMER_RETURNS.md](CUSTOMER_RETURNS.md) |

- A customer can pay with **several methods** by making several payments (part cash, part bKash, …). There is no
  change: the amount recorded is the amount kept.
- **Not fully paid → due.** A named customer can buy on due up to their **credit limit** (0 = no limit). The
  shared walk-in customer (`WALK-IN`) is never written to the ledger, so sell to it for full payment only (an unpaid
  part would be tracked nowhere), and a customer added automatically from a phone number
  must pay in full until a credit limit is set (feature *Due for customers added at checkout* changes that).
- Every amount paid becomes a **money IN** payment (source `manual`) into **the order's shop's** account for that
  method.

**The customer's due** = their `ledger_balance` (positive = they owe you, negative = advance). Every change
is a line in the **customer ledger**: sale, payment, return, refund, cancel. A payment taken before the order
is confirmed shows as a negative balance (an advance) until the confirm adds the sale.

### 3.2 Checking the cash

There is no end-of-day report. To check a drawer, count the cash and compare it with the **cash book** of the
shop's cash account (`treasury/cash-book/`, section 4.5): its balance is the cash the payments say should be there.
The trial balance and the ledger check (section 4.4) look at the same money from the books. If a drawer keeps a standing amount of
change, put it in as the cash account's **opening balance** (or transfer it from `CASH-MAIN`) so the system and the
drawer agree.

### 3.3 Collecting dues (Due collection)
**Collection** (`collections/`, `COL-…`): a collector or the office takes money from a customer for an old due. (Details: [COLLECTION.md](COLLECTION.md).)
- For one order, or spread over their **oldest unpaid orders first**.
- Not more than what they owe.
- Each part is a **money IN** payment (source `collection`) into the account of **that order's shop**.
- Who: roles *collector*, *accountant*, *sales*.

---

## 4. FINANCE (the money screens themselves)

### 4.1 Expenses
`expenses/` (`EXP-…`, accountant): rent, electricity, transport, …
- Pick a **category**, method and optionally the shop or account.
- **Money OUT** `expense` (source `expense`) right away — there is no approval step.
- **Purchase order (optional).** A cost that belongs to one delivery — transport, unloading, import duty,
  a broker's fee — can be linked to its purchase order when you record it (`purchase_order`). Leave it empty
  for ordinary running costs. It is **only a link**: nothing is copied, the PO's payments stay supplier
  payments, and what you owe the supplier does not change. The PO screen lists its linked costs under
  **Extra costs**. Only a placed order (ordered, partly or fully received) can be linked, not a draft or
  a cancelled one. Do **not** record the supplier's own payment as an expense: the goods are already counted
  as cost when sold, so profit would count them twice.
- **Void** (with a reason): its payment is removed, so the money is back in the account. The expense stays (status *void*) with who voided it and why.

### 4.2 Transfers between your own accounts
`money-transfers/` (`MT-…`): e.g. **deposit the shop's cash in the bank**, or move bank → bKash.
- Not a payment: nothing comes from or goes to anyone outside. One account ⬇, the other ⬆.
- Can't take the *from* account below zero (unless the feature *Allow transfers below zero* is on).

### 4.2a Bank reconciliation
Check a **bank or mobile wallet** account against the statement the bank sends (cash drawers have none).
- `POST treasury/statement-lines/import/` takes a CSV (`date, description, reference` and `amount`, money in positive; or the bank's `debit` and `credit` columns). Each line is matched to the journal line that recorded the same money: same amount, same account, within 3 days.
- `GET treasury/reconciliation/?money_account=<id>&as_of=<date>` shows the books against the statement (statement balance = the account's opening balance + the statement lines), the difference, and the lines on each side that have no partner. `POST` to it matches again after later postings.
- A line can be matched by hand (`statement-lines/<id>/match/`) or undone (`unmatch/`). Matching only marks lines: **nothing is ever posted**, so the books are the same before and after. A bank fee that is on the statement but not in the books is recorded as an expense or transfer, then matched.
- This is not the *ledger check*, which compares the ledger with customer dues, stock and money accounts.

### 4.3 Salaries and advances (payroll)

Payroll (`payroll/runs/`, `PR-…`) turns a month of attendance and salary structures into payslips
(details: [HRM_FLOW.md](HRM_FLOW.md)).

| Step | Money moves? | What changes |
|---|---|---|
| Create a run for a month (HR) | No | One draft payslip per employee employed that month, computed |
| **Approve** (accountant) | No | Salaries are now **owed**; advances recovered are booked; journal posted |
| **Pay** (`payroll/runs/<id>/pay/`, accountant) | **OUT** `salary` (source `payroll`) | One payment per payslip, from the chosen money account, or the account of the payslip's method at the **employee's warehouse**. The payslip becomes *paid* |
| **Salary advance** (`payroll/advances/`, accountant) | **OUT** `salary_advance` (source `payroll`) | Paid when it is created; recovered a little from each payslip until it is closed |

Salaries do **not** go through Expenses any more, and they are not in the shops' expenses.

### 4.4 The ledger: every movement above is also a journal entry

With the accounting module on (feature `accounting.auto_posting`), each payment, expense, transfer, stock movement
and payroll approval writes a balanced journal entry in the same transaction (rules: [ARCHITECTURE.md](ARCHITECTURE.md) §8).
Nobody types debit or credit; a manual journal is only for what the app does not do. From the journal:

- `reports/trial-balance/`: every account; total debit = total credit.
- `reports/income-statement/`: income, cost of sales, operating expenses, net profit for a period.
- `reports/balance-sheet/`: assets, liabilities and equity on a date.
- `reports/ledger-check/`: does the ledger agree with the customer dues, the stock value and **every money account's
  balance** (`opening ± payments ± transfers`)? All differences 0 = yes. A difference means something moved without
  being posted: run `python manage.py post_missing_journals`.

### 4.5 What to look at
| Question | Where |
|---|---|
| How much is in each account now? | Cash & bank → **Balances** (`treasury/balances/`) |
| Every movement of one account | Cash & bank → **Cash book** (`treasury/cash-book/`) |
| What does a customer owe? | Customers → ledger (`customer-ledger/`) |
| What do we owe a supplier? | Suppliers → **Statement** |
| Is the cash in a shop right? | Count it against the **Cash book** of the shop's cash account; then **Ledger check** |
| Profit from sales | Reports → **Profit & Loss** |
| Profit including salaries, stock losses and other journal entries | Accounting → **Income statement** |
| Do the books agree with the records? | Accounting → **Ledger check** |

---

## 5. One example, start to finish

**Start:** `CASH-MAIN` 10,000 · `CASH-SHOP-01` 0 · `BANK-MAIN` 200,000 · `MOBILE-MAIN` 0 → **210,000**

| # | What happens | Payment / transfer | Account | Effect |
|---|---|---|---|---|
| 1 | Receive resin worth 100,000 from Resin Traders | — | — | We owe 100,000 |
| 2 | Pay the supplier 60,000 by bank | OUT `pay_to_supplier` | BANK-MAIN | −60,000 (still owe 40,000) |
| 3 | Produce 2,000 bottles | — | — | No money |
| 4 | Sale 4,000 to Rahim Store, made with a 3,000 cash payment, then confirmed | IN `receive_from_customer` | CASH-SHOP-01 | +3,000 · Rahim owes 1,000 |
| 5 | Walk-in sale 1,500 by bKash (order with a 1,500 payment, confirmed) | IN `receive_from_customer` | MOBILE-MAIN | +1,500 |
| 6 | Next day: collect Rahim's 1,000 in cash | IN (source `collection`) | CASH-SHOP-01 | +1,000 · Rahim owes 0 |
| 7 | Shop pays electricity 500 cash | OUT `expense` | CASH-SHOP-01 | −500 |
| 8 | Deposit 3,000 from the shop drawer to the bank | Transfer `MT` | CASH-SHOP-01 → BANK-MAIN | −3,000 / +3,000 |
| 9 | Payroll for the month: approve, then pay 20,000 of salaries by bank | OUT `salary` (one per payslip) | BANK-MAIN | −20,000 (approving moved no money) |

**End:**

| Account | Balance |
|---|---|
| CASH-MAIN | **10,000** |
| CASH-SHOP-01 | 3,000 + 1,000 − 500 − 3,000 = **500** |
| BANK-MAIN | 200,000 − 60,000 + 3,000 − 20,000 = **123,000** |
| MOBILE-MAIN | **1,500** |
| **Total** | **135,000** = 210,000 + 5,500 in − 80,500 out |

Still open: we owe Resin Traders **40,000**; Rahim owes **0**.

The ledger has followed every line: for example step 4 posted *Receivable 4,000 / Sales 4,000*, the cost of the goods
(*Cost of goods sold / Inventory*) and *Cash CASH-SHOP-01 3,000 / Receivable 3,000*; step 9 posted *Salaries & wages /
Salaries payable* when approved and *Salaries payable / BANK-MAIN* when paid. The **ledger check** shows every difference
as 0, and the trial balance is balanced.

> The cash book of CASH-SHOP-01 after step 5 says 3,000 (the bKash money is in MOBILE-MAIN, not in the drawer). If the
> drawer is counted and found 50 short, nothing is posted by that: the system still says CASH-SHOP-01 holds what the
> payments say. If cash really went missing, record it (an expense or a manual journal) so the books follow the drawer.

---

## 6. Quick reference

| Where in the menu | Action | Money | Payment type | Account used |
|---|---|---|---|---|
| Purchase | Receive goods | — | — | — (you owe) |
| Purchase | Pay supplier | OUT | `pay_to_supplier` | the PO's shop, by method |
| Purchase | Refund from supplier | IN | `refund_from_supplier` | the PO's shop, by method |
| Production | Batch / machine run | — | — | — |
| Sales | Order created with a payment, or order payment | IN | `receive_from_customer` | the order's shop, by method |
| Sales | Return with refund | OUT | `refund_to_customer` · return | the order's shop |
| Collection | Collect due | IN | `receive_from_customer` · collection | each order's shop |
| Finance | Expense | OUT | `expense` · expense | chosen / shop, by method |
| Finance | Transfer | between own accounts | — (`MT`) | from → to |
| Payroll | Approve a run | — | — | — (salaries owed) |
| Payroll | Pay payslips | OUT | `salary` · payroll | chosen account, or the employee's warehouse, by method |
| Payroll | Salary advance | OUT | `salary_advance` · payroll | chosen account, or by method |
| Accounting | Manual journal | — | — | ledger only |

Settings that change money behaviour (Settings → Modules & features): *Due for customers added at checkout* (off),
*Allow transfers below zero* (off), *Post journals automatically* (on),
*Close the books up to a date* (off).

---

## 7. Good to know (current behaviour)

- **Payments can make an account negative**: only transfers are checked.
- **Counting the drawer only checks**: a difference found when counting is not posted; move cash to the bank with a transfer.
- **A cash payment lands in the shop's drawer** of the order (or expense, or employee) when the shop has one.
- **Customers and suppliers can't pay online**: the portal only shows their payments.
- **No supplier opening balance**: old supplier debts from before the ERP aren't entered anywhere yet.
- **Voiding an expense removes its payment** (the change log keeps the history) and reverses its journal entry.
- **Fiscal years** (`accounting/fiscal-years/`). Define each financial year, then **close** it once it has ended (oldest first). Closing posts one entry on the last day of the year that zeroes every income and expense account and puts the profit (or loss) in *Retained earnings* (3300, made on first use), and moves the **period lock** to that day so the year can no longer change. The *profit & loss* leaves that entry out, so the closed year still shows its profit; the balance sheet total is unchanged. **Reopen** (newest closed year first) reverses the entry and puts the lock back to the end of the year before; it is refused while the books are locked further than the year.
- **Two profit figures.** **Profit & Loss** (`/reports/profit-loss/`) is built from the sales orders and the posted
  expenses in the date range, so salaries (paid through payroll, not as expenses) are not in its net profit. The ledger's
  **Income statement** (`/reports/income-statement/`) is built from the journal: it has every posted expense, salaries
  included; use it for the books.
- **Salaries** are paid through payroll (`salary` payments), not as expenses.
- **Posting is automatic but can be switched off** (`accounting.auto_posting`); records made meanwhile are posted
  later by `post_missing_journals`. With the **period lock** on, nothing can be posted on or before the lock date.
