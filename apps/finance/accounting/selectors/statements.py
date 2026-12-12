"""
Financial statements from the journal.

Top-level accounts are the sections, so an account added under 6000 shows up under
"Operating expenses" without code changes.
"""
from decimal import Decimal

from django.db.models import Sum

from ..models import Account, JournalLine

ZERO = Decimal('0')


def _sums(date_from=None, date_to=None, with_closing=True):
    """{account_id: (debit, credit)} for posted lines in the period. Year-end closing entries are left out
    when `with_closing` is False: they only move a year's profit into retained earnings."""
    lines = JournalLine.objects.all()
    if not with_closing:
        lines = lines.exclude(entry__source_type='year_close')
    if date_from:
        lines = lines.filter(entry__date__gte=date_from)
    if date_to:
        lines = lines.filter(entry__date__lte=date_to)
    return {r['account']: (r['debit'] or ZERO, r['credit'] or ZERO)
            for r in lines.values('account').annotate(debit=Sum('debit'), credit=Sum('credit'))}


def _balance(account, debit, credit):
    return debit - credit if account.debit_normal else credit - debit


def _accounts():
    accounts = {a.id: a for a in Account.objects.all()}
    for a in accounts.values():          # attach the root without extra queries
        root = a
        while root.parent_id:
            root = accounts[root.parent_id]
        a.root_account = root
    return accounts


def trial_balance(date_to=None):
    accounts, sums = _accounts(), _sums(date_to=date_to)
    rows, total_debit, total_credit = [], ZERO, ZERO
    for account in sorted(accounts.values(), key=lambda a: a.code):
        debit, credit = sums.get(account.id, (ZERO, ZERO))
        if not debit and not credit:
            continue
        net = debit - credit
        row = {'code': account.code, 'name': account.name, 'type': account.type,
               'debit': net if net > 0 else ZERO, 'credit': -net if net < 0 else ZERO}
        total_debit += row['debit']
        total_credit += row['credit']
        rows.append(row)
    return {'date_to': date_to, 'rows': rows, 'total_debit': total_debit, 'total_credit': total_credit,
            'balanced': total_debit == total_credit}


def _sections(types, sums, accounts):
    """[{section, accounts: [...], total}] for accounts of the given types, grouped by top-level account."""
    sections = {}
    for account in sorted(accounts.values(), key=lambda a: a.code):
        if account.type not in types or account.id not in sums:
            continue
        amount = _balance(account, *sums[account.id])
        if not amount:
            continue
        root = account.root_account
        section = sections.setdefault(root.code, {'code': root.code, 'section': root.name, 'type': root.type,
                                                  'accounts': [], 'total': ZERO})
        section['accounts'].append({'code': account.code, 'name': account.name, 'amount': amount})
        section['total'] += amount
    return list(sections.values())


def profit_and_loss(date_from, date_to):
    accounts, sums = _accounts(), _sums(date_from, date_to, with_closing=False)
    sections = _sections(('income', 'expense'), sums, accounts)
    income = sum((s['total'] for s in sections if s['type'] == 'income'), ZERO)
    cost_of_sales = sum((s['total'] for s in sections if s['code'] == '5000'), ZERO)
    expenses = sum((s['total'] for s in sections if s['type'] == 'expense'), ZERO)
    return {
        'date_from': date_from, 'date_to': date_to, 'sections': sections,
        'income': income, 'cost_of_sales': cost_of_sales, 'gross_profit': income - cost_of_sales,
        'operating_expenses': expenses - cost_of_sales, 'net_profit': income - expenses,
    }


def balance_sheet(date_to):
    accounts, sums = _accounts(), _sums(date_to=date_to)
    sections = _sections(('asset', 'liability', 'equity'), sums, accounts)
    earnings = sum((_balance(a, *sums[a.id]) * (1 if a.type == 'income' else -1)
                    for a in accounts.values() if a.type in ('income', 'expense') and a.id in sums), ZERO)
    total = lambda t: sum((s['total'] for s in sections if s['type'] == t), ZERO)
    assets, liabilities, equity = total('asset'), total('liability'), total('equity') + earnings
    return {
        'date_to': date_to, 'sections': sections, 'retained_earnings': earnings,
        'total_assets': assets, 'total_liabilities': liabilities, 'total_equity': equity,
        'balanced': assets == liabilities + equity,
    }


def account_ledger(account, date_from, date_to):
    """One account's lines in a period with the running balance (in its normal direction)."""
    opening_lines = JournalLine.objects.filter(account=account, entry__date__lt=date_from).aggregate(
        debit=Sum('debit'), credit=Sum('credit'))
    opening = _balance(account, opening_lines['debit'] or ZERO, opening_lines['credit'] or ZERO)
    running, rows = opening, []
    lines = (JournalLine.objects.filter(account=account, entry__date__gte=date_from, entry__date__lte=date_to)
             .select_related('entry').order_by('entry__date', 'entry__created_at', 'id'))
    for line in lines:
        running += _balance(account, line.debit, line.credit)
        rows.append({'date': line.entry.date, 'entry_number': line.entry.entry_number,
                     'description': line.description or line.entry.description, 'reference': line.entry.reference,
                     'debit': line.debit, 'credit': line.credit, 'balance': running})
    return {'account': {'id': str(account.id), 'code': account.code, 'name': account.name, 'type': account.type},
            'date_from': date_from, 'date_to': date_to, 'opening_balance': opening, 'closing_balance': running,
            'rows': rows}
