from django.contrib import admin
from django.db.models import Sum
from .models import Supplier, PurchaseOrder, PurchaseOrderItem


class PurchaseOrderItemInline(admin.TabularInline):
    model = PurchaseOrderItem
    extra = 1
    autocomplete_fields = ['product']  # Speeds up loading if you have thousands of products
    readonly_fields = ('total',)       # Handled by the model save method


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ('supplier_code', 'company_name', 'contact_person', 'phone', 'user', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('supplier_code', 'company_name', 'contact_person', 'phone', 'email')


@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    list_display = (
        'po_number', 'supplier', 'warehouse', 
        'status', 'total_amount', 'amount_paid', 
        'balance', 'payment_status', 'created_at'
    )
    list_filter = ('status', 'payment_status', 'warehouse', 'supplier')
    search_fields = ('po_number', 'supplier__company_name')
    inlines = [PurchaseOrderItemInline]
    
    # Protect calculated totals from manual modification
    readonly_fields = ('po_number', 'total_amount', 'amount_paid', 'balance', 'payment_status')

    fieldsets = (
        ('Order Details', {
            'fields': ('po_number', 'supplier', 'warehouse', 'status', 'created_by')
        }),
        ('Financial Overview (Calculated)', {
            'fields': ('total_amount', 'amount_paid', 'balance', 'payment_status'),
            'description': 'These metrics are derived directly from the items and linked payments.'
        }),
    )

    def save_formset(self, request, form, formset, change):
        """
        When items are added/removed/updated in the inline table, calculate 
        the PO's total amount and then update payment balances.
        """
        # Save the line items first so they have updated totals
        instances = formset.save()
        
        # Calculate new total amount based on active line items
        obj = form.instance
        po_items_total = obj.items.aggregate(total_sum=Sum('total'))['total_sum'] or 0
        obj.total_amount = po_items_total
        obj.save()
        
        # Recalculate payment milestones
        obj.update_payment()


from .models import GoodsReceipt, GoodsReceiptItem, PurchaseReturn, PurchaseReturnItem  # noqa: E402


class GoodsReceiptItemInline(admin.TabularInline):
    model = GoodsReceiptItem
    extra = 0


@admin.register(GoodsReceipt)
class GoodsReceiptAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    list_filter = ('warehouse',)
    list_display = ('grn_number', 'purchase_order', 'warehouse', 'received_by', 'created_at')
    search_fields = ('grn_number', 'purchase_order__po_number')
    inlines = [GoodsReceiptItemInline]


class PurchaseReturnItemInline(admin.TabularInline):
    model = PurchaseReturnItem
    extra = 0


@admin.register(PurchaseReturn)
class PurchaseReturnAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    list_filter = ('warehouse',)
    list_display = ('return_number', 'purchase_order', 'total_amount', 'created_at')
    search_fields = ('return_number', 'purchase_order__po_number')
    inlines = [PurchaseReturnItemInline]


@admin.register(PurchaseOrderItem)
class PurchaseOrderItemAdmin(admin.ModelAdmin):
    """Query purchased lines across all POs (ordered vs received vs returned)."""
    list_display = ('purchase_order', 'product', 'quantity', 'received_quantity',
                    'returned_quantity', 'unit_cost', 'total', 'created_at')
    list_filter = ('purchase_order__status', 'purchase_order__supplier')
    search_fields = ('purchase_order__po_number', 'product__sku', 'product__name')
    date_hierarchy = 'created_at'
    list_select_related = ('purchase_order', 'product')

    def has_add_permission(self, request):
        return False
