from django.db import models
from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from apps.finance.payments.models import Payment
from common.models import TenantModel


class DailyCollection(TenantModel):
    # every collection becomes Payments, so it accepts exactly the same methods
    METHOD_CHOICES = Payment.METHOD_CHOICES
    SOURCE_CHOICES = [
        ('field', 'Field / Market'),
        ('office', 'Office'),
    ]

    collection_number = models.CharField(max_length=50)
    # business date in TIME_ZONE (auto_now_add would use the server's OS clock)
    date = models.DateField(default=timezone.localdate, editable=False)
    customer = models.ForeignKey(
        'sales.Customer', on_delete=models.PROTECT,
        related_name='collections'
    )
    sales_order = models.ForeignKey(
        'sales.SalesOrder', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='collections'
    )
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    method = models.CharField(max_length=20, choices=METHOD_CHOICES)
    reference = models.CharField(max_length=200, blank=True, default='')
    notes = models.TextField(blank=True, default='')
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default='field')
    # How the amount was spread over the customer's unpaid orders: [{"order", "amount"}]
    allocations = models.JSONField(default=list, blank=True)
    collector = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name='collections_made'
    )

    def __str__(self):
        return f"{self.collection_number}: {self.customer.name} = {self.amount}"

    class Meta:
        ordering = ['-date', '-created_at']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'collection_number'], name='dailycollection_collection_number_per_org'),
        ]


class DailyClosing(TenantModel):
    date = models.DateField()
    warehouse = models.ForeignKey(
        'warehouse.Warehouse', on_delete=models.PROTECT,
        related_name='daily_closings'
    )

    # ── Sales breakdown ──
    total_cash_sales = models.DecimalField(max_digits=15, decimal_places=2, default=0)   # cash + mobile received for sales
    total_card_sales = models.DecimalField(max_digits=15, decimal_places=2, default=0)   # card / bank / cheque
    total_sales = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_refunds = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_due_sales = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_collections = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_expenses = models.DecimalField(max_digits=15, decimal_places=2, default=0)

    # ── Cash handling ──
    cash_in_drawer = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    bank_deposits = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    net_cash_position = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    expected_cash = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    cash_difference = models.DecimalField(max_digits=15, decimal_places=2, default=0)  # drawer - expected

    # ── Summary ──
    total_orders = models.IntegerField(default=0)
    total_outstanding = models.DecimalField(max_digits=15, decimal_places=2, default=0)

    notes = models.TextField(blank=True, default='')
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True
    )

    def __str__(self):
        return f"Closing {self.date} - {self.warehouse.code}"

    class Meta:
        unique_together = ['date', 'warehouse']
        ordering = ['-date']
