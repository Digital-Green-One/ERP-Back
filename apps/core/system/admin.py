from django.contrib import admin

from .models import ModuleState, FeatureState


@admin.register(ModuleState)
class ModuleStateAdmin(admin.ModelAdmin):
    """Read-only here: change modules through the API, which checks what depends on what."""
    list_display = ('key', 'enabled', 'updated_by', 'updated_at')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(FeatureState)
class FeatureStateAdmin(admin.ModelAdmin):
    """Read-only here: change features through the API, which checks the settings."""
    list_display = ('key', 'enabled', 'config', 'updated_by', 'updated_at')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
