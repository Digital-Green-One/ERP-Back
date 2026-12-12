from django.db import models
from common.models import TenantModel


class Warehouse(TenantModel):
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=200)
    address = models.TextField(blank=True, default='')
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=['organization', 'code'], name='warehouse_code_per_org'),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"

class StockAdjustment(TenantModel):
    """Stock count / damage / loss correction. Applied immediately and written to the inventory ledger."""
    REASON_CHOICES = [
        ('count', 'Physical Count'),
        ('damage', 'Damaged'),
        ('expired', 'Expired'),
        ('lost', 'Lost / Stolen'),
        ('found', 'Found'),
        ('other', 'Other'),
    ]

    adjustment_number = models.CharField(max_length=50)
    # when it happened (counted, found damaged, found expired …): date AND time, always given.
    # created_at is only when it was typed in.
    adjusted_at = models.DateTimeField(db_index=True)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name='adjustments')
    reason = models.CharField(max_length=20, choices=REASON_CHOICES)
    notes = models.TextField(blank=True, default='')
    created_by = models.ForeignKey('identity.User', on_delete=models.SET_NULL, null=True)

    class Meta(TenantModel.Meta):
        ordering = ['-adjusted_at', '-created_at']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'adjustment_number'], name='stockadjustment_adjustment_number_per_org'),
        ]

    def __str__(self):
        return self.adjustment_number


class StockAdjustmentItem(TenantModel):
    adjustment = models.ForeignKey(StockAdjustment, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey('products.Product', on_delete=models.PROTECT)
    system_quantity = models.DecimalField(max_digits=15, decimal_places=3)
    new_quantity = models.DecimalField(max_digits=15, decimal_places=3)
    difference = models.DecimalField(max_digits=15, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=15, decimal_places=4, default=0)
    value_difference = models.DecimalField(max_digits=15, decimal_places=2, default=0)


class StockTransfer(TenantModel):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('in_transit', 'In Transit'),
        ('received', 'Received'),
        ('cancelled', 'Cancelled'),
    ]

    transfer_number = models.CharField(max_length=50)
    from_warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name='transfers_out')
    to_warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name='transfers_in')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    notes = models.TextField(blank=True, default='')
    created_by = models.ForeignKey('identity.User', on_delete=models.SET_NULL, null=True, related_name='+')
    dispatched_by = models.ForeignKey('identity.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    received_by = models.ForeignKey('identity.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    dispatched_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=['organization', 'transfer_number'], name='stocktransfer_transfer_number_per_org'),
        ]

    def __str__(self):
        return self.transfer_number


class StockTransferItem(TenantModel):
    transfer = models.ForeignKey(StockTransfer, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey('products.Product', on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=15, decimal_places=3)
