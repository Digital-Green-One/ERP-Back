"""
Any LangChain chat model as a provider (optional): OpenAI, Google, Ollama, Mistral … whatever LangChain has.

    ASSISTANT_PROVIDER=langchain
    ASSISTANT_LANGCHAIN_MODEL=openai:gpt-4o-mini       ("<provider>:<model>", as LangChain's init_chat_model reads it)

It needs `langchain` and the vendor's package (requirements-optional.txt); nothing here is imported until it is used, so the
assistant runs without LangChain. This file only converts between the assistant's message blocks and LangChain's messages.
The loop, the approvals, the tools and the storage stay ours: LangChain is used as the model layer, not as the engine.
"""
import importlib.util
from typing import Any, Iterator

from django.conf import settings

from .base import LLM, LLMError, LLMNotConfigured


def installed() -> bool:
    return importlib.util.find_spec('langchain_core') is not None


def to_langchain(system: str, messages: list[dict]) -> list:
    """Our messages (role + content blocks) → LangChain messages. A tool_result block becomes a ToolMessage."""
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

    out: list = [SystemMessage(system)]
    for message in messages:
        blocks = message['content']
        text = ''.join(b.get('text', '') for b in blocks if b.get('type') == 'text')
        if message['role'] == 'assistant':
            out.append(AIMessage(content=text, tool_calls=[
                {'name': b['name'], 'args': b['input'], 'id': b['id'], 'type': 'tool_call'}
                for b in blocks if b.get('type') == 'tool_use']))
            continue
        for b in blocks:
            if b.get('type') == 'tool_result':
                out.append(ToolMessage(content=str(b['content']), tool_call_id=b['tool_use_id'], name=b.get('name', '')))
        if text:
            out.append(HumanMessage(text))
    return out


def tools_for(tools: list[dict]) -> list[dict]:
    """Our tool definitions → the OpenAI-style function format every LangChain chat model accepts."""
    return [{'type': 'function', 'function': {'name': t['name'], 'description': t['description'],
                                              'parameters': t['input_schema']}} for t in tools]


class LangChainLLM:
    name = 'langchain'

    def __init__(self, model):
        self._model = model                                  # a LangChain BaseChatModel
        self.model = getattr(model, 'model_name', None) or getattr(model, 'model', '') or 'langchain'

    @classmethod
    def model_name(cls) -> str:
        return settings.ASSISTANT_LANGCHAIN_MODEL

    @classmethod
    def configured(cls) -> bool:
        return bool(settings.ASSISTANT_LANGCHAIN_MODEL) and installed()

    @classmethod
    def from_settings(cls) -> LLM:
        if not settings.ASSISTANT_LANGCHAIN_MODEL:
            raise LLMNotConfigured('The assistant is not set up: ASSISTANT_LANGCHAIN_MODEL is empty (e.g. openai:gpt-4o-mini).')
        try:
            from langchain.chat_models import init_chat_model
        except ImportError as exc:
            raise LLMNotConfigured('LangChain is not installed: pip install -r requirements-optional.txt, plus the '
                                   "vendor's package (e.g. langchain-openai).") from exc
        try:
            return cls(init_chat_model(settings.ASSISTANT_LANGCHAIN_MODEL, max_tokens=settings.ASSISTANT_MAX_TOKENS,
                                       timeout=settings.ASSISTANT_TIMEOUT_SECONDS))
        except Exception as exc:  # noqa: BLE001  (a missing vendor package or key; the detail stays out of the user's screen)
            raise LLMNotConfigured(f"The LangChain model '{settings.ASSISTANT_LANGCHAIN_MODEL}' could not be set up: "
                                   f"{exc.__class__.__name__}.") from exc

    def stream(self, *, system: str, tools: list[dict], messages: list[dict]) -> Iterator[tuple[str, Any]]:
        model = self._model.bind_tools(tools_for(tools)) if tools else self._model
        full = None
        try:
            for chunk in model.stream(to_langchain(system, messages)):
                full = chunk if full is None else full + chunk
                content = chunk.content
                text = content if isinstance(content, str) else ''.join(
                    b.get('text', '') for b in content if isinstance(b, dict) and b.get('type') == 'text')
                if text:
                    yield 'text', text
        except Exception as exc:  # noqa: BLE001
            raise LLMError('The AI service could not answer. Please try again.') from exc
        if full is None:
            raise LLMError('The AI service did not answer. Please try again.')
        content = full.content
        text = content if isinstance(content, str) else ''.join(
            b.get('text', '') for b in content if isinstance(b, dict) and b.get('type') == 'text')
        blocks = ([{'type': 'text', 'text': text}] if text else []) + [
            {'type': 'tool_use', 'id': c['id'], 'name': c['name'], 'input': c['args']} for c in full.tool_calls]
        meta = getattr(full, 'usage_metadata', None) or {}
        yield 'final', {'content': blocks, 'stop_reason': 'tool_use' if full.tool_calls else 'end_turn', 'usage': {
            'input_tokens': meta.get('input_tokens', 0), 'output_tokens': meta.get('output_tokens', 0),
            'cached_tokens': (meta.get('input_token_details') or {}).get('cache_read', 0)}}
