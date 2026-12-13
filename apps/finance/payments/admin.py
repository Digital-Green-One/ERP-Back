from django.contrib import admin

from .models import MoneyAccount, MoneyTransfer, Payment


@admin.register(MoneyAccount)
class MoneyAccountAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'type', 'warehouse', 'opening_balance', 'is_default', 'is_active')
    list_filter = ('type', 'is_active', 'warehouse')
    search_fields = ('code', 'name', 'bank_name', 'account_number')


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    date_hierarchy = 'date'
    list_display = ('payment_number', 'type', 'source', 'amount', 'method', 'money_account', 'date', 'created_by')
    list_filter = ('type', 'source', 'method', 'money_account', 'date')
    search_fields = ('payment_number', 'purchase_order__po_number', 'sales_order__order_number')
    readonly_fields = ('payment_number', 'date')

    fieldsets = (
        ('Transaction Profile', {
            'fields': ('payment_number', 'type', 'amount', 'method', 'money_account', 'date', 'created_by')
        }),
        ('Associated Orders (Optional)', {
            'fields': ('purchase_order', 'sales_order'),
            'description': 'Link this transaction to either a purchase invoice (outbound) or sales order (inbound).'
        }),
        ('Notes', {
            'fields': ('notes',),
        }),
    )

    def save_model(self, request, obj, form, change):
        """
        If this payment is assigned to a Purchase Order, ensure the PO 
        recalculates its paid amount and updates statuses immediately.
        """
        super().save_model(request, obj, form, change)
        if obj.purchase_order:
            obj.purchase_order.update_payment()
        if obj.sales_order:
            obj.sales_order.update_payment()


@admin.register(MoneyTransfer)
class MoneyTransferAdmin(admin.ModelAdmin):
    """Read-only: transfers are made through the API, which checks the balance."""
    date_hierarchy = 'date'
    list_display = ('transfer_number', 'date', 'from_account', 'to_account', 'amount', 'reference', 'created_by')
    list_filter = ('from_account', 'to_account')
    search_fields = ('transfer_number', 'reference', 'notes')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
