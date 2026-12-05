"""
Any model behind an OpenAI-style `/chat/completions` API, with nothing to install (plain HTTP, standard library only).

That one protocol is spoken by most model services and servers, so these providers are presets of one class:

    ASSISTANT_PROVIDER   needs                                     endpoint (override with <NAME>_BASE_URL)
    openrouter           OPENROUTER_API_KEY                        https://openrouter.ai/api/v1       (hundreds of models)
    google               GOOGLE_API_KEY (or GEMINI_API_KEY)        https://generativelanguage.googleapis.com/v1beta/openai
    openai               OPENAI_API_KEY                            https://api.openai.com/v1
    groq                 GROQ_API_KEY                              https://api.groq.com/openai/v1
    ollama               nothing (a model on your own server)      http://127.0.0.1:11434/v1          (OLLAMA_BASE_URL)
    openai_compatible    ASSISTANT_BASE_URL (+ ASSISTANT_API_KEY)  vLLM, LM Studio, llama.cpp, Together, DeepSeek, Mistral …

and always `ASSISTANT_MODEL` (the vendor's own model name, e.g. `google/gemini-2.0-flash-001` on OpenRouter, `llama3.1` on Ollama).
The assistant needs a model that supports tool calling; small local models often do not call tools reliably.

This file converts between the assistant's message blocks and the OpenAI format, and reads the streamed answer
(server-sent events). Anthropic has its own provider (anthropic_provider.py) because it speaks its own protocol.
"""
import json
import os
import socket
import urllib.error
import urllib.request
from typing import Any, Iterator

from django.conf import settings

from .base import LLM, LLMError, LLMNotConfigured


def to_openai(system: str, messages: list[dict]) -> list[dict]:
    """Our messages (role + content blocks) → OpenAI chat messages. A tool_result block becomes a `tool` message."""
    out: list[dict] = [{'role': 'system', 'content': system}]
    for message in messages:
        blocks = message['content']
        text = ''.join(b.get('text', '') for b in blocks if b.get('type') == 'text')
        if message['role'] == 'assistant':
            entry: dict = {'role': 'assistant', 'content': text or None}
            calls = [{'id': b['id'], 'type': 'function', 'function': {'name': b['name'], 'arguments': json.dumps(b['input'])}}
                     for b in blocks if b.get('type') == 'tool_use']
            if calls:
                entry['tool_calls'] = calls
            out.append(entry)
            continue
        for b in blocks:                                    # the answers to the tool calls come first
            if b.get('type') == 'tool_result':
                out.append({'role': 'tool', 'tool_call_id': b['tool_use_id'], 'content': str(b['content'])})
        if text:
            out.append({'role': 'user', 'content': text})
    return out


def tools_for(tools: list[dict]) -> list[dict]:
    """Our tool definitions → the function format of the OpenAI API (also what LangChain chat models take)."""
    return [{'type': 'function', 'function': {'name': t['name'], 'description': t['description'],
                                              'parameters': t['input_schema']}} for t in tools]


def _setting(name: str) -> str:
    """A Django setting, else the environment variable of the same name: a new provider's keys need no edit in settings.py."""
    return getattr(settings, name, '') or os.environ.get(name, '')


# every provider class below adds itself here under its `name`: a new preset is one small class, nothing else to edit
REGISTRY: dict[str, type['OpenAICompatibleLLM']] = {}


class OpenAICompatibleLLM:
    name = 'openai_compatible'
    default_base_url = ''
    base_url_setting = 'ASSISTANT_BASE_URL'      # the Django setting that overrides the endpoint
    key_settings: tuple[str, ...] = ('ASSISTANT_API_KEY',)   # tried in order; the first that is set is used
    needs_key = False
    extra_headers: dict[str, str] = {}
    max_tokens_field = 'max_tokens'              # what this service calls the answer-length limit

    def __init__(self, base_url: str, api_key: str, model: str, max_tokens: int, timeout: float):
        self.base_url, self._api_key, self.model = base_url.rstrip('/'), api_key, model
        self._max_tokens, self._timeout = max_tokens, timeout

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        if 'name' in cls.__dict__:
            REGISTRY[cls.name] = cls

    # ── what the registry asks ──

    @classmethod
    def _key(cls) -> str:
        return next((v for v in (_setting(s) for s in cls.key_settings) if v), '')

    @classmethod
    def _base_url(cls) -> str:
        return _setting(cls.base_url_setting) or cls.default_base_url

    @classmethod
    def model_name(cls) -> str:
        return settings.ASSISTANT_MODEL

    @classmethod
    def configured(cls) -> bool:
        return bool(settings.ASSISTANT_MODEL and cls._base_url() and (cls._key() or not cls.needs_key))

    @classmethod
    def from_settings(cls) -> LLM:
        if not settings.ASSISTANT_MODEL:
            raise LLMNotConfigured(f"The assistant is not set up: ASSISTANT_MODEL is empty (the {cls.name} model to use).")
        if not cls._base_url():
            raise LLMNotConfigured(f"The assistant is not set up: {cls.base_url_setting} is empty.")
        if cls.needs_key and not cls._key():
            raise LLMNotConfigured(f"The assistant is not set up: {' or '.join(cls.key_settings)} is missing on the server.")
        return cls(cls._base_url(), cls._key(), settings.ASSISTANT_MODEL, settings.ASSISTANT_MAX_TOKENS,
                   settings.ASSISTANT_TIMEOUT_SECONDS)

    # ── one model answer, streamed ──

    def _request(self, system: str, tools: list[dict], messages: list[dict]) -> urllib.request.Request:
        body: dict = {'model': self.model, 'messages': to_openai(system, messages), 'stream': True,
                      self.max_tokens_field: self._max_tokens}
        if getattr(settings, 'ASSISTANT_STREAM_USAGE', True):
            body['stream_options'] = {'include_usage': True}      # so the usage report has token counts
        if tools:
            body['tools'] = tools_for(tools)
        headers = {'Content-Type': 'application/json', 'Accept': 'text/event-stream', **self.extra_headers}
        if self._api_key:
            headers['Authorization'] = f'Bearer {self._api_key}'
        return urllib.request.Request(f'{self.base_url}/chat/completions', json.dumps(body).encode(), headers, method='POST')

    def stream(self, *, system: str, tools: list[dict], messages: list[dict]) -> Iterator[tuple[str, Any]]:
        text_parts: list[str] = []
        calls: dict[int, dict] = {}
        usage: dict = {}
        try:
            with urllib.request.urlopen(self._request(system, tools, messages), timeout=self._timeout) as response:
                for raw in response:
                    line = raw.decode('utf-8', errors='replace').strip()
                    if not line.startswith('data:'):
                        continue                                   # blank lines, ": keep-alive" comments
                    data = line[5:].strip()
                    if data == '[DONE]':
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if chunk.get('error'):
                        raise LLMError(self._friendly(None, chunk['error']))
                    if chunk.get('usage'):
                        usage = chunk['usage']
                    for choice in chunk.get('choices') or []:
                        delta = choice.get('delta') or {}
                        if delta.get('content'):
                            text_parts.append(delta['content'])
                            yield 'text', delta['content']
                        for call in delta.get('tool_calls') or []:
                            self._add_call(calls, call)
        except urllib.error.HTTPError as exc:
            raise LLMError(self._friendly(exc.code, self._body(exc))) from exc
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
            raise LLMError(f'The assistant could not reach the AI service ({self.name}). Please try again.') from exc

        blocks = ([{'type': 'text', 'text': ''.join(text_parts)}] if text_parts else [])
        for n, slot in sorted(calls.items()):
            args = slot['arguments']
            try:
                parsed = json.loads(args) if args else {}
            except ValueError:
                parsed = {}                                         # the tool will say what is missing; the model retries
            blocks.append({'type': 'tool_use', 'id': slot['id'] or f'call_{n}', 'name': slot['name'],
                           'input': parsed if isinstance(parsed, dict) else {}})
        details = usage.get('prompt_tokens_details') or {}
        yield 'final', {'content': blocks, 'stop_reason': 'tool_use' if calls else 'end_turn', 'usage': {
            'input_tokens': usage.get('prompt_tokens', 0) or 0, 'output_tokens': usage.get('completion_tokens', 0) or 0,
            'cached_tokens': details.get('cached_tokens', 0) or 0}}

    @staticmethod
    def _add_call(calls: dict[int, dict], call: dict) -> None:
        """Tool calls arrive in pieces (the name once, the JSON arguments in fragments), told apart by `index`.
        A few servers send no index: a piece with an id then starts a new call, one without continues the last."""
        index = call.get('index')
        if index is None:
            index = len(calls) - 1 if (calls and not call.get('id')) else len(calls)
        slot = calls.setdefault(index, {'id': '', 'name': '', 'arguments': ''})
        if call.get('id'):
            slot['id'] = call['id']
        function = call.get('function') or {}
        if function.get('name') and not slot['name']:
            slot['name'] = function['name']
        arguments = function.get('arguments')
        if isinstance(arguments, dict):                              # some local servers send the object, not a string
            slot['arguments'] = json.dumps(arguments)
        elif arguments:
            slot['arguments'] += arguments

    @staticmethod
    def _body(exc: urllib.error.HTTPError) -> Any:
        try:
            return json.loads(exc.read().decode('utf-8', errors='replace'))
        except Exception:  # noqa: BLE001
            return None

    def _friendly(self, status: int | None, body: Any) -> str:
        """A message safe for the user's screen (the provider's own text is not shown: it can be long or technical)."""
        if status in (401, 403):
            return f"The assistant's API key was refused by {self.name}. Ask your administrator to check it."
        if status == 404:
            return f"{self.name} does not know the model '{self.model}'. Ask your administrator to check ASSISTANT_MODEL."
        if status == 429:
            return 'The assistant is busy right now. Please try again in a moment.'
        return f"The AI service ({self.name}) returned an error{f' ({status})' if status else ''}. Please try again."


class OpenAI(OpenAICompatibleLLM):
    name = 'openai'
    default_base_url = 'https://api.openai.com/v1'
    base_url_setting, key_settings, needs_key = 'OPENAI_BASE_URL', ('OPENAI_API_KEY',), True
    max_tokens_field = 'max_completion_tokens'   # newer OpenAI models refuse the older `max_tokens`


class OpenRouter(OpenAICompatibleLLM):
    name = 'openrouter'
    default_base_url = 'https://openrouter.ai/api/v1'
    base_url_setting, key_settings, needs_key = 'OPENROUTER_BASE_URL', ('OPENROUTER_API_KEY',), True
    extra_headers = {'X-Title': 'ERP Unified'}                       # how OpenRouter names the app in its dashboard


class Google(OpenAICompatibleLLM):
    name = 'google'
    default_base_url = 'https://generativelanguage.googleapis.com/v1beta/openai'
    base_url_setting, key_settings, needs_key = 'GOOGLE_BASE_URL', ('GOOGLE_API_KEY', 'GEMINI_API_KEY'), True


class Groq(OpenAICompatibleLLM):
    name = 'groq'
    default_base_url = 'https://api.groq.com/openai/v1'
    base_url_setting, key_settings, needs_key = 'GROQ_BASE_URL', ('GROQ_API_KEY',), True


class Ollama(OpenAICompatibleLLM):
    name = 'ollama'
    default_base_url = 'http://127.0.0.1:11434/v1'
    base_url_setting, key_settings, needs_key = 'OLLAMA_BASE_URL', ('OLLAMA_API_KEY',), False


class OpenAICompatible(OpenAICompatibleLLM):
    """Any other server with the same API: vLLM, LM Studio, llama.cpp, Together, DeepSeek, Mistral, a company gateway …"""
    name = 'openai_compatible'


# the built-in presets, in the order above (REGISTRY also holds any subclass added later)
PRESETS = (OpenAI, OpenRouter, Google, Groq, Ollama, OpenAICompatible)
