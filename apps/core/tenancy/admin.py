from django.contrib import admin

from .models import Membership, Organization


class MembershipInline(admin.TabularInline):
    model = Membership
    fk_name = 'organization'
    extra = 0
    fields = ('user', 'user_type', 'role', 'is_active', 'last_used_at')
    readonly_fields = ('last_used_at',)
    autocomplete_fields = ('user',)


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    """New organizations are best made in the app (Platform → Organizations): that also installs their starter data."""
    list_display = ('name', 'slug', 'currency', 'timezone', 'is_active', 'setup_completed_at', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('name', 'slug', 'legal_name')
    readonly_fields = ('setup_completed_at', 'created_by', 'created_at', 'updated_at')
    inlines = [MembershipInline]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False   # switch it off instead: its records stay


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ('user', 'organization', 'user_type', 'role', 'is_active', 'last_used_at')
    list_filter = ('organization', 'user_type', 'is_active')
    search_fields = ('user__email', 'organization__name')
    autocomplete_fields = ('user', 'organization')
