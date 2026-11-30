from decimal import Decimal, ROUND_HALF_UP

from django.db import models
from django.utils import timezone

from common.models import TenantModel
from common.phone import normalize_phone

TWO_PLACES = Decimal('0.01')


class Customer(TenantModel):
    TYPE_CHOICES = [
        ('wholesale', 'Wholesale'),
        ('retail', 'Retail'),
        ('distributor', 'Distributor'),
    ]

    customer_code = models.CharField(max_length=50)
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=20)
    # Digits-only form of `phone`, used to find a customer by phone (unique when set)
    phone_normalized = models.CharField(max_length=20, blank=True, default='', db_index=True, editable=False)
    email = models.EmailField(blank=True, default='')
    address = models.TextField(blank=True, default='')
    type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    # Created automatically at checkout from a phone / email that was not in the system
    auto_created = models.BooleanField(default=False)
    credit_limit = models.DecimalField(max_digits=15, decimal_places=2, default=0)  # 0 = no limit
    # Running due from the customer ledger (positive = customer owes us, negative = advance)
    ledger_balance = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)
    # Customer portal login (optional); one per organization (user.customer_profile is this organization's)
    user = models.ForeignKey(
        'accounts.User', on_delete=models.SET_NULL,
        null=True, blank=True, related_name='customer_profiles'
    )

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['organization', 'phone_normalized'],
                condition=~models.Q(phone_normalized=''),
                name='unique_customer_phone',
            ),
            models.UniqueConstraint(fields=['organization', 'user'], condition=models.Q(user__isnull=False),
                                    name='customer_user_per_org'),
            models.UniqueConstraint(fields=['organization', 'customer_code'], name='customer_customer_code_per_org'),
        ]

    def save(self, *args, **kwargs):
        self.phone_normalized = normalize_phone(self.phone)
        if kwargs.get('update_fields') is not None and 'phone' in kwargs['update_fields']:
            kwargs['update_fields'] = list(kwargs['update_fields']) + ['phone_normalized']
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.customer_code} - {self.name}"


class SalesOrder(TenantModel):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('shipped', 'Shipped'),
        ('delivered', 'Delivered'),
        ('cancelled', 'Cancelled'),
    ]
    PAYMENT_STATUS = [
        ('unpaid', 'Unpaid'),
        ('partial', 'Partial'),
        ('paid', 'Paid'),
    ]
    CHANNEL_CHOICES = [
        ('manual', 'Back Office'),
        ('portal', 'Customer Portal'),
    ]

    order_number = models.CharField(max_length=50)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name='sales_orders')
    warehouse = models.ForeignKey('warehouse.Warehouse', on_delete=models.PROTECT)
    order_type = models.CharField(max_length=20)
    channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES, default='manual', db_index=True)

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    subtotal = models.DecimalField(max_digits=15, decimal_places=2, default=0)          # after line discounts, before tax
    discount_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)   # order-level discount
    tax_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    profit = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    returned_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    amount_paid = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    balance = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS, default='unpaid')

    notes = models.TextField(blank=True, default='')
    shipping_address = models.TextField(blank=True, default='')
    carrier = models.CharField(max_length=100, blank=True, default='')
    tracking_number = models.CharField(max_length=100, blank=True, default='')
    confirmed_at = models.DateTimeField(null=True, blank=True)
    shipped_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.TextField(blank=True, default='')

    created_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True)

    class Meta(TenantModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=['organization', 'order_number'], name='salesorder_order_number_per_org'),
        ]

    def __str__(self):
        return self.order_number

    def update_payment(self):
        from apps.finance.payments.models import Payment
        totals = {
            row['type']: row['total']
            for row in Payment.objects.filter(sales_order=self).values('type').annotate(total=models.Sum('amount'))
        }
        paid = (totals.get('receive_from_customer') or 0) - (totals.get('refund_to_customer') or 0)
        self.amount_paid = paid
        if self.status == 'cancelled':
            self.balance = -paid
        else:
            self.balance = self.total_amount - self.returned_amount - paid
        if self.balance <= 0 and (paid > 0 or self.total_amount - self.returned_amount <= 0):
            self.payment_status = 'paid'
        elif paid > 0:
            self.payment_status = 'partial'
        else:
            self.payment_status = 'unpaid'
        self.save(update_fields=['amount_paid', 'balance', 'payment_status', 'updated_at'])


class SalesOrderItem(TenantModel):
    UNIT_CHOICES = [
        ('piece', 'Piece'),
        ('pack', 'Pack'),
        ('carton', 'Carton'),
    ]

    sales_order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey('products.Product', on_delete=models.PROTECT)
    # Base unit (pieces) — this is what stock moves by
    quantity = models.DecimalField(max_digits=15, decimal_places=3)
    unit_price = models.DecimalField(max_digits=15, decimal_places=2)   # per piece
    cost_price = models.DecimalField(max_digits=15, decimal_places=4)   # weighted average cost per piece at sale time
    # How it was sold: e.g. 2 packs @ 130
    sale_unit = models.CharField(max_length=10, choices=UNIT_CHOICES, default='piece')
    sale_quantity = models.DecimalField(max_digits=15, decimal_places=3, null=True, blank=True)
    sale_unit_price = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    discount_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=15, decimal_places=2, default=0)   # net + tax
    line_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    line_profit = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    returned_quantity = models.DecimalField(max_digits=15, decimal_places=3, default=0)  # pieces

    def save(self, *args, **kwargs):
        if self.sale_quantity is None:
            self.sale_quantity = self.quantity
        if self.sale_unit_price is None:
            self.sale_unit_price = self.unit_price
        net = (self.sale_quantity * self.sale_unit_price - self.discount_amount).quantize(TWO_PLACES, ROUND_HALF_UP)
        self.total = net + self.tax_amount
        self.line_cost = (self.quantity * self.cost_price).quantize(TWO_PLACES, ROUND_HALF_UP)
        self.line_profit = net - self.line_cost
        super().save(*args, **kwargs)


class SalesReturn(TenantModel):
    REFUND_CHOICES = [
        ('credit', 'Adjust against due (no cash back)'),
        ('cash', 'Cash'),
        ('card', 'Card'),
        ('mobile_banking', 'Mobile Banking'),
        ('bank_transfer', 'Bank Transfer'),
    ]

    # what kind of goods came back (the two registers the business keeps):
    #   market_return = goods back from the market, resalable;  exchange = swapped for other goods;
    #   damaged / expired = goods that cannot be sold again (never put back into stock)
    TYPE_CHOICES = [
        ('market_return', 'Market return'),
        ('exchange', 'Exchange'),
        ('damaged', 'Damaged'),
        ('expired', 'Expired (date failed)'),
    ]
    NOT_RESALABLE = ('damaged', 'expired')

    return_number = models.CharField(max_length=50)
    # when the goods actually came back (date AND time, always given; created_at is when it was typed in)
    returned_at = models.DateTimeField(db_index=True)
    return_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default='market_return', db_index=True)
    sales_order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name='returns')
    warehouse = models.ForeignKey('warehouse.Warehouse', on_delete=models.PROTECT)
    reason = models.TextField(blank=True, default='')
    refund_method = models.CharField(max_length=20, choices=REFUND_CHOICES, default='credit')
    restocked = models.BooleanField(default=True)
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    refund_paid = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    created_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True)

    class Meta(TenantModel.Meta):
        ordering = ['-returned_at', '-created_at']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'return_number'], name='salesreturn_return_number_per_org'),
        ]

    def __str__(self):
        return self.return_number


class SalesReturnItem(TenantModel):
    sales_return = models.ForeignKey(SalesReturn, on_delete=models.CASCADE, related_name='items')
    order_item = models.ForeignKey(SalesOrderItem, on_delete=models.PROTECT, related_name='return_items')
    product = models.ForeignKey('products.Product', on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=15, decimal_places=3)  # pieces
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    cost = models.DecimalField(max_digits=15, decimal_places=2)


class CustomerLedger(TenantModel):
    """customer_ledgers: every due (debit) and payment/collection (credit) of a customer."""
    ENTRY_TYPES = [
        ('opening', 'Opening Balance'),
        ('sale', 'Sale'),
        ('payment', 'Payment / Collection'),
        ('return', 'Sales Return'),
        ('refund', 'Refund Paid'),
        ('cancel', 'Order Cancelled'),
        ('adjustment', 'Adjustment'),
    ]

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name='ledger_entries')
    date = models.DateField(default=timezone.localdate, db_index=True)
    entry_type = models.CharField(max_length=20, choices=ENTRY_TYPES)
    sales_order = models.ForeignKey(SalesOrder, on_delete=models.SET_NULL, null=True, blank=True, related_name='ledger_entries')
    payment = models.ForeignKey('finance.Payment', on_delete=models.SET_NULL, null=True, blank=True, related_name='ledger_entries')
    reference = models.CharField(max_length=100, blank=True, default='')
    description = models.CharField(max_length=300, blank=True, default='')
    debit = models.DecimalField(max_digits=15, decimal_places=2, default=0)    # customer owes more
    credit = models.DecimalField(max_digits=15, decimal_places=2, default=0)   # customer paid / got credit
    balance_after = models.DecimalField(max_digits=15, decimal_places=2)
    created_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['customer', 'created_at'])]

    def __str__(self):
        return f"{self.customer.customer_code} {self.entry_type} Dr {self.debit} Cr {self.credit}"
