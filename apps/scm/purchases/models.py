from django.db import models
from common.models import TenantModel


class Supplier(TenantModel):
    supplier_code = models.CharField(max_length=50)
    company_name = models.CharField(max_length=300)
    contact_person = models.CharField(max_length=200, blank=True, default='')
    phone = models.CharField(max_length=20)
    email = models.EmailField(blank=True, default='')
    address = models.TextField(blank=True, default='')
    is_active = models.BooleanField(default=True)
    # Vendor portal login (optional); one per organization (user.vendor_profile is this organization's)
    user = models.ForeignKey(
        'accounts.User', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='vendor_profiles'
    )

    class Meta(TenantModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=['organization', 'supplier_code'], name='supplier_supplier_code_per_org'),
            models.UniqueConstraint(fields=['organization', 'user'], condition=models.Q(user__isnull=False),
                                    name='supplier_user_per_org'),
        ]

    def __str__(self):
        return self.company_name


class PurchaseOrder(TenantModel):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('ordered', 'Ordered'),
        ('partially_received', 'Partially Received'),
        ('received', 'Received'),
        ('cancelled', 'Cancelled'),
    ]
    PAYMENT_STATUS = [
        ('unpaid', 'Unpaid'),
        ('partial', 'Partial'),
        ('paid', 'Paid'),
    ]

    po_number = models.CharField(max_length=50)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name='purchase_orders')
    warehouse = models.ForeignKey('warehouse.Warehouse', on_delete=models.PROTECT)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    return_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    amount_paid = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    # Negative balance = supplier owes us (e.g. after a return on a paid PO)
    balance = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS, default='unpaid')

    expected_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True, default='')
    vendor_acknowledged_at = models.DateTimeField(null=True, blank=True)
    vendor_note = models.TextField(blank=True, default='')
    cancelled_at = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True)

    class Meta(TenantModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=['organization', 'po_number'], name='purchaseorder_po_number_per_org'),
        ]

    def __str__(self):
        return self.po_number

    def update_payment(self):
        totals = {
            row['type']: row['total']
            for row in self.payments.values('type').annotate(total=models.Sum('amount'))
        }
        paid = (totals.get('pay_to_supplier') or 0) - (totals.get('refund_from_supplier') or 0)
        self.amount_paid = paid
        self.balance = self.total_amount - self.return_amount - paid
        if self.status == 'cancelled':
            self.balance = -paid
        if self.balance <= 0 and (paid > 0 or self.total_amount - self.return_amount <= 0):
            self.payment_status = 'paid'
        elif paid > 0:
            self.payment_status = 'partial'
        else:
            self.payment_status = 'unpaid'
        self.save(update_fields=['amount_paid', 'balance', 'payment_status', 'updated_at'])


class PurchaseOrderItem(TenantModel):
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey('products.Product', on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=15, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=15, decimal_places=2)
    total = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    received_quantity = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    returned_quantity = models.DecimalField(max_digits=15, decimal_places=3, default=0)

    @property
    def pending_quantity(self):
        return self.quantity - self.received_quantity

    def save(self, *args, **kwargs):
        self.total = self.quantity * self.unit_cost
        super().save(*args, **kwargs)


class GoodsReceipt(TenantModel):
    """GRN: one delivery from the supplier (a PO can be received in several parts)."""
    grn_number = models.CharField(max_length=50)
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name='receipts')
    warehouse = models.ForeignKey('warehouse.Warehouse', on_delete=models.PROTECT)
    notes = models.TextField(blank=True, default='')
    received_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True)

    class Meta(TenantModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=['organization', 'grn_number'], name='goodsreceipt_grn_number_per_org'),
        ]

    def __str__(self):
        return self.grn_number


class GoodsReceiptItem(TenantModel):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name='items')
    po_item = models.ForeignKey(PurchaseOrderItem, on_delete=models.PROTECT, related_name='receipt_items')
    product = models.ForeignKey('products.Product', on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=15, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=15, decimal_places=2)


class PurchaseReturn(TenantModel):
    return_number = models.CharField(max_length=50)
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name='returns')
    warehouse = models.ForeignKey('warehouse.Warehouse', on_delete=models.PROTECT)
    reason = models.TextField(blank=True, default='')
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    created_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True)

    class Meta(TenantModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=['organization', 'return_number'], name='purchasereturn_return_number_per_org'),
        ]

    def __str__(self):
        return self.return_number


class PurchaseReturnItem(TenantModel):
    purchase_return = models.ForeignKey(PurchaseReturn, on_delete=models.CASCADE, related_name='items')
    po_item = models.ForeignKey(PurchaseOrderItem, on_delete=models.PROTECT, related_name='return_items')
    product = models.ForeignKey('products.Product', on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=15, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=15, decimal_places=2)
    total = models.DecimalField(max_digits=15, decimal_places=2, default=0)
