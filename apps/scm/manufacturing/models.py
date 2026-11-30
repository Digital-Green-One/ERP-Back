import secrets
from decimal import Decimal

from django.db import models
from django.conf import settings
from django.utils import timezone
from common.models import TenantModel

COST_TYPES = [
    ('raw_material', 'Raw Material'),
    ('coating', 'Coating / Chemical'),
    ('labor', 'Labor'),
    ('electricity', 'Electricity / Power'),
    ('packaging', 'Packaging'),
    ('machine', 'Machine / Equipment'),
    ('overhead', 'Overhead / Other'),
]


class BillOfMaterials(TenantModel):
    finished_product = models.ForeignKey(
        'products.Product', on_delete=models.CASCADE,
        related_name='boms',
        limit_choices_to={'type__in': ['finished', 'semi']}
    )
    description = models.TextField(blank=True, default='')

    def __str__(self):
        return f"BOM: {self.finished_product.name}"


class BOMItem(TenantModel):
    bom = models.ForeignKey(
        BillOfMaterials, on_delete=models.CASCADE,
        related_name='items'
    )
    raw_material = models.ForeignKey(
        'products.Product', on_delete=models.CASCADE,
        limit_choices_to={'type__in': ['raw', 'semi']}
    )
    quantity_needed = models.DecimalField(max_digits=15, decimal_places=3)  # per 1 finished unit

    def __str__(self):
        return f"{self.raw_material.name} x {self.quantity_needed}"


class ProductionCostComponent(TenantModel):
    """Extra cost lines of a BOM: coating/chemical, labor, electricity, packaging, machine, overhead."""
    TYPE_CHOICES = COST_TYPES
    BASIS_CHOICES = [
        ('per_unit', 'Per unit produced'),
        ('per_batch', 'Fixed per batch / run'),
    ]

    bom = models.ForeignKey(
        BillOfMaterials, on_delete=models.CASCADE,
        related_name='cost_components'
    )
    type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    basis = models.CharField(max_length=10, choices=BASIS_CHOICES, blank=True, default='')
    description = models.CharField(max_length=300)
    amount = models.DecimalField(max_digits=15, decimal_places=4)

    PER_BATCH_TYPES = ('machine', 'overhead')

    def save(self, *args, **kwargs):
        # Machine / overhead are normally a fixed cost per batch; everything else per unit
        if not self.basis:
            self.basis = 'per_batch' if self.type in self.PER_BATCH_TYPES else 'per_unit'
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.get_type_display()}: {self.description} = {self.amount} ({self.basis})"

    class Meta:
        ordering = ['-created_at']


class Machine(TenantModel):
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=200)
    warehouse = models.ForeignKey('warehouse.Warehouse', on_delete=models.PROTECT, related_name='machines')
    default_bom = models.ForeignKey(BillOfMaterials, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    location = models.CharField(max_length=200, blank=True, default='')
    # Lets a scanner device post scans without a user login (header X-Machine-Key)
    api_key = models.CharField(max_length=64, unique=True, editable=False)
    is_active = models.BooleanField(default=True)

    class Meta(TenantModel.Meta):
        constraints = [
            models.UniqueConstraint(fields=['organization', 'code'], name='machine_code_per_org'),
        ]

    def save(self, *args, **kwargs):
        if not self.api_key:
            self.api_key = secrets.token_hex(24)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.code} - {self.name}"


class ProductionBatch(TenantModel):
    """production_batches: which source / machine made how many pieces at what cost."""
    ENTRY_MODES = [
        ('scan', 'Machine Scan'),
        ('bulk', 'Bulk Entry (no scan)'),
    ]

    batch_number = models.CharField(max_length=50)
    bom = models.ForeignKey(
        BillOfMaterials, on_delete=models.PROTECT,
        related_name='batches'
    )
    finished_product = models.ForeignKey(
        'products.Product', on_delete=models.PROTECT,
        related_name='production_batches'
    )
    warehouse = models.ForeignKey(
        'warehouse.Warehouse', on_delete=models.PROTECT
    )

    # ── Source of this batch, e.g. "Majed" @ 2.00, "Shahadat" @ 2.60 ──
    source_name = models.CharField(max_length=200, blank=True, default='', db_index=True)
    supplier = models.ForeignKey('purchases.Supplier', on_delete=models.SET_NULL, null=True, blank=True)
    machine = models.ForeignKey(Machine, on_delete=models.SET_NULL, null=True, blank=True, related_name='batches')
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    entry_mode = models.CharField(max_length=10, choices=ENTRY_MODES, default='bulk')
    # Per-unit cost for this source, by type: {"raw_material": 1.2, "coating": 0.3, ...}
    cost_overrides = models.JSONField(default=dict, blank=True)
    is_flagged = models.BooleanField(default=False)

    # business date in TIME_ZONE (auto_now_add would use the server's OS clock)
    production_date = models.DateField(default=timezone.localdate, editable=False)
    quantity_produced = models.DecimalField(max_digits=15, decimal_places=3)

    # ── Cost breakdown ──
    material_consumed_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)  # actual BOM stock used
    raw_material_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    coating_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    labor_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    electricity_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    packaging_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    machine_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    overhead_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_cost = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    cost_per_unit = models.DecimalField(max_digits=15, decimal_places=4, default=0)

    notes = models.TextField(blank=True, default='')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True
    )

    def component_totals(self, per_unit_only=False):
        """Cost per type from the BOM's cost components and this batch's per-unit overrides."""
        qty = self.quantity_produced
        totals = {t: Decimal('0') for t, _ in COST_TYPES}
        overrides = {k: Decimal(str(v)) for k, v in (self.cost_overrides or {}).items() if k in totals}
        for comp in self.bom.cost_components.all():
            if comp.type in overrides:
                continue
            if comp.basis == 'per_unit':
                totals[comp.type] += comp.amount * qty
            elif not per_unit_only:
                totals[comp.type] += comp.amount
        for cost_type, per_unit in overrides.items():
            totals[cost_type] += per_unit * qty
        return totals, overrides

    def calculate_costs(self):
        """
        Raw material = actual materials consumed from stock (+ any raw-material cost line),
        unless this batch's source gives its own raw-material price.
        Per-unit lines × quantity, per-batch lines once.
        """
        totals, overrides = self.component_totals()
        if 'raw_material' in overrides:
            self.raw_material_cost = totals['raw_material']
        else:
            self.raw_material_cost = self.material_consumed_cost + totals['raw_material']
        self.coating_cost = totals['coating']
        self.labor_cost = totals['labor']
        self.electricity_cost = totals['electricity']
        self.packaging_cost = totals['packaging']
        self.machine_cost = totals['machine']
        self.overhead_cost = totals['overhead']
        self.total_cost = (
            self.raw_material_cost + self.coating_cost + self.labor_cost +
            self.electricity_cost + self.packaging_cost + self.machine_cost +
            self.overhead_cost
        )
        self.cost_per_unit = (
            self.total_cost / self.quantity_produced if self.quantity_produced > 0 else Decimal('0')
        )
        self.save(update_fields=[
            'raw_material_cost', 'coating_cost', 'labor_cost', 'electricity_cost',
            'packaging_cost', 'machine_cost', 'overhead_cost', 'total_cost', 'cost_per_unit',
            'updated_at',
        ])
        return self.cost_per_unit

    def __str__(self):
        return f"{self.batch_number}: {self.quantity_produced} × {self.finished_product.name}"

    class Meta:
        ordering = ['-production_date', '-created_at']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'batch_number'], name='productionbatch_batch_number_per_org'),
        ]


class ProductionRun(TenantModel):
    """A machine producing one product; every scan adds +1 and stocks the finished piece."""
    STATUS_CHOICES = [
        ('running', 'Running'),
        ('closed', 'Closed'),
    ]

    run_number = models.CharField(max_length=50)
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='runs')
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='production_runs')
    bom = models.ForeignKey(BillOfMaterials, on_delete=models.PROTECT, related_name='runs')
    product = models.ForeignKey('products.Product', on_delete=models.PROTECT, related_name='production_runs')
    warehouse = models.ForeignKey('warehouse.Warehouse', on_delete=models.PROTECT)
    batch = models.OneToOneField(ProductionBatch, on_delete=models.PROTECT, related_name='run')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='running', db_index=True)
    target_quantity = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    scanned_quantity = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    manual_quantity = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    counted_quantity = models.DecimalField(max_digits=15, decimal_places=3, null=True, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    last_scan_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default='')

    @property
    def total_quantity(self):
        return self.scanned_quantity + self.manual_quantity

    def __str__(self):
        return f"{self.run_number} {self.machine.code} ({self.status})"

    class Meta:
        ordering = ['-started_at']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'run_number'], name='productionrun_run_number_per_org'),
        ]


class ProductionScan(TenantModel):
    SOURCE_CHOICES = [
        ('scan', 'Barcode / QR Scan'),
        ('manual', 'Manual Entry'),
    ]

    run = models.ForeignKey(ProductionRun, on_delete=models.CASCADE, related_name='scans')
    machine = models.ForeignKey(Machine, on_delete=models.PROTECT, related_name='scans')
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default='scan', db_index=True)
    code = models.CharField(max_length=200, blank=True, default='')
    serial = models.CharField(max_length=200, null=True, blank=True)  # unique QR per piece, if used
    quantity = models.DecimalField(max_digits=15, decimal_places=3, default=1)
    unit_cost = models.DecimalField(max_digits=15, decimal_places=4, default=0)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    reason = models.CharField(max_length=300, blank=True, default='')

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['machine', 'created_at']), models.Index(fields=['operator', 'created_at'])]
        constraints = [
            models.UniqueConstraint(fields=['organization', 'serial'], name='productionscan_serial_per_org'),
        ]


class ProductionMismatch(TenantModel):
    """Audit flag when stock changes without a scan, counts don't match, or a scan is wrong."""
    TYPE_CHOICES = [
        ('manual_entry', 'Manual Production Entry'),
        ('no_scan_entry', 'Bulk Production Without Scan'),
        ('count_mismatch', 'Physical Count ≠ Scanned'),
        ('duplicate_scan', 'Duplicate Scan'),
        ('wrong_product', 'Wrong Product Scanned'),
        ('material_shortage', 'Raw Material Shortage'),
    ]

    type = models.CharField(max_length=20, choices=TYPE_CHOICES, db_index=True)
    run = models.ForeignKey(ProductionRun, on_delete=models.SET_NULL, null=True, blank=True, related_name='mismatches')
    batch = models.ForeignKey(ProductionBatch, on_delete=models.SET_NULL, null=True, blank=True, related_name='mismatches')
    machine = models.ForeignKey(Machine, on_delete=models.SET_NULL, null=True, blank=True, related_name='mismatches')
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    product = models.ForeignKey('products.Product', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    expected_quantity = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    actual_quantity = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    difference = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    details = models.TextField(blank=True, default='')
    reported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    is_resolved = models.BooleanField(default=False, db_index=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_note = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.get_type_display()} ({self.difference})"
