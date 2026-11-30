from django.contrib import admin
from django.db.models import Sum
from .models import Customer, SalesOrder, SalesOrderItem


class SalesOrderItemInline(admin.TabularInline):
    model = SalesOrderItem
    extra = 1
    autocomplete_fields = ['product']  # Speeds up loading for large product catalogs
    # Keep these read-only since they calculate automatically via the item's save() method
    readonly_fields = ('total', 'line_cost', 'line_profit')


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ('customer_code', 'name', 'phone', 'type', 'credit_limit', 'ledger_balance', 'auto_created', 'user', 'is_active')
    readonly_fields = ('ledger_balance',)
    list_filter = ('type', 'is_active', 'auto_created')
    search_fields = ('customer_code', 'name', 'phone', 'phone_normalized', 'email')


@admin.register(SalesOrder)
class SalesOrderAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    list_display = (
        'order_number', 'customer', 'status', 'order_type',
        'total_amount', 'profit', 'balance', 'payment_status', 'created_at'
    )
    list_filter = ('status', 'payment_status', 'order_type', 'warehouse')
    search_fields = ('order_number', 'customer__name', 'customer__customer_code')
    inlines = [SalesOrderItemInline]
    
    # Financial margins and metrics should be protected from manual overriding
    readonly_fields = (
        'order_number', 'total_amount', 'total_cost', 
        'profit', 'amount_paid', 'balance', 'payment_status'
    )

    fieldsets = (
        ('Order Head', {
            'fields': ('order_number', 'customer', 'warehouse', 'order_type', 'status', 'created_by')
        }),
        ('Financial & Margin Metrics (Calculated)', {
            'fields': ('total_amount', 'total_cost', 'profit', 'amount_paid', 'balance', 'payment_status'),
            'description': 'Aggregated values computed directly from individual line item sales metrics.'
        }),
    )

    def save_formset(self, request, form, formset, change):
        """
        When items are modified inside the inline table, calculate the 
        Sales Order's grand totals, total cost, and profit margins.
        """
        # Save inline items first to get individual line calculations
        instances = formset.save()
        
        obj = form.instance
        # Aggregate totals from child items
        aggregates = obj.items.aggregate(
            total_sum=Sum('total'),
            cost_sum=Sum('line_cost'),
            profit_sum=Sum('line_profit')
        )
        
        obj.total_amount = aggregates['total_sum'] or 0
        obj.total_cost = aggregates['cost_sum'] or 0
        obj.profit = aggregates['profit_sum'] or 0
        obj.save()
        
        # Sync payment status using the internal method
        obj.update_payment()

from .models import SalesReturn, SalesReturnItem, CustomerLedger  # noqa: E402


class SalesReturnItemInline(admin.TabularInline):
    model = SalesReturnItem
    extra = 0


@admin.register(SalesReturn)
class SalesReturnAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    list_display = ('return_number', 'sales_order', 'refund_method', 'total_amount', 'refund_paid', 'created_at')
    list_filter = ('refund_method',)
    search_fields = ('return_number', 'sales_order__order_number')
    inlines = [SalesReturnItemInline]


@admin.register(CustomerLedger)
class CustomerLedgerAdmin(admin.ModelAdmin):
    date_hierarchy = 'date'
    list_display = ('date', 'customer', 'entry_type', 'reference', 'debit', 'credit', 'balance_after')
    list_filter = ('entry_type', 'date')
    search_fields = ('customer__name', 'customer__customer_code', 'reference')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SalesOrderItem)
class SalesOrderItemAdmin(admin.ModelAdmin):
    """Query sold lines across all orders (which product, how many, profit)."""
    list_display = ('sales_order', 'product', 'sale_unit', 'sale_quantity', 'quantity',
                    'total', 'line_profit', 'returned_quantity', 'created_at')
    list_filter = ('sale_unit', 'sales_order__channel', 'sales_order__warehouse')
    search_fields = ('sales_order__order_number', 'product__sku', 'product__name')
    date_hierarchy = 'created_at'
    list_select_related = ('sales_order', 'product')

    def has_add_permission(self, request):
        return False
