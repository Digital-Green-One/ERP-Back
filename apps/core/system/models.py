from django.conf import settings
from django.db import models

from common.tenancy import TenantMixin


class ModuleState(TenantMixin, models.Model):
    """A module an organization turned on or off. No row = the module is on (its default)."""
    key = models.CharField(max_length=50)
    enabled = models.BooleanField()
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['key']
        constraints = [models.UniqueConstraint(fields=['organization', 'key'], name='modulestate_key_per_org')]

    def __str__(self):
        return f"{self.key}: {'on' if self.enabled else 'off'}"


class FeatureState(TenantMixin, models.Model):
    """An organization's changes to a feature's defaults: on/off and/or some of its settings. No row = the defaults."""
    key = models.CharField(max_length=100)
    enabled = models.BooleanField(null=True, blank=True)        # None = use the default
    config = models.JSONField(default=dict, blank=True)         # only the settings that were changed
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['key']
        constraints = [models.UniqueConstraint(fields=['organization', 'key'], name='featurestate_key_per_org')]

    def __str__(self):
        return self.key
