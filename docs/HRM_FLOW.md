# How people, money and the ledger connect

Plain guide to what happens when HR and payroll work, and how salaries reach the money accounts and the books.
Related: [MONEY_FLOW.md](MONEY_FLOW.md) · [ARCHITECTURE.md](ARCHITECTURE.md) §8 · [END_TO_END_FLOW.md](END_TO_END_FLOW.md) Step 8 · [README](../README.md)

Everything below happens **inside one company**; each company has its own employees, money and books.

Demo logins (from `python manage.py seed_all`): `hr@erp.com` / `hr123456` (prepares HR and payroll),
`accountant@erp.com` / `accountant123456` (approves and pays, reads the statements), `owner@erp.com` /
`owner123456` and `manager@erp.com` / `manager123456` (see everything).

---

## 1. The picture

```
Employee ─┬─ Attendance (check-in / out, HR corrections, day closing)
          ├─ Leave requests ──approve──► "leave" days in Attendance
          └─ Salary structure (basic + allowances, daily wage or piece rate)
                         │
        month ends       ▼
   Payroll run ──compute──► Payslips (earnings, deductions, advance recovery)
        │ approve                         │ pay
        ▼                                 ▼
 event payroll.run_approved      Payment (type salary) ──► Money account (cash / bank / wallet)
        │                                 │ event finance.payment_created
        ▼                                 ▼
          Accounting: journal entries (automatic) ──► Trial balance · Income statement · Balance sheet
```

Sales, purchases, expenses, transfers and stock movements feed the same two places: a **Payment** (the money
account goes up or down) and a **journal entry**.

---

## 2. HR

| Thing | Notes |
|-------|-------|
| **Warehouse** | Where people work: head office, shop, factory (the same warehouse list as stock). An employee works at one; salary cash is taken from that warehouse's cash account. |
| **Department / designation / shift / holiday** | Lists HR keeps (`hr/departments/`, `hr/designations/`, `hr/shifts/`, `hr/holidays/`). The default shift decides who is late (start time + grace minutes). |
| **Employee** | `EMP-0001`…; optional login (a staff login of the company, linked once); bank / wallet for salary. Nobody is deleted: leaving the company (resigned / terminated, `leave-company/`) can switch the login off (feature `hr.disable_login_on_exit`), and `rejoin/` brings them back. |
| **Attendance** | One row per employee per day: present, late, half day, absent, leave, holiday, weekly off. Staff check themselves in (`hr/me/check-in/`), an operator starting a production run is checked in automatically (feature `hr.auto_attendance`), HR corrects (`attendance/mark/`), and **close day** (`attendance/close-day/`) fills everybody without a row: leave if approved, holiday / weekly off, else absent. Weekly off days come from feature `hr.weekly_off` (default Friday). |
| **Leave** | A request has a type (casual, sick, annual, maternity, unpaid), dates and the working days it covers. Approving it writes "leave" rows for those days. Yearly balances are checked unless `hr.leave_over_balance` is on (`employees/{id}/leave-balances/`). Unpaid leave is deducted in payroll. Staff can ask for their own leave at `hr/me/leave-requests/`. |

Who: **hr** reads and writes HR data; **supervisor** reads employees and attendance and can mark attendance.

---

## 3. Payroll

1. **Salary structure** per employee, from a date (a raise = a new structure from a later date):
   monthly (basic + allowances such as house rent, medical, transport), daily wage, or piece rate (feature
   `payroll.piece_rate`, paid per piece scanned in production). It also says how the person is paid: cash, bank
   transfer or mobile banking.
2. **Payroll run** for a month (`PR-0001`, `POST /payroll/runs/` with `{"month": "2026-10"}`) *computes* at once and
   builds one payslip per employee employed that month:
   - monthly: (basic + allowances) × share of the month employed − unpaid days × day rate
     (absent days only if `payroll.absence_deduction`, late penalty only if `payroll.late_penalty`)
   - daily wage: (days worked + paid leave days) × daily rate + allowances
   - then **advance recovery** (each open advance's monthly deduction) and any manual lines (bonus, fine)
3. **Recalculate** while the run is a draft (manual lines stay; `payslips/{id}/lines/` adds a bonus or fine).
   **Approve** (accountant): salaries are now owed; advances recovered are booked; event `payroll.run_approved`.
   A payslip below zero blocks approval.
4. **Pay** (accountant): one `salary` Payment per payslip, out of the chosen money account, or the default account
   for the payslip's payment method (cash → the employee's warehouse's cash box, bank transfer → bank, mobile
   banking → wallet). You can pay some payslips only; the run is *partly paid* until all are paid.
5. **Salary advance** (`ADV-0001`, `POST /payroll/advances/`, accountant): money paid before payday (a
   `salary_advance` Payment), recovered a little from each payslip until it is closed.

Who: **hr** prepares (components, salaries, runs, payslip lines); only the **accountant** (or manager / admin)
approves, pays and gives advances, because those move money. Each employee reads their own payslips at
`payroll/me/payslips/`.

---

## 4. Money

- A **money account** is a cash box, a bank account or a wallet. A fresh company has `CASH-MAIN`,
  `BANK-MAIN`, `MOBILE-MAIN`, and a cash box for each warehouse.
- **Every payment goes through one function** (`PaymentService.create`): customer receipts, supplier payments,
  expenses, salaries, salary advances. It saves the Payment, picks the account, and announces
  `finance.payment_created`.
- **Balance is calculated, never stored:**
  `opening balance + money in − money out ± transfers`. Money moves between your own accounts with a **transfer**
  (`MT-0001`).
- **Expenses** (`EXP-0001`): category, amount, method, payee; they make a Payment. Void = remove the payment
  (the money is back), keep the expense with who and why. Salaries are **not** expenses: they go through payroll.
- **Cash book**: one account's movements in a period with a running balance; for a salary payment the "party"
  is the employee.

---

## 5. Accounting (double entry, automatic)

Journals are written by listeners in the same database transaction as the action, so the books can never
fall out of step. Nobody types debit or credit; a manual journal is only for what the app does not do.

| Event | Debit | Credit |
|-------|-------|--------|
| Expense | Expense account of its category | The money account's ledger account |
| Payroll approved | Salaries & wages | Salaries payable (+ Employee advances for what was recovered) |
| Salary paid | Salaries payable | Money account |
| Salary advance | Employee advances | Money account |
| Transfer | To account | From account |
| Opening balance of a money account | Money account | Opening balance equity |

Sales, purchases, stock movements and refunds are posted the same way (full table in
[ARCHITECTURE.md](ARCHITECTURE.md) §8).

- **Which account** each purpose uses is a per-company mapping (`accounting/mappings/`), changeable only to
  an account of the same type. Each money account and each expense category gets its own ledger account on
  first use.
- **Never twice, never edited:** every entry remembers its source; mistakes are fixed by a reversal
  (manual entries: `journal-entries/{id}/reverse/`).
- **Period lock** (feature `accounting.period_lock`): nothing can be posted on or before a lock date.
- Journals can be rebuilt for older records: `python manage.py post_missing_journals` (safe to repeat).

---

## 6. Reports

| Report | Shows |
|--------|-------|
| Headcount (`reports/headcount/`) | Active employees by department, warehouse, designation, employment type |
| Attendance summary (`reports/attendance-summary/`) | Per employee for a month: present, late, absent, leave, hours |
| Payroll summary (`reports/payroll-summary/`) | Gross, deductions and net pay per month; the latest month by department |
| Expenses (`reports/expenses/`) | Where the money went, by category / day / warehouse / payee / method |
| Trial balance (`reports/trial-balance/`) | Every account's balance; total debit = total credit |
| Income statement (`reports/income-statement/`) | Income, cost of sales, gross profit, operating expenses (salaries included), net profit |
| Balance sheet (`reports/balance-sheet/`) | Assets, liabilities and equity on a date |
| Ledger check (`reports/ledger-check/`) | Does the ledger agree with the customer dues, the stock value and every money account? All differences 0 = yes |

**Reconciliation:** the Ledger check compares each money account's ledger balance with
`opening + in − out ± transfers` from the payment and transfer records, and the customer-due and stock-value
accounts with the customer ledgers and the stock. A difference means something moved without being posted
(run `post_missing_journals`).
