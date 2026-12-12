from django.conf import settings
from django.db import models

from common.tenancy import TenantMixin
from django.db.models import Q
from django.utils import timezone

from common.models import TenantModel


class Account(TenantModel):
    """
    The chart of accounts. Top-level accounts (no parent) are the report sections:
    1000 Assets · 2000 Liabilities · 3000 Equity · 4000 Income · 5000 Cost of sales · 6000 Operating expenses.
    """
    TYPE_CHOICES = [
        ('asset', 'Asset'),
        ('liability', 'Liability'),
        ('equity', 'Equity'),
        ('income', 'Income'),
        ('expense', 'Expense'),
    ]
    DEBIT_NORMAL = ('asset', 'expense')   # their balance = debit − credit; the others credit − debit

    code = models.CharField(max_length=60)
    name = models.CharField(max_length=200)
    type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    parent = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='children')
    description = models.CharField(max_length=300, blank=True, default='')
    is_system = models.BooleanField(default=False)   # used by automatic posting: can't be deleted or retyped
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['code']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'code'], name='account_code_per_org'),
        ]

    def __str__(self):
        return f"{self.code} {self.name}"

    @property
    def debit_normal(self):
        return self.type in self.DEBIT_NORMAL

    def root(self):
        account = self
        while account.parent_id:
            account = account.parent
        return account


class AccountMapping(TenantMixin, models.Model):
    """
    Which account automatic posting uses for each purpose. Keys:
    receivable, payable, sales, sales_returns, tax, inventory, cogs, production, stock_gain, stock_loss,
    opening_equity, money_type:<cash|bank|mobile>, money_account:<id>, expense_category:<id>, expense_default.
    Admins can point a key at another account (e.g. a category at an existing expense account).
    """
    key = models.CharField(max_length=100)
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name='mappings')

    class Meta:
        ordering = ['key']
        constraints = [models.UniqueConstraint(fields=['organization', 'key'], name='accountmapping_key_per_org')]

    def __str__(self):
        return f"{self.key} → {self.account.code}"


class JournalEntry(TenantModel):
    """
    One balanced journal entry. Automatic entries name the business record they come from
    (source_type + source_id + event); that triple is unique, so nothing is ever posted twice.
    Posted entries are never edited or deleted: a mistake is undone by a reversing entry.
    """
    entry_number = models.CharField(max_length=50)
    date = models.DateField(default=timezone.localdate, db_index=True)
    description = models.CharField(max_length=300, blank=True, default='')
    reference = models.CharField(max_length=100, blank=True, default='', db_index=True)  # SO-…, GRN-…, PAY-…
    source_type = models.CharField(max_length=50, blank=True, default='')
    source_id = models.CharField(max_length=100, blank=True, default='')
    event = models.CharField(max_length=50, blank=True, default='')
    is_manual = models.BooleanField(default=False)
    reverses = models.OneToOneField('self', on_delete=models.PROTECT, null=True, blank=True,
                                    related_name='reversed_by')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ['-date', '-created_at']
        verbose_name_plural = 'journal entries'
        constraints = [
            models.UniqueConstraint(fields=['source_type', 'source_id', 'event'], condition=~Q(source_type=''),
                                    name='journal_one_entry_per_source_event'),
            models.UniqueConstraint(fields=['organization', 'entry_number'], name='journalentry_entry_number_per_org'),
        ]
        indexes = [models.Index(fields=['source_type', 'source_id'])]

    def __str__(self):
        return f"{self.entry_number} {self.date} {self.description}"


class JournalLine(TenantMixin, models.Model):
    entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE, related_name='lines')
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name='lines')
    debit = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    credit = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    description = models.CharField(max_length=300, blank=True, default='')

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f"{self.account.code} Dr {self.debit} Cr {self.credit}"


class FiscalYear(TenantModel):
    """
    A financial year. Closing it posts one entry that moves the year's income and expenses into Retained
    earnings (source 'year_close', which the profit & loss leaves out so the year still shows its profit) and
    moves the books' lock date (feature accounting.period_lock) to the last day of the year.
    """
    name = models.CharField(max_length=60)
    start_date = models.DateField()
    end_date = models.DateField()
    is_closed = models.BooleanField(default=False, editable=False)
    closed_at = models.DateTimeField(null=True, blank=True, editable=False)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                  editable=False, related_name='+')
    closing_entry = models.OneToOneField(JournalEntry, on_delete=models.PROTECT, null=True, blank=True,
                                         editable=False, related_name='closes_year')

    class Meta:
        ordering = ['-start_date']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'name'], name='fiscalyear_name_per_org'),
            models.CheckConstraint(condition=Q(end_date__gt=models.F('start_date')), name='fiscalyear_end_after_start'),
        ]

    def __str__(self):
        return f"{self.name} ({self.start_date} – {self.end_date})"
