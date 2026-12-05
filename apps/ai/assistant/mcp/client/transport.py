"""How a message reaches an MCP server and its answer comes back.

`Transport` is the whole interface: send one JSON-RPC message, get the server's matching reply (or None for a
notification) and the response headers. `HttpTransport` is the one that exists (MCP "Streamable HTTP"); a second way to
reach a server (a local process, a queue, an in-memory stand-in for tests) is another class with the same `send`, handed
to `McpClient(transport=...)`, and the protocol code does not change.

HttpTransport is strict, because the server is somebody else's computer: the address is checked by safety.py and the
connection goes to the address that was checked; no redirects; one deadline for the whole operation; a size limit on every
answer; and the server's error text is never passed on (the status and what it means for the administrator are).
"""
import http.client
import json
import socket
import ssl
import time
from typing import Protocol

from django.conf import settings

from .errors import McpError
from .safety import resolve

JSON_AND_STREAM = 'application/json, text/event-stream'


class Transport(Protocol):
    def send(self, payload: dict, *, expect_id: int | None, headers: dict[str, str]) -> tuple[dict | None, dict[str, str]]:
        """Sends `payload`. Returns (the reply message with this id, or None when nothing is expected, response headers in
        lower case). Raises McpError, never anything else."""


def limits() -> tuple[float, int]:
    """(seconds one whole operation may take, bytes one answer may have)."""
    return (float(getattr(settings, 'ASSISTANT_MCP_TIMEOUT_SECONDS', 15)),
            int(getattr(settings, 'ASSISTANT_MCP_MAX_BYTES', 1_000_000)))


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


class HttpTransport:
    """One operation's worth of talking to one server over HTTP(S): its deadline starts when it is created."""

    def __init__(self, url: str, token: str = ''):
        self.url, self._token = url, token
        self._timeout, self._max_bytes = limits()
        self._deadline = time.monotonic() + self._timeout
        self._target = None

    def send(self, payload: dict, *, expect_id: int | None, headers: dict[str, str]) -> tuple[dict | None, dict[str, str]]:
        if self._target is None:
            self._target = resolve(self.url)
        scheme, host, port, ip, path = self._target
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise McpError('The server took too long to answer.')
        all_headers = {'Content-Type': 'application/json', 'Accept': JSON_AND_STREAM, 'User-Agent': 'erp-unified-assistant',
                       **headers}
        if self._token:
            all_headers['Authorization'] = f"Bearer {self._token}"
        conn = (_Secure if scheme == 'https' else _Plain)(host, port, ip, remaining)
        try:
            try:
                conn.request('POST', path, body=json.dumps(payload).encode(), headers=all_headers)
                response = conn.getresponse()
            except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
                if isinstance(exc, (socket.timeout, TimeoutError)):
                    raise McpError('The server took too long to answer.') from None
                raise McpError('Could not connect to the server.') from None
            self._check_status(response.status)
            received = {k.lower(): v for k, v in response.getheaders()}
            if expect_id is None:
                response.read(self._max_bytes + 1)
                return None, received
            return self._read_reply(response, expect_id), received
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
        return message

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
