from django.contrib import admin
from .models import Category, Product, Inventory, LowStockAlert


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'parent', 'is_active', 'created_at')
    list_filter = ('is_active', 'parent')
    search_fields = ('name',)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        'sku', 'name', 'type', 'category', 'unit', 
        'retail_price', 'pack_size', 'carton_size', 'is_active'
    )
    list_filter = ('type', 'is_active', 'category')
    search_fields = ('sku', 'name', 'barcode', 'pack_barcode', 'carton_barcode')
    readonly_fields = ('last_cost',)
    # Organized fieldsets to keep the product page tidy in admin
    fieldsets = (
        ('Basic Information', {
            'fields': ('sku', 'name', 'type', 'category', 'unit', 'is_active', 'created_by')
        }),
        ('Barcodes', {
            'fields': ('barcode', 'pack_barcode', 'carton_barcode')
        }),
        ('Pricing (Base Piece)', {
            'fields': ('cost_price', 'last_cost', 'retail_price', 'wholesale_price', 'wholesale_min_qty', 'tax_rate')
        }),
        ('Packing units', {
            'fields': ('pack_size', 'pack_price', 'carton_size', 'carton_price')
        }),
        ('Stock Thresholds', {
            'fields': ('min_stock_level',)
        }),
    )


@admin.register(Inventory)
class InventoryAdmin(admin.ModelAdmin):
    list_display = (
        'product_sku', 'product_name', 'warehouse', 
        'quantity', 'min_stock_level', 'is_low_stock_status'
    )
    list_filter = ('warehouse', 'product__category')
    search_fields = ('product__sku', 'product__name', 'warehouse__code')

    # Helper methods to display related fields and property cleanly
    def product_sku(self, obj):
        return obj.product.sku
    product_sku.short_description = 'SKU'

    def product_name(self, obj):
        return obj.product.name
    product_name.short_description = 'Product'

    def is_low_stock_status(self, obj):
        return obj.is_low_stock
    is_low_stock_status.boolean = True  # Displays as a beautiful ✔ or ✘ icon
    is_low_stock_status.short_description = 'Low Stock?'


@admin.register(LowStockAlert)
class LowStockAlertAdmin(admin.ModelAdmin):
    list_display = ('product', 'warehouse', 'current_quantity', 'threshold', 'is_resolved', 'created_at')
    list_filter = ('is_resolved', 'warehouse')
    search_fields = ('product__sku', 'product__name')
    list_editable = ('is_resolved',)  # Allows you to check 'resolved' directly from the list view

from .models import InventoryLedger, MonthlyStockClosing  # noqa: E402


@admin.register(InventoryLedger)
class InventoryLedgerAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    list_display = ('created_at', 'product', 'warehouse', 'movement_type', 'quantity', 'balance_after', 'reference')
    list_filter = ('movement_type', 'warehouse')
    search_fields = ('product__sku', 'product__name', 'reference')

    # The ledger is the audit trail of stock: read-only
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(MonthlyStockClosing)
class MonthlyStockClosingAdmin(admin.ModelAdmin):
    search_fields = ('product__sku', 'product__name')
    list_display = ('month', 'product', 'warehouse', 'opening_qty', 'in_qty', 'out_qty', 'closing_qty', 'closing_value')
    list_filter = ('month', 'warehouse')
