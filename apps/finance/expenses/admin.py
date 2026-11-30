from django.contrib import admin

from .models import Expense, ExpenseCategory


@admin.register(ExpenseCategory)
class ExpenseCategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'description', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('name',)


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    """Read-only: expenses are made and voided through the API, which keeps the payment in step."""
    date_hierarchy = 'date'
    list_display = ('expense_number', 'date', 'category', 'amount', 'method', 'money_account', 'warehouse',
                    'payee', 'status')
    list_filter = ('status', 'category', 'method', 'warehouse')
    search_fields = ('expense_number', 'payee', 'reference', 'notes')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
