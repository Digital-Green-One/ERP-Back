"""Where a connector may connect. An administrator typed the address, and the server is somebody else's computer, so:

- **https only**, no credentials in the address, no `#`;
- **no private network.** The host is resolved and every address must be a public one (not loopback, private, link-local
  such as the cloud metadata address, or reserved), and the caller then connects to the address that was checked, so a
  name that changes its answer between the check and the call gets nothing.

ASSISTANT_MCP_ALLOW_PRIVATE=1 lifts both rules: for a server on your own network, or plain http while developing.
"""
import ipaddress
import socket
from urllib.parse import urlsplit

from django.conf import settings

from .errors import McpError


def allow_private() -> bool:
    return bool(getattr(settings, 'ASSISTANT_MCP_ALLOW_PRIVATE', False))


def check_url_shape(url: str) -> None:
    """What can be said about an address without the network: used when it is saved."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ('https', 'http') or not parts.hostname:
        raise McpError('The address must start with https:// and name a server.')
    if parts.scheme == 'http' and not allow_private():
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
    if not allow_private() and not all(_is_public(a) for a in found):
        raise McpError('That address is on a private network, which connectors may not use.')
    ip = sorted(found, key=lambda a: ':' in a)[0]          # prefer IPv4 when both exist
    path = (parts.path or '/') + (f"?{parts.query}" if parts.query else '')
    return parts.scheme, parts.hostname, port, ip, path
