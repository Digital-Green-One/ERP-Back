"""
One conversation turn of the assistant, as a stream of events for the screen: tool | token | approval | done | error.

    question ─▶ model ─▶ (tool calls ─▶ ERP API ─▶ results ─▶ model)* ─▶ answer

Rules that keep it safe and consistent:

- **Reads run at once, changes wait.** If the model asks for any write tool, nothing in that round runs. The calls are
  stored (PendingAction) and the screen shows the exact action; the user approves or rejects, and approving runs the
  stored arguments through the ERP API as the user.
- **The saved history is always valid to send back.** The model API needs every tool call answered by a tool result in
  the next message, so a turn is saved only when it ends (an answer) or pauses (an approval), never half-way. After an
  approval the results are saved BEFORE the model is called again, so a failure cannot leave a half-answered call
  behind or lose a change that was made.
- **Only the tools this user may use are offered** (tools.offered), and the session context tells the model which
  modules are off. The API still enforces everything on every call.
"""
import logging
from datetime import datetime, timezone as dt_timezone
from typing import Any, Iterator

from django.conf import settings
from django.db import transaction

from apps.core.system.services import ModuleService, is_platform_admin

from . import tools as toolbox
from .context import SessionContext, build_context
from .llm import LLM, LLMError
from .models import Conversation, Message, PendingAction

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the assistant built into this ERP, used by a business group (stock and purchasing, \
manufacturing, sales and customer dues, HR and payroll, money accounts, expenses and accounting).

Rules:
- Answer only from data returned by your tools. Never invent numbers, SKUs, names or ids.
- Prefer one targeted tool call over many broad ones. Use get_report for totals and trends.
- You see exactly what the signed-in user may see. If a tool returns an error (not permitted, or the module is
  switched off for this company), tell the user plainly; do not retry blindly.
- Money: sales and purchase figures are in the company's currency (below). A customer's "due" is what they still owe;
  a "collection" is money received against old due. Use the cash book and balances for cash and bank, and the trial
  balance / income statement / balance sheet for the books.
- People data (salaries, payslips, advances) is sensitive: show only what a tool returned and only what was asked.
- You may propose a change with a write tool (create_purchase_order, record_expense). The user is shown the exact
  action and must approve it first, so do not ask for confirmation in text: look up real ids with the read tools and
  call the write tool once with complete, correct arguments. Never guess ids. You cannot approve, pay, void, delete or
  edit anything, and you do not record collections: say so and point to the right screen.
- If the user rejects an action, do not retry it.
- Be concise. Use tables for lists. State the date range you assumed.
"""

REJECTED = 'The user rejected this action. Do not retry it; ask what they want instead.'
LATE_ANSWER = '\n\nYou have used all the steps you are allowed: answer now with what you already have, without tools.'
OLD_RESULT_CHARS = 3000        # tool results older than the last few messages are cut to this length when resent
KEEP_RECENT = 4


def _tool_result(use_id: str, text: str, is_error: bool) -> dict:
    block = {'type': 'tool_result', 'tool_use_id': use_id, 'content': text}
    if is_error:
        block['is_error'] = True
    return block


def _is_plain_user_turn(message: dict) -> bool:
    """A user message that starts a question (has text), not one that only carries tool results."""
    return message['role'] == 'user' and any(b.get('type') == 'text' for b in message['content'])


def for_api(history: list[dict]) -> list[dict]:
    """What is actually sent: the last N messages (starting at a question, never at a tool result) with old, large tool
    results shortened. The stored history is untouched."""
    limit = settings.ASSISTANT_HISTORY_MESSAGES
    messages = history[-limit:] if len(history) > limit else list(history)
    start = next((i for i, m in enumerate(messages) if _is_plain_user_turn(m)), None)
    if start is None:
        messages = list(history)        # nothing to cut at: send it whole rather than break the tool pairing
    else:
        messages = messages[start:]
    out = []
    for i, message in enumerate(messages):
        recent = i >= len(messages) - KEEP_RECENT
        blocks = []
        for block in message['content']:
            if not recent and block.get('type') == 'tool_result' and len(str(block.get('content', ''))) > OLD_RESULT_CHARS:
                block = {**block, 'content': str(block['content'])[:OLD_RESULT_CHARS] + ' …[older result shortened]'}
            blocks.append(block)
        out.append({'role': message['role'], 'content': blocks})
    return out


class Assistant:
    def __init__(self, user, gateway, llm: LLM):
        self.user, self.gateway, self.llm = user, gateway, llm

    # ───────────────────────────────────────────── entry points ─────────────────────────────────────────────

    def ask(self, conversation: Conversation, text: str) -> Iterator[dict]:
        """A new question in `conversation`."""
        yield from self._guard(self._ask(conversation, text))

    def decide(self, conversation: Conversation, approved: bool) -> Iterator[dict]:
        """The user's answer to the change(s) the assistant proposed."""
        yield from self._guard(self._decide(conversation, approved))

    def _guard(self, events: Iterator[dict]) -> Iterator[dict]:
        try:
            yield from events
        except LLMError as exc:
            yield {'type': 'error', 'message': str(exc)}
        except Exception:  # noqa: BLE001  (surface a clean message; the detail goes to the log)
            log.exception('Assistant turn failed')
            yield {'type': 'error', 'message': 'Something went wrong. Please try again.'}

    # ─────────────────────────────────────────────── a question ───────────────────────────────────────────────

    def _ask(self, conversation: Conversation, text: str) -> Iterator[dict]:
        pending = self._pending(conversation)
        if pending:
            # the user went on without deciding: that counts as a rejection (every call must be answered)
            self._save(conversation, [{'role': 'user', 'content': self._decide_batch(pending, approved=False)}])
        history = self._history(conversation)
        new = [{'role': 'user', 'content': [{'type': 'text', 'text': text}]}]
        if not conversation.title:
            conversation.title = text.strip()[:80]
        yield from self._run(conversation, history, new)

    # ──────────────────────────────────────────── approve / reject ────────────────────────────────────────────

    def _decide(self, conversation: Conversation, approved: bool) -> Iterator[dict]:
        batch = self._pending(conversation)
        if not batch:
            yield {'type': 'error', 'message': 'Nothing is waiting for approval.'}
            return
        ctx, by_name = self._session()
        results = []
        for action in batch:
            if action.status != PendingAction.PENDING:           # decided before (an interrupted resume): keep its result
                results.append(_tool_result(action.tool_use_id, action.result, action.status != PendingAction.APPROVED))
                continue
            if approved:
                yield {'type': 'tool', 'name': action.name, 'args': action.args}
            results.append(self._decide_one(action, approved, ctx, by_name))
        # saved before the model is called again: the change is made, so it must be on record whatever happens next
        self._save(conversation, [{'role': 'user', 'content': results}])
        yield from self._run(conversation, self._history(conversation), [])

    def _decide_batch(self, batch: list[PendingAction], approved: bool) -> list[dict]:
        ctx, by_name = self._session()
        return [
            _tool_result(a.tool_use_id, a.result, a.status != PendingAction.APPROVED)
            if a.status != PendingAction.PENDING else self._decide_one(a, approved, ctx, by_name)
            for a in batch
        ]

    def _decide_one(self, action: PendingAction, approved: bool, ctx: SessionContext, by_name: dict) -> dict:
        if not approved:
            action.status, action.result = PendingAction.REJECTED, REJECTED
            text, is_error = REJECTED, True
        else:
            tool = by_name.get(action.name)       # still offered? (a module may have been switched off meanwhile)
            if tool is None:
                text, is_error = '{"error": "This action is no longer available."}', True
            else:
                text, is_error = toolbox.execute(tool, action.args, self.gateway, ctx)
            action.status = PendingAction.FAILED if is_error else PendingAction.APPROVED
            action.result = text[:4000]
        action.decided_at = datetime.now(dt_timezone.utc)
        action.save(update_fields=['status', 'result', 'decided_at', 'updated_at'])
        return _tool_result(action.tool_use_id, text, is_error)

    # ─────────────────────────────────────────────── the loop ───────────────────────────────────────────────

    def _session(self):
        """(context, {tool name: Tool} offered to this user) for the company being worked for."""
        states = ModuleService.enabled_map(as_platform_admin=is_platform_admin(self.user))
        ctx = build_context(self.user, states)
        return ctx, {t.name: t for t in toolbox.offered(self.user, ctx, states)}

    def _run(self, conversation: Conversation, history: list[dict], new: list[dict]) -> Iterator[dict]:
        ctx, by_name = self._session()
        definitions = [t.definition() for t in by_name.values()]
        system = f"{SYSTEM_PROMPT}\n{ctx.render()}"

        for _ in range(settings.ASSISTANT_MAX_STEPS):
            final = yield from self._model(system, definitions, history + new)
            blocks = final['content']
            new.append({'role': 'assistant', 'content': blocks})
            calls = [b for b in blocks if b['type'] == 'tool_use']
            if not calls:
                self._save(conversation, new)
                yield {'type': 'done', 'thread_id': str(conversation.id)}
                return
            writes = [c for c in calls if c['name'] in toolbox.WRITE_TOOL_NAMES and c['name'] in by_name]
            if writes:
                self._save(conversation, new, hold=calls)
                yield {'type': 'approval', 'thread_id': str(conversation.id),
                       'calls': [{'id': c['id'], 'name': c['name'], 'args': c['input']} for c in writes]}
                return
            results = []
            for call in calls:
                yield {'type': 'tool', 'name': call['name'], 'args': call['input']}
                results.append(self._run_read(call, by_name, ctx))
            new.append({'role': 'user', 'content': results})

        # out of steps: one last answer from what it has, with no tools to call
        final = yield from self._model(system + LATE_ANSWER, [], history + new)
        new.append({'role': 'assistant', 'content': final['content']})
        self._save(conversation, new)
        yield {'type': 'done', 'thread_id': str(conversation.id)}

    def _model(self, system: str, definitions: list[dict], messages: list[dict]):
        """Streams one model answer (yielding token events) and returns the finished turn."""
        final: dict[str, Any] | None = None
        for kind, value in self.llm.stream(system=system, tools=definitions, messages=for_api(messages)):
            if kind == 'text':
                yield {'type': 'token', 'text': value}
            else:
                final = value
        if final is None:
            raise LLMError('The assistant did not answer. Please try again.')
        return final

    def _run_read(self, call: dict, by_name: dict, ctx: SessionContext) -> dict:
        tool = by_name.get(call['name'])
        if tool is None or tool.write:
            return _tool_result(call['id'], f'{{"error": "Unknown or unavailable tool {call["name"]}."}}', True)
        text, is_error = toolbox.execute(tool, call['input'], self.gateway, ctx)
        return _tool_result(call['id'], text, is_error)

    # ───────────────────────────────────────────── saved history ─────────────────────────────────────────────

    @staticmethod
    def _history(conversation: Conversation) -> list[dict]:
        return [{'role': m.role, 'content': m.content} for m in conversation.messages.all()]

    @staticmethod
    def _pending(conversation: Conversation) -> list[PendingAction]:
        """The calls of the last assistant message, if it is still waiting for its tool results."""
        last = conversation.messages.order_by('-seq').first()
        if last is None or last.role != 'assistant':
            return []
        return list(conversation.actions.filter(message=last).order_by('position'))

    @staticmethod
    @transaction.atomic
    def _save(conversation: Conversation, new: list[dict], hold: list[dict] | None = None) -> None:
        """Writes the turn. `hold` = the tool calls of the last (assistant) message that now wait for the user."""
        conversation.save()
        seq = (conversation.messages.order_by('-seq').values_list('seq', flat=True).first() or 0)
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
                    name=call['name'], args=call['input'], is_write=call['name'] in toolbox.WRITE_TOOL_NAMES)
        new.clear()
