from django.contrib import admin
from .models import DailyCollection, DailyClosing


@admin.register(DailyCollection)
class DailyCollectionAdmin(admin.ModelAdmin):
    date_hierarchy = 'date'
    list_display = (
        'collection_number', 'date', 'customer_name', 
        'amount', 'method', 'reference', 'collector'
    )
    list_filter = ('method', 'date', 'collector')
    search_fields = (
        'collection_number', 'customer__name', 
        'reference', 'sales_order__order_number'
    )
    readonly_fields = ('collection_number', 'date', 'allocations')
    
    # Organize fields on the collection details page
    fieldsets = (
        ('Collection Info', {
            'fields': ('collection_number', 'date', 'customer', 'sales_order')
        }),
        ('Payment Details', {
            'fields': ('amount', 'method', 'source', 'reference', 'allocations')
        }),
        ('Additional Info', {
            'fields': ('collector', 'notes')
        }),
    )

    # Helper method to display customer name cleanly in the table
    def customer_name(self, obj):
        return obj.customer.name
    customer_name.short_description = 'Customer'


@admin.register(DailyClosing)
class DailyClosingAdmin(admin.ModelAdmin):
    date_hierarchy = 'date'
    list_display = (
        'date', 'warehouse', 'net_cash_position', 
        'total_orders', 'closed_by', 'created_at'
    )
    list_filter = ('warehouse', 'date', 'closed_by')
    search_fields = ('warehouse__code', 'notes')
    ordering = ['-date']

    # Structured layout splitting the financial figures for clear reading
    fieldsets = (
        ('Overview', {
            'fields': ('date', 'warehouse', 'total_orders', 'closed_by')
        }),
        ('Sales Breakdown', {
            'fields': (
                'total_sales', 'total_cash_sales', 'total_card_sales', 'total_due_sales',
                'total_collections', 'total_refunds', 'total_expenses', 'total_outstanding'
            )
        }),
        ('Cash Ledger Verification', {
            'fields': ('cash_in_drawer', 'bank_deposits', 'expected_cash', 'cash_difference', 'net_cash_position'),
            'description': 'Reconciliation data matching physical cash in drawers vs bank records.'
        }),
        ('Meta', {
            'fields': ('notes',),
        }),
    )