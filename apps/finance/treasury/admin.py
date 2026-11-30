from django.contrib import admin

from .models import MoneyTransfer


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
