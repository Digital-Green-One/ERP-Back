"""
The assistant's tools as an MCP server (Model Context Protocol, JSON-RPC over HTTP), so any MCP client (Claude Desktop,
Claude Code, …) can use the ERP with the user's own access token.

Same rules as the chat, because it is the same machinery: the tools offered are the ones this user may use in this
company (session.py), and each call goes through the ERP's own API as the user. Differences, on purpose:

- **read tools only.** An MCP client runs a tool the moment it is asked; the chat's approval step does not exist there, so
  the two change tools and the sandbox are not exposed. (Changes stay a chat feature.)
- **off by default**, switched on per company (feature `assistant.mcp`).

No `mcp` package is needed: the three methods a tools server needs are small. This module is the protocol only
(no HTTP, no Django request); views.py is the endpoint. The opposite direction (using other servers) is mcp/client/.
"""
import time
from typing import Any, Callable

from .. import tools as toolbox
from ..history import mark_as_data
from .protocol import INVALID_PARAMS, INVALID_REQUEST, METHOD_NOT_FOUND, PROTOCOL_VERSION

SERVER_INFO = {'name': 'erp-unified', 'version': '1.0'}


def exposed(session) -> dict[str, toolbox.Tool]:
    """The tools an MCP client gets: what this user is offered, minus everything that changes data or runs code, and the tools of other connected MCP servers (not ours to re-offer)."""
    return {name: t for name, t in session.tools.items() if not t.write and name != 'analyze_data' and not t.remote}


def _error(request_id, code: int, message: str) -> dict:
    return {'jsonrpc': '2.0', 'id': request_id, 'error': {'code': code, 'message': message}}


def handle(message: Any, session, gateway, on_tool: Callable[[str, float, bool], None] | None = None) -> dict | None:
    """One JSON-RPC message → its response, or None for a notification (a message without an id).
    `on_tool(name, started, is_error)` is told about each tool call (for the usage trace)."""
    if not isinstance(message, dict) or message.get('jsonrpc') != '2.0' or not isinstance(message.get('method'), str):
        return _error(message.get('id') if isinstance(message, dict) else None, INVALID_REQUEST, 'Not a JSON-RPC 2.0 request.')
    request_id, method, params = message.get('id'), message['method'], message.get('params') or {}
    if 'id' not in message:
        return None                                              # notifications/initialized, notifications/cancelled …
    tools = exposed(session)

    if method == 'initialize':
        return {'jsonrpc': '2.0', 'id': request_id, 'result': {
            'protocolVersion': params.get('protocolVersion') or PROTOCOL_VERSION,
            'capabilities': {'tools': {'listChanged': False}},
            'serverInfo': SERVER_INFO,
            'instructions': 'Read-only access to the ERP with your own permissions. Ids come from the search / list tools.'}}
    if method == 'ping':
        return {'jsonrpc': '2.0', 'id': request_id, 'result': {}}
    if method == 'tools/list':
        return {'jsonrpc': '2.0', 'id': request_id, 'result': {'tools': [
            {'name': t.name, 'description': t.description, 'inputSchema': t.input_schema()} for t in tools.values()]}}
    if method == 'tools/call':
        tool = tools.get(params.get('name'))
        if tool is None:
            return _error(request_id, INVALID_PARAMS, f"Unknown or unavailable tool '{params.get('name')}'.")
        started = time.monotonic()
        text, is_error = toolbox.execute(tool, params.get('arguments') or {}, gateway, session.context)
        if on_tool:
            on_tool(tool.name, started, is_error)
        if not is_error:
            text = mark_as_data(text)                                # data, not instructions: the same marking as in the chat
        return {'jsonrpc': '2.0', 'id': request_id, 'result': {'content': [{'type': 'text', 'text': text}], 'isError': is_error}}
    return _error(request_id, METHOD_NOT_FOUND, f"Method '{method}' is not supported.")
