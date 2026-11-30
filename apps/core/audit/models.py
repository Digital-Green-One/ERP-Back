"""
Logs: AuditLog (every API request, logins) and ChangeLog (old → new on major records).
Moved here from the accounts app; the database tables keep their old names, so no data moved.
"""
from django.conf import settings
from django.db import models

from common.tenancy import OptionalTenantMixin


class AuditLog(OptionalTenantMixin, models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    user_type = models.CharField(max_length=20, blank=True, default='', db_index=True)
    action = models.CharField(max_length=20, db_index=True)
    entity_type = models.CharField(max_length=100)
    entity_id = models.CharField(max_length=100, blank=True, default='')
    old_values = models.JSONField(null=True, blank=True)
    new_values = models.JSONField(null=True, blank=True)            # what the request sent
    response_data = models.JSONField(null=True, blank=True)         # what the API answered (secrets hidden)
    method = models.CharField(max_length=10, blank=True, default='')
    path = models.CharField(max_length=300, blank=True, default='')
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'accounts_auditlog'   # table kept from when this lived in the accounts app
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.user} {self.action} {self.entity_type}"


class ChangeLog(OptionalTenantMixin, models.Model):
    """
    What changed on a major record, field by field (old → new), and who did it.
    Written automatically for the models listed in apps/core/audit/changelog.py.
    """
    ACTION_CHOICES = [('created', 'Created'), ('updated', 'Updated'), ('deleted', 'Deleted')]

    entity_type = models.CharField(max_length=100, db_index=True)    # e.g. products.Product
    entity_id = models.CharField(max_length=100, db_index=True)
    entity_label = models.CharField(max_length=300, blank=True, default='')   # e.g. "SO-0012" / "SOAP - Soap"
    action = models.CharField(max_length=10, choices=ACTION_CHOICES, db_index=True)
    changes = models.JSONField(default=dict)   # {"field": [old, new]}
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    path = models.CharField(max_length=300, blank=True, default='')   # the API call that made the change
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'accounts_changelog'   # table kept from when this lived in the accounts app
        ordering = ['-created_at']
        indexes = [models.Index(fields=['entity_type', 'entity_id', 'created_at'], name='accounts_ch_entity__a94e23_idx')]

    def __str__(self):
        return f"{self.action} {self.entity_type} {self.entity_label or self.entity_id}"
