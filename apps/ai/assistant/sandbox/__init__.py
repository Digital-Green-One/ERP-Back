"""
Where model-written code (SQL or Python over data the user may see) is run: only in a sandbox, never in the server.

    ASSISTANT_SANDBOX = auto | bwrap | off       (default auto: bubblewrap when it works here, else nothing)

The sandbox is probed once. When none works, `available()` is False, the analysis tool is not offered and
`/assistant/status/` says so; there is deliberately no fallback to an unprotected subprocess.
"""
from django.conf import settings

from . import bwrap
from .base import MAX_OUTPUT, Sandbox, SandboxResult, SandboxUnavailable

__all__ = ['MAX_OUTPUT', 'Sandbox', 'SandboxResult', 'SandboxUnavailable', 'available', 'get_sandbox', 'name', 'reset']


def get_sandbox() -> Sandbox:
    """The sandbox to use, or raises SandboxUnavailable."""
    if settings.ASSISTANT_SANDBOX == 'off':
        raise SandboxUnavailable('The sandbox is switched off on this server.')
    return bwrap.require()


def available() -> bool:
    try:
        get_sandbox()
        return True
    except SandboxUnavailable:
        return False


def name() -> str | None:
    try:
        return get_sandbox().name
    except SandboxUnavailable:
        return None


def reset() -> None:
    """Forget the probe (tests)."""
    bwrap.probe.cache_clear()
