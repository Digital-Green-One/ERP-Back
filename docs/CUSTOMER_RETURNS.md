# Customer goods returns

What happens when a customer brings goods back: which screen to use, what the system changes, and
how the money is settled. One engine (`SalesService.create_return`) serves every entry point, so the
numbers are the same wherever the return is made.

## Where to make a return

| Situation | Screen | API | Approval |
|-----------|--------|-----|----------|
| Any order (wholesale, invoiced or a counter sale), found by number | **Sales** → row menu → **Return goods** | `POST /sales-orders/{id}/returns/` | permission `sales.orders.returns` |
| Review what was returned | **Sales returns** (sidebar) | `GET /sales-returns/`, `GET /sales-orders/{id}/returns/` | `sales.returns.view` |

Only orders that are **confirmed, shipped or delivered** can be returned. A draft is edited or deleted; a
cancelled order is already reversed. An order whose goods are all back already has no **Return goods**
action.

## Date, time and kind of return (both mandatory)

Every return records **when the goods actually came back** (`returned_at`, date **and** time) and **what kind
of goods** came back (`return_type`). The date and time must be given, cannot be in the future and cannot
be before the sale. It is separate from `created_at`, which is only when someone typed it in, so a return
brought in on Monday and entered on Tuesday keeps its Monday time.

| Kind (`return_type`) | Use it for | Goes back to stock? |
|----------------------|------------|---------------------|
| `market_return` (default) | Goods that come back from the market and can be sold again | Yes (if "put back into stock" is on) |
| `exchange` | Goods swapped for others. Record the return here (usually refund = adjust against due), then sell the replacement as a normal sale | Yes, if resalable |
| `damaged` | Goods that arrive damaged | **Never**: the server forces it off |
| `expired` | Date-failed goods | **Never**: the server forces it off |

The **Sales returns** screen is the register: filter by kind and by day, newest date and time first.

> Damaged / expired goods own stock (not yet sold) is recorded in **Stock adjustments**, which has the same
> mandatory date and time. See [Damaged, expired and lost stock](#damaged-expired-and-lost-stock-own-stock) below.

## What the return form asks

- **Date and time of return** and **kind of return**: see above. The form starts at the current time; change
  it to when the goods really arrived.
- **Items and quantities, in pieces.** Each line shows how many can still be returned
  (`quantity − returned_quantity`); **All** fills it. Leave a line empty to keep it. Partial and repeated
  returns are fine, up to the sold quantity.
- **Reason** — free text, kept on the return and in the customer ledger line.
- **Refund** — how the customer is settled (below).
- **Put the goods back into stock** — on by default. Switch it off for damaged goods that cannot be
  resold: the sale is still reversed, but no stock comes back.

The "estimated return value" on the form is a guide. The server computes the exact amount.

## What the system changes

All in one transaction (`SR-0001`, `SR-0002`, … per company):

| Area | Effect |
|------|--------|
| **Return record** | `SalesReturn` + `SalesReturnItem` per line: quantity, amount, cost; who and when |
| **Order** | `returned_quantity` per line, `returned_amount`, and `balance` all update; payment status is recalculated |
| **Stock** | Goods go back to the order's warehouse as `sale_return` in the inventory ledger, at the **cost they were sold at** (so the weighted average stays honest). Skipped when "put back into stock" is off |
| **Profit** | Cost of the returned pieces is removed from the order, and profit drops by the returned net amount minus that cost |
| **Customer ledger** | A `return` credit lowers what the customer owes |
| **Money** | Only if a refund is paid: a `refund_to_customer` payment (money OUT) and a `refund` ledger debit |
| **General ledger** | With accounting on, the event `sales.return_created` posts *Sales returns (+ tax) / Accounts receivable*; restocked goods post *Inventory / Cost of goods sold* at their cost; a refund posts *Receivable / Cash, bank or wallet* ([ARCHITECTURE.md](ARCHITECTURE.md) §8) |

### Return value

Per returned piece: the line's price net of VAT, reduced by the **share of the order-level discount**,
plus that piece's VAT. So a customer who got 10% off the whole order gets 10% less back on every piece.

## How the customer is settled

| Refund | What happens |
|--------|--------------|
| **Adjust against due** (`credit`, default) | The return only lowers the order's balance and the customer's due. If the customer had already paid in full, the extra stays as an **advance** on their account |
| **Cash / card / mobile banking / bank transfer** | As above, **and** if the customer has paid more than they now owe, that excess (never more than the return value) is paid back from the shop's money account for that method |

Examples (order total ৳1,000):

| Paid | Return | Refund | Result |
|------|--------|--------|--------|
| ৳0 (on due) | ৳300 | any | Due 1,000 → 700. Nothing to pay back, so `refund_paid = 0` |
| ৳1,000 | ৳300 | cash | Balance −300 → ৳300 paid out of cash; `refund_paid = 300` |
| ৳1,000 | ৳300 | credit | Balance −300 stays as advance; no money moves |
| ৳600 | ৳300 | cash | Balance 400 → 100 (still owed); nothing to pay back |

**Walk-in customers** (the shared `WALK-IN` customer) can't be credited — there is no account to hold the
advance — so their returns must be refunded by cash, card, mobile or bank transfer.

## Rules and safeguards

- The returnable quantity is checked under a row lock, so two people returning the same item at once
  cannot return more than was sold.
- A return can't be edited or deleted through the API (the list is read-only). The audit log shows who
  made it.
- Cancelling an order that has payments is blocked ("make a return/refund instead"): returning is how
  paid goods are reversed.
- A cash refund is a real payment out of the shop's cash account, so it lowers the expected cash in that
  warehouse's daily closing ([COLLECTION.md](COLLECTION.md)).
- A return fires the `sales.return_created` event.

## What the customer sees

Customers see their returns on the order in the portal (`GET /portal/customer/orders/{id}/returns/`). They
cannot create one — returns are recorded by staff, so stock and money stay controlled.

## Damaged, expired and lost stock (own stock)

Goods that go bad **in your own shop or warehouse** (not returned by a customer) are recorded under
**Stock adjustments** (`/stock-adjustments/`). Reasons: damaged, expired (date failed), lost / stolen, found,
stock count. Each entry has the same mandatory **date and time it happened** (`adjusted_at`, not in the
future), takes the stock out at once at its cost, and cannot be edited afterwards, so the register stays a
reliable record. The list shows the value lost, who recorded it, and can be filtered by reason and day.

## Access

| Permission | Lets a user |
|------------|-------------|
| `sales.orders.returns` | See and make returns on an order (**Return goods** action) |
| `sales.returns.view` | Open the **Sales returns** list |
| `warehouse.adjustments.create` / `.view` | Record and see **Stock adjustments** (damaged, expired, lost stock) |

Default roles: sales, accountant and warehouse. Give a custom role these codes through an access group
(**Access → Roles**). Both screens belong to the **sales** module and disappear if it is switched off.

## Reports

- The order's `total_cost` and `profit` are reduced by the return, so profit figures built on orders stay net.
- The sales-by-product report shows returned pieces next to sold pieces.
- Stock comes back as a `sale_return` row in the inventory ledger; the customer ledger shows `return` and,
  if money was paid back, `refund` lines.
- Refund payments are recorded with source `return` (see [MONEY_FLOW.md](MONEY_FLOW.md)).
