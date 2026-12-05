"""Tell whether a request to a TV route came straight from that TV.

The TV routes (`/api/samstream/tv/...` and the corner picture) carry no Home
Assistant login: the TV app has none. Besides the per-TV secret, each request
must come from the TV's own address, read from the TCP connection itself.
Forwarded headers (`X-Forwarded-For` and the like) are never read, and neither
is `request.remote`, which Home Assistant rewrites from them when it trusts a
proxy. A request that reached Home Assistant through a proxy, NAT or a remote
access tunnel therefore never passes, even with the right secret.
"""

from __future__ import annotations

import asyncio
import logging
import socket
from ipaddress import IPv4Address, IPv6Address, ip_address
from typing import TYPE_CHECKING

from aiohttp import web
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry

_LOGGER = logging.getLogger(__name__)

type Address = IPv4Address | IPv6Address

# A TV set up by name (not by IP address) is looked up again after this long.
_RESOLVED = f"{DOMAIN}_tv_addresses"
_RESOLVE_TTL = 300.0
_RESOLVE_RETRY = 30.0  # after a failed lookup
_RESOLVE_TIMEOUT = 5.0
# A refused request from the right TV secret is logged at most this often per TV.
_WARNED = f"{DOMAIN}_tv_peer_warned"
_WARN_EVERY = 900.0


def normalize_address(text: str) -> Address | None:
    """Parse an IP address; an IPv4-mapped IPv6 one becomes plain IPv4.

    A zone (`fe80::1%eth0`) is dropped. Anything that is not an IP address
    (a name, an empty string) gives None.
    """
    try:
        address = ip_address(text.split("%", 1)[0].strip())
    except ValueError:
        return None
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def peer_address(request: web.Request) -> Address | None:
    """Return the address of the socket the request arrived on (no headers)."""
    transport = request.transport
    peer = transport.get_extra_info("peername") if transport is not None else None
    # (host, port) for IPv4, (host, port, flow, scope) for IPv6; a Unix socket
    # gives a string or nothing.
    if not isinstance(peer, tuple) or not peer or not isinstance(peer[0], str):
        return None
    return normalize_address(peer[0])


async def _tv_addresses(hass: HomeAssistant, host: str) -> frozenset[Address]:
    """Addresses the configured TV `host` stands for; a name is looked up."""
    if (address := normalize_address(host)) is not None:
        return frozenset({address})
    cache: dict[str, tuple[float, frozenset[Address]]] = hass.data.setdefault(
        _RESOLVED, {}
    )
    now = hass.loop.time()
    if (cached := cache.get(host)) is not None and cached[0] > now:
        return cached[1]
    found: set[Address] = set()
    try:
        async with asyncio.timeout(_RESOLVE_TIMEOUT):
            infos = await hass.loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, TimeoutError) as err:
        _LOGGER.debug("Could not look up the TV address %s: %s", host, err)
    else:
        for info in infos:
            if (address := normalize_address(str(info[4][0]))) is not None:
                found.add(address)
    addresses = frozenset(found)
    cache[host] = (now + (_RESOLVE_TTL if addresses else _RESOLVE_RETRY), addresses)
    return addresses


async def async_from_tv(
    hass: HomeAssistant, request: web.Request, entry: ConfigEntry
) -> bool:
    """Tell whether `request` came straight from the TV of `entry`.

    Call this only once the request's secret matched `entry`: a refusal is
    logged (at most every 15 minutes per TV), so that a setup where the TV
    reaches Home Assistant through NAT or a proxy finds out why it is refused.
    """
    host = str(entry.data.get(CONF_HOST, "")).strip()
    peer = peer_address(request)
    if peer is not None and host and peer in await _tv_addresses(hass, host):
        return True
    _warn_refused(hass, entry, host, peer)
    return False


def _warn_refused(
    hass: HomeAssistant, entry: ConfigEntry, host: str, peer: Address | None
) -> None:
    warned: dict[str, float] = hass.data.setdefault(_WARNED, {})
    now = hass.loop.time()
    if warned.get(entry.entry_id, float("-inf")) > now:
        return
    warned[entry.entry_id] = now + _WARN_EVERY
    _LOGGER.warning(
        "Refused a request from the Samstream TV app of %s: it came from %s, not "
        "from the TV's own address %s. The TV must reach Home Assistant directly, "
        "with its own IP address: not through a reverse proxy, NAT (a guest or "
        "NATed VLAN), or a container network that hides the source address. "
        "Point Home Assistant's internal URL at Home Assistant itself. "
        "This warning repeats at most every 15 minutes",
        entry.title,
        peer if peer is not None else "an unknown address",
        host or "(none set)",
    )
