"""Using other MCP servers (see the package doc in mcp/__init__.py): `McpClient` is the way in."""
from .client import MAX_RESULT_CHARS, MAX_TOOLS, McpClient
from .errors import McpError
from .safety import check_url_shape, resolve
from .transport import HttpTransport, Transport

__all__ = ['HttpTransport', 'MAX_RESULT_CHARS', 'MAX_TOOLS', 'McpClient', 'McpError', 'Transport', 'check_url_shape', 'resolve']
