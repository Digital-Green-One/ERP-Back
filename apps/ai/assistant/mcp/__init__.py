"""
MCP (Model Context Protocol), both ways, as one package so each direction can grow or be split out on its own:

    mcp/server.py     OUR tools offered to other apps (Claude Desktop, Claude Code …): read-only, the user's own token.
    mcp/client/       the tools of OTHER servers used by the assistant, switched on tool by tool by an administrator:
        safety.py       where we may connect (public https only; the checked address is the one used)
        transport.py    how bytes move: `Transport` is the small interface, `HttpTransport` the one that exists
        client.py       the protocol on top of any transport: handshake, tools/list, tools/call
        errors.py       McpError
    mcp/protocol.py   the protocol version and JSON-RPC error codes both sides share

The server is exposed here (`mcp.handle`, `mcp.exposed`, used by the endpoint); the client is imported from `mcp.client`.
Nothing here knows the ERP's apps: the server gets its tools from the session, the client is told a URL and a token.
"""
from .server import exposed, handle

__all__ = ['exposed', 'handle']
