from django.contrib import admin
from .models import Warehouse


@admin.register(Warehouse)
class WarehouseAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'is_active', 'created_at')
    list_filter = ('is_active',)
    
    # search_fields is critical here. It enables autocomplete_fields 
    # to work when referencing Warehouse from other admin models.
    search_fields = ('code', 'name')
    ordering = ('code',)

    fieldsets = (
        ('Warehouse Information', {
            'fields': ('code', 'name', 'is_active')
        }),
        ('Location Details', {
            'fields': ('address',),
        }),
    )

from .models import StockAdjustment, StockAdjustmentItem, StockTransfer, StockTransferItem  # noqa: E402


class StockAdjustmentItemInline(admin.TabularInline):
    model = StockAdjustmentItem
    extra = 0
    can_delete = False
    readonly_fields = ('product', 'system_quantity', 'new_quantity', 'difference', 'unit_cost', 'value_difference')


@admin.register(StockAdjustment)
class StockAdjustmentAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    search_fields = ('adjustment_number', 'notes')
    list_display = ('adjustment_number', 'warehouse', 'reason', 'created_by', 'created_at')
    list_filter = ('reason', 'warehouse')
    inlines = [StockAdjustmentItemInline]

    def has_add_permission(self, request):
        return False  # use the API so stock and the ledger stay in sync


class StockTransferItemInline(admin.TabularInline):
    model = StockTransferItem
    extra = 0


@admin.register(StockTransfer)
class StockTransferAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    search_fields = ('transfer_number',)
    list_display = ('transfer_number', 'from_warehouse', 'to_warehouse', 'status', 'created_at')
    list_filter = ('status',)
    inlines = [StockTransferItemInline]
    readonly_fields = ('status', 'dispatched_at', 'received_at')
