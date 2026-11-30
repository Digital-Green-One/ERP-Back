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
