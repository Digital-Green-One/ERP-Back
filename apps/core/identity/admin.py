from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from apps.core.organizations.models import Membership
from .models import Role, User


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ('name', 'description')
    search_fields = ('name',)


class MembershipInline(admin.TabularInline):
    """What this login is in each organization (type, role, on/off)."""
    model = Membership
    fk_name = 'user'
    extra = 0
    fields = ('organization', 'user_type', 'role', 'is_active', 'last_used_at')
    readonly_fields = ('last_used_at',)
    autocomplete_fields = ('organization',)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ('email', 'full_name', 'employee_id', 'current_organization', 'is_superuser', 'is_active')
    list_filter = ('is_superuser', 'is_active', 'memberships__user_type')
    search_fields = ('email', 'employee_id', 'first_name', 'last_name')
    ordering = ('email',)
    inlines = [MembershipInline]

    fieldsets = (
        ('Personal Info', {'fields': ('employee_id', 'first_name', 'last_name', 'email', 'phone')}),
        ('Platform', {
            'fields': ('is_active', 'is_superuser', 'is_staff', 'current_organization'),
            'description': 'Superusers are platform admins: they can open every organization. '
                           'Type and role in each organization are under Memberships.',
        }),
        ('Important Dates', {'fields': ('last_login',)}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('email', 'first_name', 'last_name', 'password1', 'password2', 'is_active'),
        }),
    )
