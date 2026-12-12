from django.conf import settings
from django.db import models
from django.utils import timezone

from common.models import TenantModel


class MoneyTransfer(TenantModel):
    """Money moved between two of our own accounts, e.g. shop cash deposited to the bank."""
    transfer_number = models.CharField(max_length=50)
    date = models.DateField(default=timezone.localdate)
    from_account = models.ForeignKey('finance.MoneyAccount', on_delete=models.PROTECT, related_name='transfers_out')
    to_account = models.ForeignKey('finance.MoneyAccount', on_delete=models.PROTECT, related_name='transfers_in')
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    reference = models.CharField(max_length=200, blank=True, default='')   # e.g. bank deposit slip no.
    notes = models.TextField(blank=True, default='')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        ordering = ['-date', '-created_at']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'transfer_number'], name='moneytransfer_transfer_number_per_org'),
        ]

    def __str__(self):
        return f"{self.transfer_number}: {self.from_account.code} → {self.to_account.code} {self.amount}"


class BankStatementLine(TenantModel):
    """
    One line of a bank (or mobile wallet) statement. `amount` is signed: positive = money in, negative = money out.
    Reconciling matches it to the journal line that recorded the same money; matching never posts anything.
    """
    money_account = models.ForeignKey('finance.MoneyAccount', on_delete=models.PROTECT, related_name='statement_lines')
    date = models.DateField()
    description = models.CharField(max_length=255, blank=True, default='')
    reference = models.CharField(max_length=100, blank=True, default='')
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    journal_line = models.OneToOneField(
        'accounting.JournalLine', on_delete=models.PROTECT, null=True, blank=True, editable=False,
        related_name='statement_line',
    )

    class Meta:
        ordering = ['date', 'created_at']
        indexes = [models.Index(fields=['money_account', 'date'])]
        constraints = [
            models.CheckConstraint(condition=~models.Q(amount=0), name='statementline_amount_not_zero'),
        ]

    @property
    def is_matched(self):
        return self.journal_line_id is not None

    def __str__(self):
        return f"{self.date} {self.amount}"
