"""The books: chart of accounts, account ledgers and the journal. Statements are reports (reports.py)."""
from .engine import DATE_FROM, DATE_TO, ID, P, QUERY, Tool


TOOLS = (
    Tool('list_ledger_accounts', 'The chart of accounts (code, name, type).', '/accounting/accounts/',
         (QUERY, P('account_type', 'asset | liability | equity | income | expense', api='type')), paged=True),
    Tool('get_account_ledger', 'The ledger of ONE chart-of-accounts account: its journal lines and running balance.',
         '/accounting/accounts/{account_id}/ledger/',
         (ID('account_id', 'Account id from list_ledger_accounts', required=True), DATE_FROM, DATE_TO)),
    Tool('list_journal_entries', 'Journal entries (JE-0001 …) with their lines. Search by number, reference or description.',
         '/accounting/journal-entries/', (QUERY, P('date_from', 'From date, YYYY-MM-DD', api='date__gte'),
                                          P('date_to', 'To date, YYYY-MM-DD', api='date__lte'),
                                          P('source_type', 'Where it came from, e.g. sale, purchase, payroll')), paged=True),
)
