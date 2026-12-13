from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum

from apps.core.system.services import feature_enabled
from apps.finance.payments.models import MoneyAccount, Payment
from common.events import publish
from common.sequences import next_number
from ..models import MoneyTransfer


ZERO = Decimal('0')


def _sum(qs, field='amount'):
    return qs.aggregate(t=Sum(field))['t'] or ZERO


class TreasuryService:

    @staticmethod
    def balance(account, until=None, before=None):
        """Balance at the end of `until` (or before `before`, or now)."""
        payments = Payment.objects.filter(money_account=account)
        transfers_in = MoneyTransfer.objects.filter(to_account=account)
        transfers_out = MoneyTransfer.objects.filter(from_account=account)
        if until is not None:
            payments, transfers_in, transfers_out = (
                qs.filter(date__lte=until) for qs in (payments, transfers_in, transfers_out))
        if before is not None:
            payments, transfers_in, transfers_out = (
                qs.filter(date__lt=before) for qs in (payments, transfers_in, transfers_out))
        return (
            account.opening_balance
            + _sum(payments.filter(type__in=Payment.MONEY_IN))
            - _sum(payments.filter(type__in=Payment.MONEY_OUT))
            + _sum(transfers_in)
            - _sum(transfers_out)
        )

    @staticmethod
    def balances(include_inactive=False):
        accounts = MoneyAccount.objects.select_related('warehouse')
        if not include_inactive:
            accounts = accounts.filter(is_active=True)
        rows = [{
            'id': str(a.id), 'code': a.code, 'name': a.name, 'type': a.type,
            'warehouse': a.warehouse.name if a.warehouse else None,
            'balance': TreasuryService.balance(a),
        } for a in accounts]
        totals = {}
        for row in rows:
            totals[row['type']] = totals.get(row['type'], ZERO) + row['balance']
        return {'accounts': rows, 'totals_by_type': totals, 'total': sum(totals.values(), ZERO)}

    @staticmethod
    def cash_book(account, date_from, date_to):
        """Every movement of one account in a period, with the running balance."""
        opening = TreasuryService.balance(account, before=date_from)
        entries = []
        payments = (Payment.objects.filter(money_account=account, date__gte=date_from, date__lte=date_to)
                    .select_related('sales_order__customer', 'purchase_order__supplier'))
        for p in payments:
            money_in = p.type in Payment.MONEY_IN
            entries.append({
                'date': p.date, 'created_at': p.created_at, 'number': p.payment_number,
                'kind': p.get_type_display(), 'source': p.source,
                'party': _party(p), 'reference': p.reference or _order_number(p),
                'money_in': p.amount if money_in else ZERO, 'money_out': ZERO if money_in else p.amount,
            })
        transfers = (MoneyTransfer.objects.filter(Q(from_account=account) | Q(to_account=account),
                                                  date__gte=date_from, date__lte=date_to)
                     .select_related('from_account', 'to_account'))
        for t in transfers:
            incoming = t.to_account_id == account.id
            other = t.from_account if incoming else t.to_account
            entries.append({
                'date': t.date, 'created_at': t.created_at, 'number': t.transfer_number,
                'kind': 'Transfer in' if incoming else 'Transfer out', 'source': 'transfer',
                'party': f"{other.code} - {other.name}", 'reference': t.reference,
                'money_in': t.amount if incoming else ZERO, 'money_out': ZERO if incoming else t.amount,
            })
        entries.sort(key=lambda e: (e['date'], e['created_at']))
        running = opening
        for e in entries:
            running += e['money_in'] - e['money_out']
            e['balance'] = running
        return {
            'account': {'id': str(account.id), 'code': account.code, 'name': account.name, 'type': account.type},
            'date_from': date_from, 'date_to': date_to,
            'opening_balance': opening,
            'money_in': sum((e['money_in'] for e in entries), ZERO),
            'money_out': sum((e['money_out'] for e in entries), ZERO),
            'closing_balance': running,
            'entries': entries,
        }

    @staticmethod
    @transaction.atomic
    def transfer(from_account_id, to_account_id, amount, user, date=None, reference='', notes=''):
        amount = Decimal(str(amount))
        if amount <= 0:
            raise ValueError('Transfer amount must be greater than zero.')
        if str(from_account_id) == str(to_account_id):
            raise ValueError('Choose two different accounts.')
        # lock both accounts (in a fixed order, so two transfers can't deadlock) before checking the balance
        locked = {str(a.id): a for a in MoneyAccount.objects.select_for_update()
                  .filter(id__in=[from_account_id, to_account_id]).order_by('id')}
        source, target = locked.get(str(from_account_id)), locked.get(str(to_account_id))
        if source is None or target is None:
            raise ValueError('Account not found.')
        if not (source.is_active and target.is_active):
            raise ValueError('Both accounts must be active.')
        if not feature_enabled('treasury.allow_negative_balance'):
            available = TreasuryService.balance(source)
            if amount > available:
                raise ValueError(f"{source.name} has only {available}; cannot transfer {amount}.")
        extra = {'date': date} if date else {}
        transfer = MoneyTransfer.objects.create(
            transfer_number=next_number('MT', MoneyTransfer, 'transfer_number'),
            from_account=source, to_account=target, amount=amount,
            reference=reference, notes=notes,
            created_by=user if getattr(user, 'is_authenticated', False) else None,
            **extra,
        )
        publish('treasury.transfer_created', transfer=transfer)
        return transfer


def _order_number(payment):
    order = payment.sales_order or payment.purchase_order
    return getattr(order, 'order_number', None) or getattr(order, 'po_number', '') or ''


def _party(payment):
    if payment.sales_order_id:
        return payment.sales_order.customer.name
    if payment.purchase_order_id:
        return payment.purchase_order.supplier.company_name
    return payment.notes[:100]
