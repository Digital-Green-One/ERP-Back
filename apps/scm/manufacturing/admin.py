from django.contrib import admin
from .models import BillOfMaterials, BOMItem, ProductionCostComponent, ProductionBatch


class BOMItemInline(admin.TabularInline):
    model = BOMItem
    extra = 1
    autocomplete_fields = ['raw_material']  # Helps if you have thousands of raw materials


class ProductionCostComponentInline(admin.TabularInline):
    model = ProductionCostComponent
    extra = 1


@admin.register(BillOfMaterials)
class BillOfMaterialsAdmin(admin.ModelAdmin):
    list_display = ('finished_product', 'description', 'created_at')
    search_fields = ('finished_product__name', 'finished_product__sku', 'description')
    inlines = [BOMItemInline, ProductionCostComponentInline]


@admin.register(ProductionBatch)
class ProductionBatchAdmin(admin.ModelAdmin):
    date_hierarchy = 'production_date'
    list_display = (
        'batch_number', 'production_date', 'finished_product', 
        'quantity_produced', 'total_cost', 'cost_per_unit', 'warehouse'
    )
    list_filter = ('production_date', 'warehouse', 'finished_product')
    search_fields = ('batch_number', 'finished_product__name', 'finished_product__sku')
    
    # Readonly costs so users don't manually alter calculations that should rely on your logic
    readonly_fields = (
        'material_consumed_cost', 'raw_material_cost', 'coating_cost', 'labor_cost',
        'electricity_cost', 'packaging_cost', 'machine_cost', 'overhead_cost',
        'total_cost', 'cost_per_unit', 'production_date',
    )

    fieldsets = (
        ('Batch Details', {
            'fields': ('batch_number', 'bom', 'finished_product', 'warehouse', 'quantity_produced',
                       'source_name', 'supplier', 'machine', 'operator', 'entry_mode', 'cost_overrides',
                       'is_flagged', 'created_by')
        }),
        ('Costing Analysis (Calculated)', {
            'fields': (
                'material_consumed_cost', 'raw_material_cost', 'coating_cost', 'labor_cost',
                'electricity_cost', 'packaging_cost', 'machine_cost', 'overhead_cost',
                'total_cost', 'cost_per_unit',
            ),
            'description': 'These numbers represent the production cost run down calculated against the BOM schema.'
        }),
        ('Meta', {
            'fields': ('notes', 'production_date')
        }),
    )

    def save_model(self, request, obj, form, change):
        """
        Overriding save_model so that your calculate_costs() method runs automatically 
        whenever a batch is created or updated in the Admin panel.
        """
        # First save the base form information
        super().save_model(request, obj, form, change)
        # Trigger your internal cost breakdown function
        obj.calculate_costs()

from .models import Machine, ProductionRun, ProductionScan, ProductionMismatch  # noqa: E402


@admin.register(Machine)
class MachineAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'warehouse', 'default_bom', 'is_active')
    search_fields = ('code', 'name')
    readonly_fields = ('api_key',)


@admin.register(ProductionRun)
class ProductionRunAdmin(admin.ModelAdmin):
    date_hierarchy = 'started_at'
    search_fields = ('run_number', 'machine__code', 'product__sku')
    list_display = ('run_number', 'machine', 'operator', 'product', 'status',
                    'scanned_quantity', 'manual_quantity', 'counted_quantity', 'started_at')
    list_filter = ('status', 'machine')
    readonly_fields = ('scanned_quantity', 'manual_quantity', 'batch', 'last_scan_at')


@admin.register(ProductionScan)
class ProductionScanAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    search_fields = ('code', 'serial', 'run__run_number')
    list_display = ('created_at', 'machine', 'operator', 'source', 'code', 'serial', 'quantity')
    list_filter = ('source', 'machine')

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ProductionMismatch)
class ProductionMismatchAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    search_fields = ('details', 'run__run_number', 'product__sku')
    list_display = ('created_at', 'type', 'machine', 'operator', 'product', 'difference', 'is_resolved')
    list_filter = ('type', 'is_resolved')
