"""
The language model behind one small interface, so the vendor is a setting and not a rewrite.

    ASSISTANT_PROVIDER=anthropic          (the default; each provider reads its own key from the settings)
    ASSISTANT_PROVIDER=langchain          (optional: any LangChain chat model, ASSISTANT_LANGCHAIN_MODEL=openai:gpt-4o-mini)

To add a provider: write a class with `configured()`, `from_settings()` and `stream()` (see base.py; the content-block
format is the contract, a provider for another API converts at its edge), put it in PROVIDERS (or call
`register_provider`), and set ASSISTANT_PROVIDER. Nothing else in the assistant knows which one is used.

Callers use this package as a module (`from . import llm as llm_module`; `llm_module.get_llm()`), never
`from .llm import get_llm`: the tests replace `get_llm` on the module, and a copied name would miss the replacement.
"""
from django.conf import settings

from .anthropic_provider import AnthropicLLM
from .base import LLM, LLMError, LLMNotConfigured, LLMProvider
from .langchain_provider import LangChainLLM

__all__ = ['LLM', 'LLMError', 'LLMNotConfigured', 'LLMProvider', 'PROVIDERS', 'register_provider', 'configured', 'get_llm']

# `langchain` is optional: it is only used (and its packages only imported) when it is chosen
PROVIDERS: dict[str, type[LLMProvider]] = {AnthropicLLM.name: AnthropicLLM, LangChainLLM.name: LangChainLLM}


def register_provider(name: str, provider: type[LLMProvider]) -> None:
    PROVIDERS[name] = provider


def _provider() -> type[LLMProvider]:
    name = settings.ASSISTANT_PROVIDER
    try:
        return PROVIDERS[name]
    except KeyError:
        raise LLMNotConfigured(f"Unknown assistant provider '{name}'. Available: {', '.join(sorted(PROVIDERS))}.") from None


def configured() -> bool:
    """Can the assistant answer: is the chosen provider set up on this server."""
    try:
        return _provider().configured()
    except LLMNotConfigured:
        return False


def get_llm() -> LLM:
    return _provider().from_settings()
