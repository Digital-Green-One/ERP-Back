from django.contrib import admin

from .models import AuditLog, ChangeLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    list_display = ('created_at', 'user', 'user_type', 'action', 'entity_type', 'entity_id', 'status_code', 'ip_address')
    list_filter = ('user_type', 'action', 'entity_type', 'created_at')
    search_fields = ('user__email', 'user__first_name', 'entity_id', 'path')
    readonly_fields = (
        'user', 'user_type', 'action', 'entity_type', 'entity_id', 'old_values', 'new_values', 'response_data',
        'method', 'path', 'status_code', 'ip_address', 'user_agent', 'created_at',
    )

    # Audit logs should typically be read-only in the admin panel to prevent tampering
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ChangeLog)
class ChangeLogAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    list_display = ('created_at', 'user', 'action', 'entity_type', 'entity_label')
    list_filter = ('action', 'entity_type')
    search_fields = ('entity_label', 'entity_id', 'user__email')
    readonly_fields = ('entity_type', 'entity_id', 'entity_label', 'action', 'changes', 'user', 'path', 'created_at')

    # the change history must not be edited
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
