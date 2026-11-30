from django.conf import settings
from django.db import models
from django.utils import timezone

from common.models import TenantModel


class ExpenseCategory(TenantModel):
    """Rent, electricity, transport, tea & snacks, repairs …"""
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=300, blank=True, default='')
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'expense categories'
        constraints = [
            models.UniqueConstraint(fields=['organization', 'name'], name='expensecategory_name_per_org'),
        ]

    def __str__(self):
        return self.name


class Expense(TenantModel):
    """Money spent on running the business. Each one is paid by a Payment (type expense)."""
    STATUS_CHOICES = [
        ('posted', 'Posted'),
        ('void', 'Void'),
    ]

    expense_number = models.CharField(max_length=50)
    date = models.DateField(default=timezone.localdate)
    category = models.ForeignKey(ExpenseCategory, on_delete=models.PROTECT, related_name='expenses')
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    method = models.CharField(max_length=20)                     # a Payment method (cash, bank_transfer, …)
    money_account = models.ForeignKey('finance.MoneyAccount', on_delete=models.PROTECT, null=True, blank=True,
                                      related_name='expenses')
    # the shop / factory the expense is for (its daily closing counts it when paid in cash)
    warehouse = models.ForeignKey('warehouse.Warehouse', on_delete=models.PROTECT, null=True, blank=True,
                                  related_name='expenses')
    # optional: the purchase this cost belongs to (freight, unloading, duty …). It only links the two for
    # reading; nothing is copied, so the PO's own payments and the stock cost are not counted twice.
    purchase_order = models.ForeignKey('purchases.PurchaseOrder', on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='expenses')
    payee = models.CharField(max_length=200, blank=True, default='')
    reference = models.CharField(max_length=200, blank=True, default='')   # bill / receipt no.
    notes = models.TextField(blank=True, default='')
    payment = models.OneToOneField('finance.Payment', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='expense')

    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='posted', db_index=True)
    void_reason = models.CharField(max_length=300, blank=True, default='')
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='+')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   related_name='+')

    class Meta:
        ordering = ['-date', '-created_at']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'expense_number'], name='expense_expense_number_per_org'),
        ]

    def __str__(self):
        return f"{self.expense_number}: {self.category.name} {self.amount}"
