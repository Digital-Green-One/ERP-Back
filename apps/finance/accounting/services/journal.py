from datetime import date as date_type
from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.system.services import feature_config, feature_enabled
from common.sequences import next_number
from ..models import JournalEntry, JournalLine


ZERO = Decimal('0')


CENT = Decimal('0.01')


def money(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


class JournalService:

    @staticmethod
    def lock_date():
        """Entries dated on or before this date are refused (feature accounting.period_lock)."""
        if not feature_enabled('accounting.period_lock'):
            return None
        value = feature_config('accounting.period_lock').get('lock_date') or ''
        return date_type.fromisoformat(value) if value else None

    @staticmethod
    def find(source_type, source_id, event):
        return JournalEntry.objects.filter(source_type=source_type, source_id=str(source_id), event=event).first()

    @staticmethod
    @transaction.atomic
    def post(date, description, lines, source_type='', source_id='', event='', reference='', user=None,
             is_manual=False, reverses=None):
        """
        lines: [(account, debit, credit, description), …] — zero lines are dropped; debits must equal credits.
        An automatic entry (source_type set) that already exists is returned instead of posted again.
        """
        if source_type:
            existing = JournalService.find(source_type, source_id, event)
            if existing:
                return existing
        date = date or timezone.localdate()
        locked = JournalService.lock_date()
        if locked and date <= locked:
            raise ValueError(f"The books are closed up to {locked}: nothing can be posted on {date}.")

        clean = []
        for account, debit, credit, text in lines:
            debit, credit = money(debit or 0), money(credit or 0)
            # a negative amount belongs on the other side
            if debit < 0:
                debit, credit = ZERO, credit - debit
            if credit < 0:
                debit, credit = debit - credit, ZERO
            if debit or credit:
                clean.append((account, debit, credit, text))
        total_debit = sum((l[1] for l in clean), ZERO)
        total_credit = sum((l[2] for l in clean), ZERO)
        if not clean:
            return None
        if total_debit != total_credit:
            raise ValueError(f"Journal entry does not balance: debit {total_debit} ≠ credit {total_credit}.")
        inactive = [a for a, *_ in clean if not a.is_active]
        if is_manual and inactive:
            raise ValueError(f"Account {inactive[0]} is no longer used.")

        try:
            with transaction.atomic():
                entry = JournalEntry.objects.create(
                    entry_number=next_number('JV', JournalEntry, 'entry_number', width=5),
                    date=date, description=description[:300], reference=str(reference)[:100],
                    source_type=source_type, source_id=str(source_id) if source_type else '', event=event,
                    is_manual=is_manual, reverses=reverses,
                    created_by=user if getattr(user, 'is_authenticated', False) else None,
                )
        except IntegrityError:
            # posted by a concurrent request a moment ago
            return JournalService.find(source_type, source_id, event)
        JournalLine.objects.bulk_create([
            JournalLine(entry=entry, account=account, debit=debit, credit=credit, description=text[:300])
            for account, debit, credit, text in clean
        ])
        return entry

    @staticmethod
    @transaction.atomic
    def reverse(entry, user=None, date=None, description='', source_type='', source_id='', event=''):
        """A new entry with debits and credits swapped. The original stays as it was."""
        if hasattr(entry, 'reversed_by'):
            raise ValueError(f"{entry.entry_number} is already reversed by {entry.reversed_by.entry_number}.")
        lines = [(l.account, l.credit, l.debit, l.description) for l in entry.lines.select_related('account')]
        return JournalService.post(
            date or timezone.localdate(), description or f"Reversal of {entry.entry_number}", lines,
            source_type=source_type, source_id=source_id, event=event, reference=entry.reference,
            user=user, is_manual=not source_type, reverses=entry,
        )
