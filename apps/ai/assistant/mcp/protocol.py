"""What both directions of MCP share: the protocol version this app speaks, and JSON-RPC's error codes."""

PROTOCOL_VERSION = '2025-03-26'          # MCP "Streamable HTTP"

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602
