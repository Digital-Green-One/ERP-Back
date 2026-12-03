"""Money: cash, bank and wallet accounts, the cash book and expenses (and recording one, an approved change)."""
from .engine import DATE_FROM, DATE_TO, ID, METHODS, P, QUERY, Tool


TOOLS = (
    Tool('list_money_accounts', 'Cash drawers, bank and mobile-wallet accounts (ids are needed for the cash book).',
         '/money-accounts/', (QUERY, P('account_type', 'cash | bank | mobile', api='type'),
                              ID('warehouse_id', 'Only this shop', api='warehouse'))),
    Tool('get_cash_balances', 'Current balance of every money account, and the total.', '/treasury/balances/'),
    Tool('get_cash_book', 'The cash book of ONE money account: opening balance, every receipt and payment with a running '
                          'balance, closing balance. Default: the last 30 days.',
         '/treasury/cash-book/', (ID('account_id', 'Money account id from list_money_accounts', api='account',
                                     required=True), DATE_FROM, DATE_TO)),
    Tool('list_expenses', 'Expenses (rent, transport, electricity …). For totals by category, day or shop use get_report '
                          'with report=expenses.',
         '/expenses/', (QUERY, ID('category_id', 'Only this category', api='category'), P('method', f"{METHODS}"),
                        P('status', 'posted | voided'),
                        P('date_from', 'From date, YYYY-MM-DD', api='date__gte'),
                        P('date_to', 'To date, YYYY-MM-DD', api='date__lte')), paged=True),
    Tool('list_expense_categories', 'Expense categories (their ids are needed by record_expense).',
         '/expense-categories/', fixed=(('is_active', 'true'),)),
    Tool('record_expense', 'Record an expense paid now. The user must approve it first. The ERP picks the money account '
                           'from the method and the shop. It can be voided later by an accountant (not by you).',
         '/expenses/', (
             ID('category_id', 'Category id from list_expense_categories', api='category', required=True),
             P('amount', "Amount as a decimal string, e.g. '1500.00'", required=True),
             P('method', METHODS, required=True, enum=('cash', 'bank_transfer', 'cheque', 'mobile_banking', 'card')),
             P('payee', 'Who was paid'), P('notes', 'Notes'), P('date', 'Date, YYYY-MM-DD (default today)'),
             ID('warehouse_id', 'The shop it is for', api='warehouse'),
         ), method='POST'),
)
