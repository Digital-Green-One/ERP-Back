from django.contrib import admin

from .models import Account, AccountMapping, JournalEntry, JournalLine


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'type', 'parent', 'is_system', 'is_active')
    list_filter = ('type', 'is_system', 'is_active')
    search_fields = ('code', 'name')


@admin.register(AccountMapping)
class AccountMappingAdmin(admin.ModelAdmin):
    list_display = ('key', 'account')
    search_fields = ('key', 'account__code', 'account__name')


class JournalLineInline(admin.TabularInline):
    model = JournalLine
    extra = 0
    can_delete = False
    readonly_fields = ('account', 'debit', 'credit', 'description')

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    """Read-only: entries are posted by the system or through the API, never edited."""
    date_hierarchy = 'date'
    list_display = ('entry_number', 'date', 'description', 'reference', 'source_type', 'is_manual')
    list_filter = ('source_type', 'is_manual')
    search_fields = ('entry_number', 'reference', 'description')
    inlines = [JournalLineInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
