"""In-app notifications (low stock, production mismatch, drawer short, …). Moved here from accounts."""
from django.conf import settings
from django.db import models

from common.models import TenantModel


class Notification(TenantModel):
    CATEGORY_CHOICES = [
        ('low_stock', 'Low Stock'),
        ('production_mismatch', 'Production Mismatch'),
        ('credit_limit', 'Credit Limit'),
        ('purchase', 'Purchase'),
        ('sales', 'Sales'),
        ('system', 'System'),
    ]

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications')
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES, default='system', db_index=True)
    title = models.CharField(max_length=200)
    message = models.TextField(blank=True, default='')
    entity_type = models.CharField(max_length=100, blank=True, default='')
    entity_id = models.CharField(max_length=100, blank=True, default='')
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'accounts_notification'   # table kept from when this lived in the accounts app
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.recipient}: {self.title}"
