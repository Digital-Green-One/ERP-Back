"""
Reconciling a bank or wallet account with its statement.

A statement is imported as lines (date, description, reference, signed amount). Each line is matched to the
journal line that recorded the same money: same amount, on that money account's ledger account, dated within
MATCH_WINDOW_DAYS. Matching only marks lines, it never posts, so the books are the same before and after.

The statement is taken to start from the account's opening balance: statement balance = opening balance + the
statement lines up to the date. Differences are shown, not corrected.

This is not the ledger check (accounting/services/reconciliation.py), which compares the ledger with customer
dues, stock value and money accounts.
"""
import csv
import datetime as dt
import io
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Sum

from apps.finance.accounting.models import AccountMapping, JournalLine
from apps.finance.accounting.services.journal import money
from ..models import BankStatementLine

ZERO = Decimal('0')
MATCH_WINDOW_DAYS = 3
MAX_STATEMENT_LINES = 5000
RECONCILABLE_TYPES = ('bank', 'mobile')
OPENING_SOURCE = 'money_account_opening'


def _parse_date(text, line_number):
    for pattern in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
        try:
            return dt.datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    raise ValueError(f"Line {line_number}: '{text}' is not a date (use YYYY-MM-DD or DD/MM/YYYY).")


def _parse_amount(text, line_number):
    cleaned = (text or '').replace(',', '').strip() or '0'
    try:
        return money(Decimal(cleaned))
    except InvalidOperation:
        raise ValueError(f"Line {line_number}: '{text}' is not an amount.") from None


def _signed(line):
    """Money in is positive, as on a statement (a debit on the money account's ledger account)."""
    return line.debit - line.credit


class BankReconciliationService:

    @staticmethod
    def parse_statement(content):
        """
        Read a statement CSV. Columns: date, description, reference and either `amount` (positive = money in) or
        both `debit` and `credit` (as the bank prints them: debit = out, credit = in). Blank and zero lines are skipped.
        """
        text = content.decode('utf-8-sig') if isinstance(content, bytes) else content
        reader = csv.DictReader(io.StringIO(text))
        headers = {(name or '').strip().lower() for name in (reader.fieldnames or [])}
        if 'date' not in headers:
            raise ValueError("The statement needs a 'date' column.")
        if 'amount' not in headers and not {'debit', 'credit'} <= headers:
            raise ValueError("The statement needs an 'amount' column, or 'debit' and 'credit' columns.")
        rows = []
        for line_number, raw in enumerate(reader, start=2):
            row = {(key or '').strip().lower(): (value or '').strip() for key, value in raw.items()}
            if not any(row.values()):
                continue
            day = _parse_date(row.get('date', ''), line_number)
            if 'amount' in headers:
                amount = _parse_amount(row.get('amount', ''), line_number)
            else:
                amount = _parse_amount(row.get('credit', ''), line_number) - _parse_amount(row.get('debit', ''), line_number)
            if amount == ZERO:
                continue
            rows.append({'date': day, 'description': row.get('description', '')[:255],
                         'reference': row.get('reference', '')[:100], 'amount': amount})
            if len(rows) > MAX_STATEMENT_LINES:
                raise ValueError(f"A statement can hold at most {MAX_STATEMENT_LINES} lines; split the file.")
        if not rows:
            raise ValueError('The statement has no lines to import.')
        return rows

    @staticmethod
    def check_account(money_account):
        if money_account.type not in RECONCILABLE_TYPES:
            raise ValueError(f"{money_account.name} is a cash account: only bank and mobile wallet accounts have a statement.")

    @staticmethod
    def ledger_account(money_account):
        """The money account's ledger account, if it has one yet (nothing is created by reading)."""
        mapping = AccountMapping.objects.select_related('account').filter(key=f"money_account:{money_account.id}").first()
        return mapping.account if mapping else None

    @staticmethod
    def book_lines(money_account):
        """Journal lines a statement can match: not the opening entry, and neither a reversed entry nor its reversal
        (a reversed pair nets to nothing)."""
        account = BankReconciliationService.ledger_account(money_account)
        if account is None:
            return JournalLine.objects.none()
        return (JournalLine.objects.filter(account=account)
                .exclude(entry__source_type=OPENING_SOURCE)
                .exclude(entry__reverses__isnull=False)
                .exclude(entry__reversed_by__isnull=False)
                .select_related('entry'))

    @staticmethod
    @transaction.atomic
    def import_statement(money_account, rows):
        BankReconciliationService.check_account(money_account)
        BankStatementLine.objects.bulk_create(
            [BankStatementLine(money_account=money_account, **row) for row in rows])
        return {'imported': len(rows), 'matched': BankReconciliationService.auto_match(money_account)}

    @staticmethod
    @transaction.atomic
    def auto_match(money_account):
        """Match each unmatched statement line to the nearest unmatched journal line with the same signed amount."""
        lines = list(BankStatementLine.objects.filter(money_account=money_account, journal_line__isnull=True)
                     .order_by('date', 'created_at'))
        if not lines:
            return 0
        book = list(BankReconciliationService.book_lines(money_account).filter(statement_line__isnull=True))
        matched = 0
        for line in lines:
            best, best_gap = None, None
            for candidate in book:
                if _signed(candidate) != line.amount:
                    continue
                gap = abs((candidate.entry.date - line.date).days)
                if gap <= MATCH_WINDOW_DAYS and (best_gap is None or gap < best_gap):
                    best, best_gap = candidate, gap
            if best is None:
                continue
            line.journal_line = best
            line.save(update_fields=['journal_line', 'updated_at'])
            book.remove(best)
            matched += 1
        return matched

    @staticmethod
    @transaction.atomic
    def match(line, journal_line):
        if line.is_matched:
            raise ValueError('This statement line is already matched. Unmatch it first.')
        if not BankReconciliationService.book_lines(line.money_account).filter(pk=journal_line.pk).exists():
            raise ValueError('That journal line is not on this account, or it is an opening, reversed or reversing entry.')
        if BankStatementLine.objects.filter(journal_line=journal_line).exists():
            raise ValueError('That journal line is already matched to another statement line.')
        if _signed(journal_line) != line.amount:
            raise ValueError(f"The amounts differ: the statement shows {line.amount}, the books {_signed(journal_line)}.")
        line.journal_line = journal_line
        line.save(update_fields=['journal_line', 'updated_at'])
        return line

    @staticmethod
    @transaction.atomic
    def unmatch(line):
        if not line.is_matched:
            raise ValueError('This statement line is not matched.')
        line.journal_line = None
        line.save(update_fields=['journal_line', 'updated_at'])
        return line

    @staticmethod
    def delete_line(line):
        if line.is_matched:
            raise ValueError('Unmatch this line before deleting it.')
        line.delete()

    @staticmethod
    def status(money_account, as_of):
        """Book balance against statement balance on `as_of`, with the lines on each side that do not agree."""
        account = BankReconciliationService.ledger_account(money_account)
        book_balance = ZERO
        if account is not None:
            totals = JournalLine.objects.filter(account=account, entry__date__lte=as_of).aggregate(
                debit=Sum('debit'), credit=Sum('credit'))
            book_balance = money((totals['debit'] or ZERO) - (totals['credit'] or ZERO))
        statement = BankStatementLine.objects.filter(money_account=money_account, date__lte=as_of)
        statement_balance = money(money_account.opening_balance + sum((l.amount for l in statement), ZERO))

        unmatched_statement = [
            {'id': str(l.id), 'date': l.date, 'description': l.description, 'reference': l.reference,
             'amount': money(l.amount)}
            for l in statement.filter(journal_line__isnull=True)]
        unmatched_book = [
            {'id': l.id, 'date': l.entry.date, 'entry_number': l.entry.entry_number,
             'description': l.description or l.entry.description, 'amount': money(_signed(l))}
            for l in BankReconciliationService.book_lines(money_account)
            .filter(entry__date__lte=as_of, statement_line__isnull=True)]
        difference = money(book_balance - statement_balance)
        return {
            'money_account': str(money_account.id), 'as_of': as_of,
            'book_balance': book_balance, 'statement_balance': statement_balance, 'difference': difference,
            'unmatched_statement': unmatched_statement, 'unmatched_book': unmatched_book,
            'reconciled': difference == ZERO and not unmatched_statement and not unmatched_book,
        }
