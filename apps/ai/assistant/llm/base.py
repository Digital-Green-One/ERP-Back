"""What every model provider looks like to the rest of the assistant (and the errors it may raise)."""
from typing import Any, Iterator, Protocol


class LLMError(Exception):
    """The model could not answer (network, rate limit, bad key). The message is safe to show the user."""


class LLMNotConfigured(LLMError):
    """The chosen provider has no key / setting on this server."""


class LLM(Protocol):
    """One conversation with a model.

    `stream` yields ('text', piece) while the model writes, then exactly one ('final', {...}): the finished assistant turn
    as plain content blocks, `[{'type': 'text', 'text': ...}, {'type': 'tool_use', 'id', 'name', 'input'}]`, the
    `stop_reason`, and optionally `usage` = {'input_tokens', 'output_tokens', 'cached_tokens'} for the usage report. Tools are given as `{'name', 'description', 'input_schema'}` and `messages` use the same block format
    (a `tool_result` block answers a `tool_use`), so a provider that speaks another format converts at its edge.
    """

    def stream(self, *, system: str, tools: list[dict], messages: list[dict]) -> Iterator[tuple[str, Any]]: ...


class LLMProvider(Protocol):
    """A provider is a class the registry can ask two things, from the server's settings."""

    @classmethod
    def configured(cls) -> bool: ...

    @classmethod
    def from_settings(cls) -> LLM: ...
