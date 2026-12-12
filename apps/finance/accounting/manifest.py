from apps.core.system.registry import Entity, Feature, Module, Report, register

VIEWS = 'apps.finance.accounting.views.'

register(
    Module('accounting', 'Accounting (general ledger)', domain='finance', depends=('finance',),
           description='Chart of accounts and double-entry journals, posted automatically from sales, '
                       'purchases, stock, payments, transfers and expenses; trial balance, profit & loss, '
                       'balance sheet.'),
    Feature('accounting.auto_posting', 'Post journals automatically',
            description='Every sale, payment, stock movement, transfer and expense is posted as it happens. '
                        "Off = nothing is posted (run 'post_missing_journals' later to catch up)."),
    Feature('accounting.period_lock', 'Close the books up to a date', default=False,
            config={'lock_date': ''},
            description='Nothing can be posted on or before the lock date (YYYY-MM-DD), so closed months '
                        "can't change. Backdated expenses into a closed month are refused."),
    Report('trial-balance', 'Trial balance', module='accounting', view=VIEWS + 'TrialBalanceView',
           url_name='report-trial-balance', filters=('date_to',),
           description='Every account with its debit or credit balance; the two totals must agree.'),
    Report('income-statement', 'Profit & loss (ledger)', module='accounting', view=VIEWS + 'IncomeStatementView',
           url_name='report-income-statement', filters=('date_from', 'date_to'),
           description='Income, cost of sales, gross profit, operating expenses and net profit.'),
    Report('balance-sheet', 'Balance sheet', module='accounting', view=VIEWS + 'BalanceSheetView',
           url_name='report-balance-sheet', filters=('date_to',),
           description='Assets, liabilities and equity on a date.'),
    Report('ledger-check', 'Ledger check', module='accounting', view=VIEWS + 'ReconciliationView',
           url_name='report-ledger-check',
           description='Does the ledger agree with customer dues, stock value and every money account?'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('accounting.mappings', 'Account mappings'),
    Entity('accounting.accounts', 'Chart of accounts'),
    Entity('accounting.balance_sheet', 'Balance sheet'),
    Entity('accounting.income_statement', 'Profit & loss (ledger)'),
    Entity('accounting.fiscal_years', 'Fiscal years'),
    Entity('accounting.journal', 'Journal entries'),
    Entity('accounting.ledger_check', 'Ledger check'),
    Entity('accounting.trial_balance', 'Trial balance'),
)
