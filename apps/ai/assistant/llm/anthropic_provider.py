"""Anthropic (Claude) as a provider: reads ANTHROPIC_API_KEY and ASSISTANT_MODEL / _MAX_TOKENS / _TIMEOUT_SECONDS."""
from typing import Any, Iterator

from django.conf import settings

from .base import LLM, LLMError, LLMNotConfigured


class AnthropicLLM:
    name = 'anthropic'

    def __init__(self, api_key: str, model: str, max_tokens: int, timeout: float):
        import anthropic

        self._anthropic = anthropic
        self._client = anthropic.Anthropic(api_key=api_key, timeout=timeout)
        self._model, self._max_tokens = model, max_tokens

    @classmethod
    def configured(cls) -> bool:
        return bool(settings.ANTHROPIC_API_KEY)

    @classmethod
    def from_settings(cls) -> LLM:
        if not cls.configured():
            raise LLMNotConfigured('The assistant is not set up: ANTHROPIC_API_KEY is missing on the server.')
        return cls(settings.ANTHROPIC_API_KEY, settings.ASSISTANT_MODEL, settings.ASSISTANT_MAX_TOKENS,
                   settings.ASSISTANT_TIMEOUT_SECONDS)

    def stream(self, *, system: str, tools: list[dict], messages: list[dict]) -> Iterator[tuple[str, Any]]:
        a = self._anthropic
        try:
            with self._client.messages.stream(
                model=self._model,
                max_tokens=self._max_tokens,
                # the session context and tool list are the same on every step of a turn: let the API reuse them
                system=[{'type': 'text', 'text': system, 'cache_control': {'type': 'ephemeral'}}],
                tools=tools or a.NOT_GIVEN,
                messages=messages,
            ) as stream:
                for text in stream.text_stream:
                    yield 'text', text
                final = stream.get_final_message()
        except a.AuthenticationError as exc:
            raise LLMError('The assistant\'s API key was refused. Ask your administrator to check ANTHROPIC_API_KEY.') from exc
        except a.RateLimitError as exc:
            raise LLMError('The assistant is busy right now. Please try again in a moment.') from exc
        except a.APIConnectionError as exc:
            raise LLMError('The assistant could not reach the AI service. Please try again.') from exc
        except a.APIError as exc:
            raise LLMError(f'The AI service returned an error ({getattr(exc, "status_code", "?")}).') from exc
        content = []
        for block in final.content:
            if block.type == 'text':
                content.append({'type': 'text', 'text': block.text})
            elif block.type == 'tool_use':
                content.append({'type': 'tool_use', 'id': block.id, 'name': block.name, 'input': block.input})
        yield 'final', {'content': content, 'stop_reason': final.stop_reason}
