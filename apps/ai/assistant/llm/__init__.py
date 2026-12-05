"""
The language model behind one small interface, so the vendor is a setting and not a rewrite.

    ASSISTANT_PROVIDER=anthropic          (the default: Claude, ANTHROPIC_API_KEY)
    ASSISTANT_PROVIDER=openrouter | google | openai | groq | ollama | openai_compatible
                                          (any OpenAI-style API, nothing to install: openai_compat.py lists the keys)
    ASSISTANT_PROVIDER=langchain          (optional: any LangChain chat model, ASSISTANT_LANGCHAIN_MODEL=openai:gpt-4o-mini)

To add a provider, pick the smallest of these (nothing else in the assistant knows which one is used):

    1. Another OpenAI-style service: one small subclass of OpenAICompatibleLLM in openai_compat.py (it registers itself;
       its keys are read from settings or the environment, so settings.py needs no edit).
    2. Any other API, in this repo: a class with `configured()`, `from_settings()` and `stream()` (see base.py; the
       content-block format is the contract, a provider for another API converts at its edge), added to PROVIDERS or
       passed to `register_provider`.
    3. Outside this repo: put the class in your own package and set ASSISTANT_PROVIDER=mypackage.module:MyProvider.

Callers use this package as a module (`from . import llm as llm_module`; `llm_module.get_llm()`), never
`from .llm import get_llm`: the tests replace `get_llm` on the module, and a copied name would miss the replacement.
"""
from django.conf import settings
from django.utils.module_loading import import_string

from .anthropic_provider import AnthropicLLM
from .base import LLM, LLMError, LLMNotConfigured, LLMProvider
from .langchain_provider import LangChainLLM
from .openai_compat import REGISTRY as OPENAI_STYLE

__all__ = ['LLM', 'LLMError', 'LLMNotConfigured', 'LLMProvider', 'PROVIDERS', 'register_provider', 'configured', 'describe',
           'get_llm']

# `langchain` is optional: it is only used (and its packages only imported) when it is chosen
PROVIDERS: dict[str, type[LLMProvider]] = {AnthropicLLM.name: AnthropicLLM, LangChainLLM.name: LangChainLLM,
                                           **OPENAI_STYLE}


def register_provider(name: str, provider: type[LLMProvider]) -> None:
    PROVIDERS[name] = provider


def _provider() -> type[LLMProvider]:
    name = settings.ASSISTANT_PROVIDER
    if name in PROVIDERS:
        return PROVIDERS[name]
    if ':' in name or '.' in name:                         # a provider of your own: "mypackage.llm:MyProvider"
        try:
            provider = import_string(name.replace(':', '.'))
        except ImportError:
            raise LLMNotConfigured(f"Cannot load the assistant provider '{name}'.") from None
        if not all(callable(getattr(provider, hook, None)) for hook in ('configured', 'from_settings')):
            raise LLMNotConfigured(f"'{name}' is not an assistant provider: it needs configured() and from_settings().")
        PROVIDERS[name] = provider
        return provider
    raise LLMNotConfigured(f"Unknown assistant provider '{name}'. Available: {', '.join(sorted(PROVIDERS))}.")


def configured() -> bool:
    """Can the assistant answer: is the chosen provider set up on this server."""
    try:
        return _provider().configured()
    except LLMNotConfigured:
        return False


def get_llm() -> LLM:
    return _provider().from_settings()


def describe() -> dict:
    """Which provider and model the assistant uses (for the status screen). Never includes a key."""
    name = settings.ASSISTANT_PROVIDER
    provider = PROVIDERS.get(name)
    model = getattr(provider, 'model_name', lambda: settings.ASSISTANT_MODEL)() if provider else ''
    return {'provider': name, 'model': model}
