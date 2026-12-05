"""
The assistant as an MCP CLIENT: the protocol, on top of any `Transport` (transport.py). It can use the tools of other MCP
servers (a documents server, a ticket system …) that an administrator connected. mcp/server.py is the opposite direction.

What it speaks: tools only (no resources, no prompts), bearer-token or no auth (no OAuth), remote servers (no stdio: that
would mean starting programs on this server).

    handshake:  initialize  →  (the server answers, may give an Mcp-Session-Id)  →  notifications/initialized
    then:       tools/list   or   tools/call

This file is the protocol and the cleaning of what a server sends (names, schemas, descriptions, results are untrusted and
bounded). Where it may connect is safety.py; how bytes move is transport.py.
"""
import json
import re

from ..protocol import PROTOCOL_VERSION
from .errors import McpError
from .transport import HttpTransport, Transport

CLIENT_INFO = {'name': 'erp-unified', 'version': '1.0'}

MAX_TOOLS = 100                     # tools read from one server
MAX_DESCRIPTION = 1000
MAX_SCHEMA_CHARS = 20_000
MAX_RESULT_CHARS = 20_000           # what one call may hand to the model
REMOTE_TOOL_NAME = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')


class McpClient:
    """One short conversation with one MCP server: connect, ask, done. Use it for a single operation."""

    def __init__(self, url: str, token: str = '', *, transport: Transport | None = None):
        self._transport = transport or HttpTransport(url, token)
        self._session_id: str | None = None
        self._version = PROTOCOL_VERSION
        self._next_id = 0
        self._started = False

    # ── protocol ──

    def _headers(self) -> dict[str, str]:
        headers = {'MCP-Protocol-Version': self._version}
        if self._session_id:
            headers['Mcp-Session-Id'] = self._session_id
        return headers

    def _send(self, payload: dict, expect_id: int | None) -> dict | None:
        message, received = self._transport.send(payload, expect_id=expect_id, headers=self._headers())
        self._session_id = received.get('mcp-session-id') or self._session_id
        return message

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        self._next_id += 1
        payload = {'jsonrpc': '2.0', 'id': self._next_id, 'method': method, **({'params': params} if params is not None else {})}
        message = self._send(payload, self._next_id) or {}
        if 'error' in message:
            error = message['error']
            raise McpError(f"The server returned an error (code {error.get('code', '?') if isinstance(error, dict) else '?'}).")
        result = message.get('result')
        return result if isinstance(result, dict) else {}

    def _start(self) -> None:
        if self._started:
            return
        info = self._rpc('initialize', {'protocolVersion': PROTOCOL_VERSION, 'capabilities': {}, 'clientInfo': CLIENT_INFO})
        version = info.get('protocolVersion')
        if isinstance(version, str) and re.fullmatch(r'[0-9-]{10}', version):
            self._version = version                           # the version the server chose
        self._send({'jsonrpc': '2.0', 'method': 'notifications/initialized'}, None)
        self._started = True

    # ── what it can do ──

    def list_tools(self) -> list[dict]:
        """The server's tools as {'name', 'description', 'input_schema', 'read_only_hint'} (cleaned, at most MAX_TOOLS)."""
        self._start()
        found, cursor = [], None
        for _ in range(10):                                   # pages
            result = self._rpc('tools/list', {'cursor': cursor} if cursor else {})
            for raw in result.get('tools') or []:
                tool = self._clean_tool(raw)
                if tool:
                    found.append(tool)
            cursor = result.get('nextCursor')
            if not cursor or len(found) >= MAX_TOOLS:
                break
        return found[:MAX_TOOLS]

    @staticmethod
    def _clean_tool(raw) -> dict | None:
        if not isinstance(raw, dict) or not isinstance(raw.get('name'), str) or not REMOTE_TOOL_NAME.match(raw['name']):
            return None
        schema = raw.get('inputSchema')
        if not isinstance(schema, dict) or schema.get('type') != 'object' or len(json.dumps(schema)) > MAX_SCHEMA_CHARS:
            schema = {'type': 'object', 'properties': {}}
        annotations = raw.get('annotations') if isinstance(raw.get('annotations'), dict) else {}
        return {'name': raw['name'], 'description': str(raw.get('description') or raw.get('title') or '')[:MAX_DESCRIPTION],
                'input_schema': schema, 'read_only_hint': annotations.get('readOnlyHint') is True}

    def call_tool(self, name: str, arguments: dict) -> tuple[str, bool]:
        """Runs one tool. Returns (text, is_error). The text is the server's: untrusted, cut to MAX_RESULT_CHARS."""
        self._start()
        result = self._rpc('tools/call', {'name': name, 'arguments': arguments})
        parts = result.get('content') if isinstance(result.get('content'), list) else []
        texts = [p.get('text', '') for p in parts if isinstance(p, dict) and p.get('type') == 'text' and isinstance(p.get('text'), str)]
        skipped = len(parts) - len(texts)
        text = '\n'.join(texts)
        if not text and isinstance(result.get('structuredContent'), (dict, list)):
            text = json.dumps(result['structuredContent'], ensure_ascii=False)
        if skipped:
            text += f"\n[{skipped} item(s) that are not text (images, files) are not shown]"
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + ' …[cut: the result was longer than the assistant accepts]'
        return text, result.get('isError') is True
