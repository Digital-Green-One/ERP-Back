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


class TurnTrace(TenantModel):
    """What one turn cost and how it went: metadata only, NEVER message text (conversations may hold payroll answers).
    One row per question or per approval decision; used for the usage report, the rate limit and for finding trouble."""
    QUESTION, DECISION, MCP = 'question', 'decision', 'mcp'
    KINDS = [(QUESTION, 'Question'), (DECISION, 'Approval decision'), (MCP, 'MCP tool call')]
    OK, PAUSED, ERROR, INCOMPLETE = 'ok', 'paused', 'error', 'incomplete'
    STATUSES = [(OK, 'Answered'), (PAUSED, 'Waiting for approval'), (ERROR, 'Failed'), (INCOMPLETE, 'Stopped early')]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')
    conversation = models.ForeignKey(Conversation, on_delete=models.SET_NULL, null=True, related_name='+')
    kind = models.CharField(max_length=10, choices=KINDS)
    status = models.CharField(max_length=12, choices=STATUSES, default=INCOMPLETE)
    model = models.CharField(max_length=80, blank=True, default='')
    latency_ms = models.PositiveIntegerField(default=0)
    model_calls = models.PositiveSmallIntegerField(default=0)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cached_tokens = models.PositiveIntegerField(default=0)
    tools = models.JSONField(default=list, blank=True)          # [{'name': ..., 'ms': ..., 'error': bool}]
    error = models.CharField(max_length=200, blank=True, default='')

    class Meta(TenantModel.Meta):
        indexes = [models.Index(fields=['user', 'kind', 'created_at'])]


class KnowledgeDocument(TenantModel):
    """A company document the assistant may search (a policy, a procedure, a price rule): optional feature
    `assistant.knowledge`. Kept per company; only administrators add or remove them."""
    title = models.CharField(max_length=200)
    text = models.TextField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')

    class Meta(TenantModel.Meta):
        constraints = [models.UniqueConstraint(fields=['organization', 'title'], name='assistant_document_title_per_company')]

    def __str__(self):
        return self.title


class KnowledgeChunk(TenantModel):
    """One searchable piece of a document, with its words counted once when it was added (for the BM25 ranking)."""
    document = models.ForeignKey(KnowledgeDocument, on_delete=models.CASCADE, related_name='chunks')
    position = models.PositiveIntegerField()
    text = models.TextField()
    terms = models.JSONField(default=dict)                 # {word: how many times}
    length = models.PositiveIntegerField(default=0)        # words in the chunk

    class Meta(TenantModel.Meta):
        ordering = ['document_id', 'position']


class McpConnector(TenantModel):
    """Another MCP server whose tools the assistant may use in this company (optional feature `assistant.mcp_client`).

    No secret is stored: `token_env` is the NAME of an environment variable on the server (it must start with MCP_TOKEN_,
    so a connector can never be pointed at another secret such as the Django key), and the token is read from it when a
    call is made. `tools` is what the server offered when an administrator last pressed Refresh, each with the mode the
    administrator chose: off (not offered, the default), ask (every call waits for the user's approval) or read (runs at
    once). The server's own claim that a tool is read-only is shown but never trusted."""
    name = models.CharField(max_length=24)                          # lowercase slug; it is part of every tool name
    url = models.CharField(max_length=500)
    token_env = models.CharField(max_length=80, blank=True, default='')
    is_active = models.BooleanField(default=True)
    tools = models.JSONField(default=list, blank=True)              # [{name, description, input_schema, read_only_hint, mode}]
    checked_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=200, blank=True, default='')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')

    class Meta(TenantModel.Meta):
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['organization', 'name'], name='assistant_connector_name_per_company')]

    def __str__(self):
        return self.name
