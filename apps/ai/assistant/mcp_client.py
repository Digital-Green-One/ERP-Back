"""
The assistant as an MCP CLIENT: it can use the tools of other MCP servers (a documents server, a ticket system …) that an
administrator connected. mcp.py is the opposite direction (our tools offered to Claude Desktop and friends).

What it speaks: MCP "Streamable HTTP", protocol 2025-03-26, tools only (no resources, no prompts), bearer-token or no auth
(no OAuth), remote servers only (no stdio: that would mean starting programs on this server). It is the standard library
and ~200 lines on purpose, like the OpenAI provider: the official SDK is async, this loop is synchronous.

    handshake:  initialize  →  (server answers, may give an Mcp-Session-Id)  →  notifications/initialized
    then:       tools/list   or   tools/call

The server is somebody else's computer, and an administrator typed its address, so the transport is strict:

- **no private network.** The host is resolved and every address must be a public one (not loopback, private, link-local
  such as the cloud metadata address, or reserved) unless ASSISTANT_MCP_ALLOW_PRIVATE is on. The connection then goes to
  the address that was checked, so a name that changes its answer between the check and the call gets nothing.
- **https only**, unless that same setting is on. **No redirects** are followed. No credentials in the URL.
- **a deadline** for the whole operation and a **size limit** on every answer, so a slow or endless server cannot hold a
  worker thread or fill memory.
- **errors are our own words.** What the server says in an error is never passed on (it is untrusted text); the status
  and what it means for the administrator are.
"""
import http.client
import ipaddress
import json
import re
import socket
import ssl
import time
from urllib.parse import urlsplit

from django.conf import settings

PROTOCOL_VERSION = '2025-03-26'
CLIENT_INFO = {'name': 'erp-unified', 'version': '1.0'}

MAX_TOOLS = 100                     # tools read from one server
MAX_DESCRIPTION = 1000
MAX_SCHEMA_CHARS = 20_000
MAX_RESULT_CHARS = 20_000           # what one call may hand to the model
REMOTE_TOOL_NAME = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')


class McpError(ValueError):
    """The connector could not do what was asked. The message is ours and safe to show (to the administrator or the model)."""


# ───────────────────────────────────────────── where we may connect ─────────────────────────────────────────────

def _allow_private() -> bool:
    return bool(getattr(settings, 'ASSISTANT_MCP_ALLOW_PRIVATE', False))


def check_url_shape(url: str) -> None:
    """What can be said about an address without the network: used when it is saved."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ('https', 'http') or not parts.hostname:
        raise McpError('The address must start with https:// and name a server.')
    if parts.scheme == 'http' and not _allow_private():
        raise McpError('The address must use https:// (plain http is only allowed on a private network setup).')
    if parts.username or parts.password:
        raise McpError('Do not put a user name or password in the address: use the token setting.')
    if parts.fragment:
        raise McpError('The address must not contain #.')


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split('%')[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def resolve(url: str) -> tuple[str, str, int, str, str]:
    """(scheme, host, port, ip to connect to, path) for `url`, after the checks above. Raises McpError."""
    check_url_shape(url)
    parts = urlsplit(url.strip())
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    try:
        found = {info[4][0] for info in socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)}
    except (socket.gaierror, UnicodeError):
        raise McpError(f"Cannot find the server '{parts.hostname}'.") from None
    if not found:
        raise McpError(f"Cannot find the server '{parts.hostname}'.")
    if not _allow_private() and not all(_is_public(a) for a in found):
        raise McpError('That address is on a private network, which connectors may not use.')
    ip = sorted(found, key=lambda a: ':' in a)[0]          # prefer IPv4 when both exist
    path = (parts.path or '/') + (f"?{parts.query}" if parts.query else '')
    return parts.scheme, parts.hostname, port, ip, path


class _Plain(http.client.HTTPConnection):
    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout)
        self._ip = ip

    def connect(self):
        self.sock = socket.create_connection((self._ip, self.port), self.timeout)


class _Secure(http.client.HTTPSConnection):
    def __init__(self, host, port, ip, timeout):
        super().__init__(host, port, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


# ───────────────────────────────────────────────── the client ─────────────────────────────────────────────────

def _limits() -> tuple[float, int]:
    return (float(getattr(settings, 'ASSISTANT_MCP_TIMEOUT_SECONDS', 15)),
            int(getattr(settings, 'ASSISTANT_MCP_MAX_BYTES', 1_000_000)))


class McpClient:
    """One short conversation with one MCP server: connect, ask, done. Use it for a single operation."""

    def __init__(self, url: str, token: str = ''):
        self.url, self._token = url, token
        self._timeout, self._max_bytes = _limits()
        self._deadline = time.monotonic() + self._timeout
        self._session_id: str | None = None
        self._version = PROTOCOL_VERSION
        self._target = None
        self._next_id = 0
        self._started = False

    # ── transport ──

    def _post(self, payload: dict, expect_id: int | None) -> dict | None:
        if self._target is None:
            self._target = resolve(self.url)
        scheme, host, port, ip, path = self._target
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise McpError('The server took too long to answer.')
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
                   'User-Agent': 'erp-unified-assistant', 'MCP-Protocol-Version': self._version}
        if self._token:
            headers['Authorization'] = f"Bearer {self._token}"
        if self._session_id:
            headers['Mcp-Session-Id'] = self._session_id
        conn = (_Secure if scheme == 'https' else _Plain)(host, port, ip, remaining)
        try:
            try:
                conn.request('POST', path, body=json.dumps(payload).encode(), headers=headers)
                response = conn.getresponse()
            except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
                if isinstance(exc, (socket.timeout, TimeoutError)):
                    raise McpError('The server took too long to answer.') from None
                raise McpError('Could not connect to the server.') from None
            self._session_id = response.getheader('Mcp-Session-Id') or self._session_id
            self._check_status(response.status)
            if expect_id is None:
                response.read(self._max_bytes + 1)
                return None
            return self._read_reply(response, expect_id)
        finally:
            conn.close()

    @staticmethod
    def _check_status(code: int) -> None:
        if 300 <= code < 400:
            raise McpError('The server redirected the request, which is not followed. Use its final address.')
        if code in (401, 403):
            raise McpError('The server refused the token. Check the token variable and its value.')
        if code == 404:
            raise McpError('The server has nothing at that address. Check the address.')
        if code >= 400:
            raise McpError(f"The server answered with an error ({code}).")

    def _read_reply(self, response, expect_id: int) -> dict:
        ctype = (response.getheader('Content-Type') or '').split(';')[0].strip().lower()
        try:
            if ctype == 'text/event-stream':
                message = self._read_stream(response, expect_id)
            else:
                raw = response.read(self._max_bytes + 1)
                if len(raw) > self._max_bytes:
                    raise McpError('The server answer is too large.')
                message = self._match(json.loads(raw or b'null'), expect_id)
        except (ValueError, OSError, http.client.HTTPException) as exc:
            if isinstance(exc, McpError):
                raise
            if isinstance(exc, (socket.timeout, TimeoutError)):
                raise McpError('The server took too long to answer.') from None
            raise McpError('The server answer is not valid MCP.') from None
        if message is None:
            raise McpError('The server did not answer the request.')
        if 'error' in message:
            raise McpError(f"The server returned an error (code {message['error'].get('code', '?') if isinstance(message['error'], dict) else '?'}).")
        result = message.get('result')
        return result if isinstance(result, dict) else {}

    def _read_stream(self, response, expect_id: int) -> dict | None:
        """Server-sent events: the reply is the `data:` message whose id is ours; progress messages are skipped."""
        seen, data = 0, []
        while time.monotonic() < self._deadline:
            line = response.readline(65_536)
            seen += len(line)
            if seen > self._max_bytes:
                raise McpError('The server answer is too large.')
            if not line:
                break
            text = line.decode('utf-8', 'replace').rstrip('\r\n')
            if text.startswith('data:'):
                data.append(text[5:].lstrip())
            elif text == '' and data:
                message = self._match(json.loads('\n'.join(data)), expect_id)
                data = []
                if message is not None:
                    return message
        else:
            raise McpError('The server took too long to answer.')
        return self._match(json.loads('\n'.join(data)), expect_id) if data else None

    @staticmethod
    def _match(body, expect_id: int) -> dict | None:
        for message in body if isinstance(body, list) else [body]:
            if isinstance(message, dict) and message.get('id') == expect_id and ('result' in message or 'error' in message):
                return message
        return None

    # ── protocol ──

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        self._next_id += 1
        payload = {'jsonrpc': '2.0', 'id': self._next_id, 'method': method}
        if params is not None:
            payload['params'] = params
        return self._post(payload, self._next_id) or {}

    def _start(self) -> None:
        if self._started:
            return
        info = self._rpc('initialize', {'protocolVersion': PROTOCOL_VERSION, 'capabilities': {}, 'clientInfo': CLIENT_INFO})
        version = info.get('protocolVersion')
        if isinstance(version, str) and re.fullmatch(r'[0-9-]{10}', version):
            self._version = version                           # the version the server chose
        self._post({'jsonrpc': '2.0', 'method': 'notifications/initialized'}, None)
        self._started = True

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
