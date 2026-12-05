"""
One conversation turn of the assistant, as a stream of events for the screen: tool | token | approval | done | error.

    question ─▶ model ─▶ (tool calls ─▶ ERP API ─▶ results ─▶ model)* ─▶ answer

This file is only the loop. The pieces it uses: session.py (who, which company, which tools), llm/ (the model),
tools/ (what it can ask), store.py (saving), approvals.py (deciding changes), history.py (message blocks), prompt.py.

Rules that keep it safe and consistent:

- **Reads run at once, changes wait.** If the model asks for any write tool, nothing in that round runs. The calls are
  stored (PendingAction) and the screen shows the exact action; the user approves or rejects, and approving runs the
  stored arguments through the ERP API as the user.
- **The saved history is always valid to send back.** The model API needs every tool call answered by a tool result in
  the next message, so a turn is saved only when it ends (an answer) or pauses (an approval), never half-way. After an
  approval the results are saved BEFORE the model is called again, so a failure cannot leave a half-answered call
  behind or lose a change that was made.
- **Only the tools this user may use are offered** (session.py), and the session context tells the model which
  modules are off. The API still enforces everything on every call.
"""
import logging
import time
from functools import cached_property
from typing import Any, Iterator

from django.conf import settings

from . import approvals, guardrails
from . import tools as toolbox
from .history import for_api, tool_result
from .llm import LLM, LLMError
from .models import Conversation, PendingAction, TurnTrace
from .observability import Trace
from .prompt import LATE_ANSWER
from .session import Session
from .store import ConversationStore

log = logging.getLogger(__name__)


class Assistant:
    def __init__(self, user, gateway, llm: LLM):
        self.user, self.gateway, self.llm = user, gateway, llm
        self.trace: Trace | None = None            # one assistant serves one turn, so one trace

    @cached_property
    def session(self) -> Session:
        """Built once per request, on first use (it reads module switches, reports and permissions)."""
        return Session.build(self.user)

    # ───────────────────────────────────────────── entry points ─────────────────────────────────────────────

    def ask(self, conversation: Conversation, text: str) -> Iterator[dict]:
        """A new question in `conversation`."""
        try:
            guardrails.check_rate(self.user)               # before anything is paid for
        except guardrails.Blocked as exc:
            log.warning('assistant.blocked user=%s reason=rate', self.user.pk)
            yield {'type': 'error', 'message': str(exc)}
            return
        yield from self._guard(self._ask(ConversationStore(conversation), text), conversation, TurnTrace.QUESTION)

    def decide(self, conversation: Conversation, approved: bool) -> Iterator[dict]:
        """The user's answer to the change(s) the assistant proposed."""
        yield from self._guard(self._decide(ConversationStore(conversation), approved), conversation, TurnTrace.DECISION)

    def _guard(self, events: Iterator[dict], conversation: Conversation, kind: str) -> Iterator[dict]:
        """Runs a turn, turns failures into a clean error event, and records how it went (never what was said)."""
        self.trace = trace = Trace(self.user, conversation, kind, getattr(self.llm, 'model', ''))
        try:
            for event in events:
                if event['type'] == 'done':
                    trace.status = TurnTrace.OK
                elif event['type'] == 'approval':
                    trace.status = TurnTrace.PAUSED
                elif event['type'] == 'error':
                    trace.status, trace.error = TurnTrace.ERROR, event['message']
                yield event
        except LLMError as exc:
            trace.status, trace.error = TurnTrace.ERROR, str(exc)
            yield {'type': 'error', 'message': str(exc)}
        except Exception as exc:  # noqa: BLE001  (surface a clean message; the detail goes to the log)
            log.exception('Assistant turn failed')
            trace.status, trace.error = TurnTrace.ERROR, exc.__class__.__name__
            yield {'type': 'error', 'message': 'Something went wrong. Please try again.'}
        finally:
            trace.finish()

    # ─────────────────────────────────────────────── a question ───────────────────────────────────────────────

    def _ask(self, store: ConversationStore, text: str) -> Iterator[dict]:
        pending = store.pending()
        if pending:
            # the user went on without deciding: that counts as a rejection (every call must be answered)
            results = approvals.decide_batch(pending, False, self.session, self.gateway)
            store.save([{'role': 'user', 'content': results}])
        new = [{'role': 'user', 'content': [{'type': 'text', 'text': text}]}]
        if not store.conversation.title:
            store.conversation.title = text.strip()[:80]
        yield from self._run(store, store.history(), new)

    # ──────────────────────────────────────────── approve / reject ────────────────────────────────────────────

    def _decide(self, store: ConversationStore, approved: bool) -> Iterator[dict]:
        batch = store.pending()
        if not batch:
            yield {'type': 'error', 'message': 'Nothing is waiting for approval.'}
            return
        results = []
        for action in batch:
            if action.status != PendingAction.PENDING:           # decided before (an interrupted resume): keep its result
                results.append(approvals.recorded(action))
                continue
            if approved:
                yield {'type': 'tool', 'name': action.name, 'args': action.args}
            started = time.monotonic()
            result = approvals.decide_one(action, approved, self.session, self.gateway)
            if approved:
                self.trace.tool(action.name, started, bool(result.get('is_error')))
            results.append(result)
        # saved before the model is called again: the change is made, so it must be on record whatever happens next
        store.save([{'role': 'user', 'content': results}])
        yield from self._run(store, store.history(), [])

    # ─────────────────────────────────────────────── the loop ───────────────────────────────────────────────

    def _run(self, store: ConversationStore, history: list[dict], new: list[dict]) -> Iterator[dict]:
        session = self.session
        conversation_id = str(store.conversation.id)

        for _ in range(settings.ASSISTANT_MAX_STEPS):
            final = yield from self._model(session.system, session.definitions, history + new)
            blocks = final['content']
            new.append({'role': 'assistant', 'content': blocks})
            calls = [b for b in blocks if b['type'] == 'tool_use']
            if not calls:
                store.save(new)
                yield {'type': 'done', 'thread_id': conversation_id}
                return
            writes = [c for c in calls if c['name'] in session.tools and session.tools[c['name']].write]
            if writes:
                store.save(new, hold=calls, writes={c['name'] for c in writes})
                yield {'type': 'approval', 'thread_id': conversation_id,
                       'calls': [{'id': c['id'], 'name': c['name'], 'args': c['input']} for c in writes]}
                return
            results = []
            for call in calls:
                yield {'type': 'tool', 'name': call['name'], 'args': call['input']}
                results.append(self._run_read(call, session))
            new.append({'role': 'user', 'content': results})

        # out of steps: one last answer from what it has, with no tools to call
        final = yield from self._model(session.system + LATE_ANSWER, [], history + new)
        new.append({'role': 'assistant', 'content': final['content']})
        store.save(new)
        yield {'type': 'done', 'thread_id': conversation_id}

    def _model(self, system: str, definitions: list[dict], messages: list[dict]):
        """Streams one model answer (yielding token events) and returns the finished turn."""
        final: dict[str, Any] | None = None
        started = time.monotonic()
        for kind, value in self.llm.stream(system=system, tools=definitions, messages=for_api(messages)):
            if kind == 'text':
                yield {'type': 'token', 'text': value}
            else:
                final = value
        if final is None:
            raise LLMError('The assistant did not answer. Please try again.')
        self.trace.model_call(started, final.get('usage'))
        return final

    def _run_read(self, call: dict, session: Session) -> dict:
        tool = session.tools.get(call['name'])
        if tool is None or tool.write:
            return tool_result(call['id'], f'{{"error": "Unknown or unavailable tool {call["name"]}."}}', True)
        started = time.monotonic()
        text, is_error = toolbox.execute(tool, call['input'], self.gateway, session.context)
        self.trace.tool(call['name'], started, is_error)
        return tool_result(call['id'], text, is_error, tool.remote)
