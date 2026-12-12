"""
Fiscal years and year-end closing.

Closing a year (oldest open year first):
  1. one entry dated the last day of the year turns every income and expense account to zero and puts the
     difference in Retained earnings (account 3300, made on first use); source 'year_close';
  2. the books' lock date (feature accounting.period_lock) moves to that day, so the year can no longer change;
  3. the year is marked closed.
Reopening undoes it, newest closed year first: the closing entry is reversed and the lock date goes back to the
end of the year before. It is refused while the books are locked beyond the year (someone locked them further).

The profit & loss leaves 'year_close' entries out (selectors/statements.py), so a closed year still shows its profit.
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core.system.services import FeatureService, module_enabled
from ..models import Account, AccountMapping, FiscalYear, JournalLine
from .chart import ChartService
from .journal import JournalService

ZERO = Decimal('0')
CLOSE_SOURCE = 'year_close'
LOCK_FEATURE = 'accounting.period_lock'
RETAINED_CODE = '3300'


def _set_lock(day, user):
    """Move the lock date (None = clear it). Switches the feature on when a date is set."""
    if day is None:
        FeatureService.update(LOCK_FEATURE, config={'lock_date': ''}, user=user)
    else:
        FeatureService.update(LOCK_FEATURE, enabled=True, config={'lock_date': day.isoformat()}, user=user)


def retained_earnings_account():
    mapping = AccountMapping.objects.select_related('account').filter(key='retained_earnings').first()
    if mapping:
        return mapping.account
    account = Account.objects.filter(code=RETAINED_CODE).first()
    if account is None:
        parent = ChartService.get('opening_equity').parent or Account.objects.filter(code='3000').first()
        account = Account.objects.create(code=RETAINED_CODE, name='Retained earnings', type='equity',
                                         parent=parent, is_system=True)
    AccountMapping.objects.get_or_create(key='retained_earnings', defaults={'account': account})
    return account


class FiscalYearService:

    @staticmethod
    def create(name, start_date, end_date):
        name = (name or '').strip()
        if not name:
            raise ValueError('A fiscal year needs a name.')
        if end_date <= start_date:
            raise ValueError('The year must end after it starts.')
        clash = FiscalYear.objects.filter(start_date__lte=end_date, end_date__gte=start_date).first()
        if clash:
            raise ValueError(f"These dates overlap {clash.name} ({clash.start_date} – {clash.end_date}).")
        if FiscalYear.objects.filter(name=name).exists():
            raise ValueError(f"There is already a fiscal year called {name}.")
        return FiscalYear.objects.create(name=name, start_date=start_date, end_date=end_date)

    @staticmethod
    def delete(year):
        if year.is_closed:
            raise ValueError(f"{year.name} is closed: reopen it before deleting it.")
        year.delete()

    @staticmethod
    def closing_lines(year):
        """The lines that zero each income / expense account for the year, and the profit (loss if negative)."""
        sums = list(JournalLine.objects.filter(entry__date__gte=year.start_date, entry__date__lte=year.end_date,
                                               account__type__in=('income', 'expense'))
                    .exclude(entry__source_type=CLOSE_SOURCE)
                    .values('account').annotate(debit=Sum('debit'), credit=Sum('credit')))
        accounts = {a.id: a for a in Account.objects.filter(id__in=[r['account'] for r in sums])}
        lines, debit_total, credit_total = [], ZERO, ZERO
        for row in sorted(sums, key=lambda r: accounts[r['account']].code):
            net = (row['debit'] or ZERO) - (row['credit'] or ZERO)       # positive = a net expense
            if not net:
                continue
            lines.append((accounts[row['account']], ZERO if net > 0 else -net, net if net > 0 else ZERO,
                          f"Close {year.name}"))
            debit_total += ZERO if net > 0 else -net
            credit_total += net if net > 0 else ZERO
        return lines, debit_total - credit_total

    @staticmethod
    @transaction.atomic
    def close(year, user=None):
        year = FiscalYear.objects.select_for_update().get(pk=year.pk)
        if year.is_closed:
            raise ValueError(f"{year.name} is already closed.")
        if not module_enabled('accounting'):
            raise ValueError('Switch accounting on to close a year.')
        older = FiscalYear.objects.filter(is_closed=False, end_date__lt=year.start_date).order_by('end_date').first()
        if older:
            raise ValueError(f"Close {older.name} first.")
        if year.end_date >= timezone.localdate():
            raise ValueError(f"{year.name} has not ended yet (it ends on {year.end_date}).")
        locked = JournalService.lock_date()
        if locked and locked >= year.end_date:
            raise ValueError(f"The books are already locked up to {locked}, so the closing entry cannot be posted.")

        lines, profit = FiscalYearService.closing_lines(year)
        entry = None
        if lines:
            lines.append((retained_earnings_account(), ZERO if profit > 0 else -profit, profit if profit > 0 else ZERO,
                          f"Profit of {year.name}" if profit >= 0 else f"Loss of {year.name}"))
            entry = JournalService.post(year.end_date, f"Close fiscal year {year.name}", lines,
                                        source_type=CLOSE_SOURCE, source_id=year.id, event='closed',
                                        reference=year.name, user=user)
        _set_lock(year.end_date, user)
        year.is_closed, year.closed_at, year.closing_entry = True, timezone.now(), entry
        year.closed_by = user if getattr(user, 'is_authenticated', False) else None
        year.save()
        return year

    @staticmethod
    @transaction.atomic
    def reopen(year, user=None):
        year = FiscalYear.objects.select_for_update().get(pk=year.pk)
        if not year.is_closed:
            raise ValueError(f"{year.name} is not closed.")
        later = FiscalYear.objects.filter(is_closed=True, start_date__gt=year.start_date).first()
        if later:
            raise ValueError(f"Reopen {later.name} first.")
        locked = JournalService.lock_date()
        if locked and locked > year.end_date:
            raise ValueError(f"The books are locked up to {locked}, beyond this year: lower the lock date first.")
        previous = (FiscalYear.objects.filter(is_closed=True, end_date__lt=year.start_date)
                    .order_by('-end_date').first())
        _set_lock(previous.end_date if previous else None, user)      # first: the reversal is dated inside the year
        if year.closing_entry_id:
            JournalService.reverse(year.closing_entry, user, date=year.end_date,
                                   description=f"Reopen fiscal year {year.name}", source_type=CLOSE_SOURCE,
                                   source_id=year.id, event='reopened')
        year.is_closed, year.closed_at, year.closed_by, year.closing_entry = False, None, None, None
        year.save()
        return year
