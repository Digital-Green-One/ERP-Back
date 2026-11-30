from django.contrib import admin

from .models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    date_hierarchy = 'created_at'
    list_display = ('created_at', 'recipient', 'category', 'title', 'is_read')
    list_filter = ('category', 'is_read')
    search_fields = ('title', 'recipient__email')
