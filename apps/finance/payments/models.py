from django.conf import settings
from django.db import models
from django.utils import timezone
from common.models import TenantModel


class MoneyAccount(TenantModel):
    """
    Where money is kept: a shop's cash drawer, a bank account, a bKash / Nagad wallet.
    Every payment records the account it went into or came out of (see PaymentService).
    """
    TYPE_CHOICES = [
        ('cash', 'Cash'),
        ('bank', 'Bank'),
        ('mobile', 'Mobile wallet'),
    ]
    # which kind of account a payment method lands in
    METHOD_TYPES = {
        'cash': 'cash',
        'mobile_banking': 'mobile',
        'bank_transfer': 'bank',
        'cheque': 'bank',
        'card': 'bank',
    }

    code = models.CharField(max_length=30)
    name = models.CharField(max_length=200)
    type = models.CharField(max_length=10, choices=TYPE_CHOICES)
    # the shop / factory this cash drawer belongs to; empty = company-wide account
    warehouse = models.ForeignKey(
        'warehouse.Warehouse', on_delete=models.PROTECT, null=True, blank=True, related_name='money_accounts'
    )
    bank_name = models.CharField(max_length=200, blank=True, default='')
    account_number = models.CharField(max_length=100, blank=True, default='')
    opening_balance = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    # used for its type when no shop-specific account fits
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['type', 'code']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'code'], name='moneyaccount_code_per_org'),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"


class Payment(TenantModel):
    """
    Every money movement with someone outside the company, in or out: supplier payments,
    customer receipts, both kinds of refund, expenses, salaries and salary advances.
    `type` says the direction, `source` says which part of the system made it.
    """
    TYPE_CHOICES = [
        ('pay_to_supplier', 'Pay to Supplier'),
        ('receive_from_customer', 'Receive from Customer'),
        ('refund_to_customer', 'Refund to Customer'),
        ('refund_from_supplier', 'Refund from Supplier'),
        ('expense', 'Expense'),
        ('salary', 'Salary'),
        ('salary_advance', 'Salary advance'),
    ]
    MONEY_IN = ('receive_from_customer', 'refund_from_supplier')
    MONEY_OUT = ('pay_to_supplier', 'refund_to_customer', 'expense', 'salary', 'salary_advance')
    METHOD_CHOICES = [
        ('cash', 'Cash'),
        ('bank_transfer', 'Bank Transfer'),
        ('cheque', 'Cheque'),
        ('mobile_banking', 'Mobile Banking'),
        ('card', 'Card')
    ]
    SOURCE_CHOICES = [
        ('manual', 'Manual'),
        ('collection', 'Field Collection'),
        ('return', 'Return / Refund'),
        ('portal', 'Portal'),
        ('expense', 'Expense'),
        ('payroll', 'Payroll'),
    ]

    payment_number = models.CharField(max_length=50)
    type = models.CharField(max_length=30, choices=TYPE_CHOICES)
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default='manual', db_index=True)

    purchase_order = models.ForeignKey(
        'purchases.PurchaseOrder', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='payments'
    )
    sales_order = models.ForeignKey(
        'sales.SalesOrder', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='payments'
    )
    # where the money went in / came out; empty only if no account fitted (none set up yet)
    money_account = models.ForeignKey(
        MoneyAccount, on_delete=models.PROTECT, null=True, blank=True, related_name='payments'
    )

    amount = models.DecimalField(max_digits=15, decimal_places=2)
    method = models.CharField(max_length=20, choices=METHOD_CHOICES)
    # business date in TIME_ZONE (auto_now_add would use the server's OS clock)
    date = models.DateField(default=timezone.localdate, editable=False)
    reference = models.CharField(max_length=200, blank=True, default='')
    notes = models.TextField(blank=True, default='')
    created_by = models.ForeignKey('identity.User', on_delete=models.SET_NULL, null=True)

    class Meta(TenantModel.Meta):
        db_table = 'purchases_payment'   # made by the purchases app; kept so no data is moved
        constraints = [
            models.UniqueConstraint(fields=['organization', 'payment_number'], name='payment_payment_number_per_org'),
        ]

    def __str__(self):
        return f"{self.payment_number} - {self.amount}"

    @property
    def is_money_in(self):
        return self.type in self.MONEY_IN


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
        db_table = 'treasury_moneytransfer'   # made by the treasury app; kept so no data is moved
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
        db_table = 'treasury_bankstatementline'   # made by the treasury app; kept so no data is moved
        ordering = ['date', 'created_at']
        indexes = [models.Index(fields=['money_account', 'date'], name='treasury_ba_money_a_0d1e9f_idx')]
        constraints = [
            models.CheckConstraint(condition=~models.Q(amount=0), name='statementline_amount_not_zero'),
        ]

    @property
    def is_matched(self):
        return self.journal_line_id is not None

    def __str__(self):
        return f"{self.date} {self.amount}"
