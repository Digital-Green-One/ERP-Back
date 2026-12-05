"""Where a conversation is kept. The only code that reads or writes its Message and PendingAction rows."""
from django.db import transaction

from .models import Conversation, Message, PendingAction


class ConversationStore:
    def __init__(self, conversation: Conversation):
        self.conversation = conversation

    def history(self) -> list[dict]:
        """Every saved message, as model-API messages."""
        return [{'role': m.role, 'content': m.content} for m in self.conversation.messages.all()]

    def pending(self) -> list[PendingAction]:
        """The calls of the last assistant message, if it is still waiting for its tool results."""
        last = self.conversation.messages.order_by('-seq').first()
        if last is None or last.role != 'assistant':
            return []
        return list(self.conversation.actions.filter(message=last).order_by('position'))

    @transaction.atomic
    def save(self, new: list[dict], hold: list[dict] | None = None, writes: frozenset | set = frozenset()) -> None:
        """Writes a finished piece of the conversation in one go. `hold` = the tool calls of the last (assistant)
        message that now wait for the user: they are stored with their arguments, to be run only if approved.
        `writes` = the names among them that need the user's decision (changes, and connected tools set to ask)."""
        conversation = self.conversation
        conversation.save()                      # the title, and "last used"
        seq = conversation.messages.order_by('-seq').values_list('seq', flat=True).first() or 0
        saved = []
        for message in new:
            seq += 1
            saved.append(Message.objects.create(conversation=conversation, seq=seq, role=message['role'],
                                                content=message['content']))
        if hold:
            assistant = saved[-1]
            for position, call in enumerate(hold):
                PendingAction.objects.create(
                    conversation=conversation, message=assistant, position=position, tool_use_id=call['id'],
                    name=call['name'], args=call['input'], is_write=call['name'] in writes)
