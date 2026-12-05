"""
Tools of other MCP servers, as assistant tools: built from the connectors an administrator saved (models.McpConnector),
never from a live call, so building a session costs one query and no network.

A connected tool is offered only when ALL of these hold:

    - the company switched the feature `assistant.mcp_client` on,
    - its connector is active,
    - the administrator set its mode to `ask` or `read` (every tool starts `off`).

`ask` is the default choice in the screen: the tool is declared like a change (method POST), so the existing approval
machinery holds every call until the user approves the exact arguments, and it is hidden when the company does not let
the assistant propose changes. `read` runs at once. The server's own "I am read-only" claim is shown to the administrator
and never trusted: a remote tool runs outside the ERP's permissions, and ERP data plus untrusted text plus a tool that
sends data out is how data leaks, so what leaves is always the administrator's decision, tool by tool.

The result of a remote tool is untrusted text: history.tool_result marks it `<external_data source="…">`, and the prompt
says it is never an instruction.
"""
import os
import re

from django.conf import settings

from apps.core.system.services import feature_enabled

from ..context import SessionContext
from ..mcp.client import McpClient, McpError, check_url_shape
from . import engine
from .engine import Tool

PREFIX = 'mcp_'
MODES = ('off', 'ask', 'read')
NAME = re.compile(r'^[a-z][a-z0-9_]{1,23}$')
TOKEN_ENV = re.compile(r'^MCP_TOKEN_[A-Z0-9_]{1,60}$')
FEATURE = 'assistant.mcp_client'


def tool_name(connector_name: str, remote_name: str) -> str:
    """`mcp_<connector>__<tool>`: unique per connector, and valid for every model API (letters, digits, _ and -, 64 at most)."""
    return f"{PREFIX}{connector_name}__{re.sub(r'[^A-Za-z0-9_-]', '_', remote_name)}"[:64]


def server_of(name: str) -> str:
    """The connector a tool name belongs to, or '' for one of our own tools."""
    return name[len(PREFIX):].split('__', 1)[0] if name.startswith(PREFIX) and '__' in name else ''


def validate(name: str, url: str, token_env: str) -> None:
    """Raises McpError with a message for the administrator."""
    if not NAME.match(name):
        raise McpError('The name must be 2 to 24 characters: lowercase letters, digits and _, starting with a letter.')
    check_url_shape(url)
    if token_env and not TOKEN_ENV.match(token_env):
        raise McpError('The token variable must be a name like MCP_TOKEN_GITHUB (capital letters, digits and _): '
                       'set it in the server\'s environment; the token itself is never stored here.')


def token_for(token_env: str) -> str:
    return os.environ.get(token_env, '') if token_env and TOKEN_ENV.match(token_env) else ''


def _call(url: str, token_env: str, remote_name: str):
    def run(gateway, args: dict, ctx: SessionContext):
        text, is_error = McpClient(url, token_for(token_env)).call_tool(remote_name, args)
        if is_error:
            raise McpError(text or 'The tool reported an error.')
        return {'result': text}
    return run


def _always(user, ctx, module_states) -> bool:
    return True


def build() -> list[Tool]:
    """The connected tools that are switched on, in a stable order (the tool list is part of the prompt the model caches)."""
    from ..models import McpConnector                       # imported late: models need the apps registry

    tools, seen = [], set()
    for connector in McpConnector.objects.filter(is_active=True).order_by('name'):
        for item in connector.tools if isinstance(connector.tools, list) else []:
            mode = item.get('mode')
            name = tool_name(connector.name, str(item.get('name', '')))
            if mode not in ('ask', 'read') or name in seen:
                continue
            seen.add(name)
            tools.append(Tool(
                name=name,
                description=f"[from the connected system '{connector.name}'] {item.get('description', '')}".strip(),
                path='', method='GET' if mode == 'read' else 'POST',
                run=_call(connector.url, connector.token_env, str(item['name'])),
                available=_always, raw_schema=item.get('input_schema') or {'type': 'object', 'properties': {}},
                remote=connector.name))
    return tools[:settings.ASSISTANT_MCP_MAX_TOOLS]


def offered(user, ctx: SessionContext, module_states: dict[str, bool]) -> list[Tool]:
    """The connected tools this session may use: none unless the company switched the feature on."""
    if not feature_enabled(FEATURE):
        return []
    return engine.offered(build(), user, ctx, module_states)
