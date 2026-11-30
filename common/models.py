import uuid
from django.db import models

from .tenancy import TenantMixin


class BaseModel(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
        ordering = ['-created_at']


class TenantModel(TenantMixin, BaseModel):
    """BaseModel that belongs to one organization (see common/tenancy.py). Every business table uses it."""

    class Meta(BaseModel.Meta):
        abstract = True


class DocumentSequence(models.Model):
    """Row-locked counter used to generate unique document numbers."""
    key = models.CharField(max_length=100, primary_key=True)
    last_number = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.key}: {self.last_number}"
