from decimal import Decimal

from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone

from common.models import TenantModel

# Selling prices kept in the price history (ProductPrice). The values on Product are always the active row.
PRICE_FIELDS = ('retail_price', 'wholesale_price', 'pack_price', 'carton_price')


class Category(TenantModel):
    name = models.CharField(max_length=200)
    parent = models.ForeignKey(
        'self', on_delete=models.CASCADE,
        null=True, blank=True, related_name='children'
    )
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name_plural = 'categories'
        ordering = ['-created_at']


class Product(TenantModel):
    TYPE_CHOICES = [
        ('finished', 'Finished'),
        ('raw', 'Raw'),
        ('semi', 'Semi'),
    ]

    sku = models.CharField(max_length=100)
    name = models.CharField(max_length=500)
    type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='products'
    )

    # ── Base unit ──
    unit = models.CharField(max_length=20, default='pcs')

    # ── Pricing (per piece) ──
    cost_price = models.DecimalField(max_digits=15, decimal_places=4, default=0)  # weighted average cost
    wholesale_price = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    retail_price = models.DecimalField(max_digits=15, decimal_places=2, default=0)

    # ── Barcodes for scanning ──
    barcode = models.CharField(max_length=100, blank=True, default='', db_index=True)
    # Scanning one of these tells the seller the customer is taking a whole pack / carton
    pack_barcode = models.CharField(max_length=100, blank=True, default='', db_index=True)
    carton_barcode = models.CharField(max_length=100, blank=True, default='', db_index=True)

    # ── Wholesale tier: buying at least this many pieces gets wholesale_price (0 = off) ──
    wholesale_min_qty = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    # ── Minimum order for wholesale / distributor customers: they must buy at least this many
    #    pieces of the product in one order (0 = no minimum) ──
    wholesale_moq = models.DecimalField(max_digits=15, decimal_places=3, default=0)

    # ── VAT / tax percentage added on top of the selling price ──
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)

    # cost_price above is the weighted average cost; last_cost is the most recent purchase/batch cost
    last_cost = models.DecimalField(max_digits=15, decimal_places=4, default=0)

    # ── Packing units ──
    pack_size = models.IntegerField(default=1)            # 1 pack = X pcs
    pack_price = models.DecimalField(                     # price per pack
        max_digits=15, decimal_places=2, default=0
    )
    carton_size = models.IntegerField(default=1)          # 1 carton = X pcs
    carton_price = models.DecimalField(                   # price per carton
        max_digits=15, decimal_places=2, default=0
    )

    # ── Low stock threshold ──
    min_stock_level = models.DecimalField(                # alert when below this
        max_digits=15, decimal_places=3, default=0
    )

    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        'identity.User', on_delete=models.SET_NULL,
        null=True, blank=True
    )

    def __str__(self):
        return f"{self.sku} - {self.name}"

    def save(self, *args, **kwargs):
        # Every product gets scannable codes: a missing piece / pack / carton barcode is generated.
        from .barcodes import fill_missing_barcodes
        generated = fill_missing_barcodes(self)
        update_fields = kwargs.get('update_fields')
        if generated and update_fields is not None:
            kwargs['update_fields'] = update_fields = {*update_fields, *generated}
        with transaction.atomic():
            super().save(*args, **kwargs)
            # saves that don't touch prices (e.g. stock receipts updating cost) skip the history check
            if update_fields is None or set(update_fields) & set(PRICE_FIELDS):
                self.record_price_change()

    def record_price_change(self):
        """
        Keep exactly one active ProductPrice row matching the prices on this product. When the prices
        change, the old row is closed (inactive, with an end date) and a new active row is added.
        Set `_price_note` / `_price_changed_by` on the instance before saving to label the change.
        """
        current = self.prices.select_for_update().filter(is_active=True).first()
        values = {f: Decimal(str(getattr(self, f) or 0)) for f in PRICE_FIELDS}
        if current and all(getattr(current, f) == v for f, v in values.items()):
            return current
        now = timezone.now()
        if current:
            current.is_active = False
            current.effective_to = now
            current.save(update_fields=['is_active', 'effective_to', 'updated_at'])
        user = getattr(self, '_price_changed_by', None)
        return ProductPrice.objects.create(
            product=self, is_active=True, effective_from=now,
            note=(getattr(self, '_price_note', '') or ('Price changed' if current else 'First price'))[:300],
            changed_by=user if getattr(user, 'is_authenticated', False) else None,
            **values,
        )

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['type', 'is_active']),
        ]
        constraints = [
            models.UniqueConstraint(fields=['organization', 'sku'], name='product_sku_per_org'),
        ]


class ProductPrice(TenantModel):
    """
    Selling-price history of a product. Exactly one row per product is active: the price in use now,
    which is also copied on the Product itself (so pricing code reads it from there). Old rows are
    kept inactive with the period they were valid for. Each sale line also stores its own price.
    """
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='prices')
    retail_price = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    wholesale_price = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    pack_price = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    carton_price = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)
    effective_from = models.DateTimeField(default=timezone.now)
    effective_to = models.DateTimeField(null=True, blank=True)   # set when replaced
    note = models.CharField(max_length=300, blank=True, default='')
    changed_by = models.ForeignKey('identity.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-effective_from']
        constraints = [
            # the database itself guarantees a single active price per product
            models.UniqueConstraint(fields=['product'], condition=Q(is_active=True),
                                    name='one_active_price_per_product'),
        ]

    def __str__(self):
        return f"{self.product.sku} retail {self.retail_price} ({'active' if self.is_active else 'old'})"


class Inventory(TenantModel):
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE,
        related_name='inventory_records'
    )
    warehouse = models.ForeignKey(
        'warehouse.Warehouse', on_delete=models.CASCADE,
        related_name='inventory_records'
    )
    quantity = models.DecimalField(max_digits=15, decimal_places=3, default=0)

    # ── per-warehouse stock levels ──
    min_stock_level = models.DecimalField(
        max_digits=15, decimal_places=3, default=0
    )
    max_stock_level = models.DecimalField(
        max_digits=15, decimal_places=3, default=0
    )

    @property
    def is_low_stock(self):
        threshold = self.min_stock_level or self.product.min_stock_level
        if threshold <= 0:
            return False
        return self.quantity <= threshold

    class Meta:
        ordering = ['-created_at']
        unique_together = ['product', 'warehouse']

    def __str__(self):
        return f"{self.product.sku} @ {self.warehouse.code}: {self.quantity}"
    


class LowStockAlert(TenantModel):
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE,
        related_name='stock_alerts'
    )
    warehouse = models.ForeignKey(
        'warehouse.Warehouse', on_delete=models.CASCADE,
        related_name='stock_alerts'
    )
    current_quantity = models.DecimalField(max_digits=15, decimal_places=3)
    threshold = models.DecimalField(max_digits=15, decimal_places=3)
    is_resolved = models.BooleanField(default=False)

    def __str__(self):
        return f"LOW: {self.product.sku} @ {self.warehouse.code} ({self.current_quantity})"

    class Meta:
        ordering = ['-created_at']


class InventoryLedger(TenantModel):
    """Every stock in/out. Monthly "how many came in, how many went out" is built from this table."""
    TYPE_CHOICES = [
        ('opening', 'Opening Stock'),
        ('purchase', 'Purchase Receipt'),
        ('purchase_return', 'Purchase Return'),
        ('sale', 'Sale'),
        ('sale_return', 'Sales Return'),
        ('sale_cancel', 'Sale Cancelled'),
        ('production_in', 'Production Output'),
        ('production_out', 'Production Consumption'),
        ('transfer_in', 'Transfer In'),
        ('transfer_out', 'Transfer Out'),
        ('adjustment', 'Adjustment'),
    ]
    IN_TYPES = ('opening', 'purchase', 'sale_return', 'sale_cancel', 'production_in', 'transfer_in')

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='ledger_entries')
    warehouse = models.ForeignKey('warehouse.Warehouse', on_delete=models.PROTECT, related_name='ledger_entries')
    movement_type = models.CharField(max_length=20, choices=TYPE_CHOICES, db_index=True)
    quantity = models.DecimalField(max_digits=15, decimal_places=3)  # + in, - out
    balance_after = models.DecimalField(max_digits=15, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=15, decimal_places=4, default=0)
    # the product's weighted average cost right after this movement (cost history); empty on old rows
    avg_cost_after = models.DecimalField(max_digits=15, decimal_places=4, null=True, blank=True)
    reference = models.CharField(max_length=100, blank=True, default='', db_index=True)
    notes = models.CharField(max_length=300, blank=True, default='')
    created_by = models.ForeignKey('identity.User', on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['product', 'warehouse', 'created_at'])]

    def __str__(self):
        return f"{self.movement_type} {self.product.sku} {self.quantity:+}"


class MonthlyStockClosing(TenantModel):
    """Saved month-end snapshot: opening + in - out = closing, per product and warehouse."""
    month = models.DateField(help_text='First day of the month')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='monthly_closings')
    warehouse = models.ForeignKey('warehouse.Warehouse', on_delete=models.CASCADE, related_name='monthly_closings')
    opening_qty = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    in_qty = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    out_qty = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    closing_qty = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    breakdown = models.JSONField(default=dict, blank=True)
    average_cost = models.DecimalField(max_digits=15, decimal_places=4, default=0)
    closing_value = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    closed_by = models.ForeignKey('identity.User', on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        unique_together = ['month', 'product', 'warehouse']
        ordering = ['-month']
