from django.contrib import admin

from .models import DocumentSequence


@admin.register(DocumentSequence)
class DocumentSequenceAdmin(admin.ModelAdmin):
    """Last number used per document type (PO, SO, PAY, ...). Read-only."""
    list_display = ('key', 'last_number')
    search_fields = ('key',)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
