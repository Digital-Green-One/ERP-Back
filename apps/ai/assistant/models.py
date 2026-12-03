from django.conf import settings
from django.db import models

from common.models import TenantModel


class Conversation(TenantModel):
    """One chat of one user in one company. Only its owner can read or continue it (conversations may hold payroll)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='assistant_conversations')
    title = models.CharField(max_length=200, blank=True, default='')

    class Meta(TenantModel.Meta):
        ordering = ['-updated_at']

    def __str__(self):
        return self.title or str(self.id)


class Message(TenantModel):
    """One turn of the model API, kept as the API wants it: `content` is the list of content blocks
    (text, tool_use, tool_result). The history is therefore always valid to send back: every tool_use is followed by
    its tool_result, because a turn is saved only when it reaches a consistent state."""
    ROLES = [('user', 'user'), ('assistant', 'assistant')]

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages')
    seq = models.PositiveIntegerField()
    role = models.CharField(max_length=10, choices=ROLES)
    content = models.JSONField(default=list)

    class Meta(TenantModel.Meta):
        ordering = ['seq']
        constraints = [models.UniqueConstraint(fields=['conversation', 'seq'], name='assistant_message_seq_per_chat')]


class PendingAction(TenantModel):
    """A tool call the assistant asked for in one assistant message, held until the user decides.
    The arguments are stored here when the assistant proposes them: approving runs exactly these, not what the
    browser sends back. Kept afterwards as the record of what was approved, rejected or failed."""
    PENDING, APPROVED, REJECTED, FAILED = 'pending', 'approved', 'rejected', 'failed'
    STATUSES = [(PENDING, 'Waiting'), (APPROVED, 'Approved and done'), (REJECTED, 'Rejected'), (FAILED, 'Approved but failed')]

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='actions')
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name='actions')   # the assistant message
    position = models.PositiveIntegerField()
    tool_use_id = models.CharField(max_length=100)
    name = models.CharField(max_length=100)
    args = models.JSONField(default=dict)
    is_write = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=STATUSES, default=PENDING)
    result = models.TextField(blank=True, default='')
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta(TenantModel.Meta):
        ordering = ['message_id', 'position']
