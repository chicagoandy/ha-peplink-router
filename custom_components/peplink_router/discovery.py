"""Helpers for finding Peplink routers on the network (no Home Assistant imports).

Home Assistant's DHCP discovery also scans the local network (ARP table plus
reverse-DNS names, hourly), so the router that is the default gateway is found
by its MAC address even though it never asks for a DHCP lease. manifest.json
lists the prefixes below; keep the two in step.
"""
from __future__ import annotations

# IEEE MA-L blocks registered to Peplink International Ltd. and Pepwave Limited.
PEPLINK_OUIS = frozenset({"00116E", "1056CA", "D413F8", "6CA3D3", "A8C0EA"})


def _hex(mac: str) -> str:
    return "".join(c for c in (mac or "") if c not in ":-.").upper()


def is_peplink_mac(mac: str) -> bool:
    """True when the MAC address carries a Peplink or Pepwave prefix."""
    return _hex(mac)[:6] in PEPLINK_OUIS


def split_host(host: str) -> tuple[str, str | None]:
    """Split a stored host ("192.168.1.1", "router.lan:8443", "[fe80::1]:8443")."""
    host = (host or "").strip()
    if host.startswith("["):
        address, _, rest = host[1:].partition("]")
        return address, rest[1:] if rest.startswith(":") else None
    if host.count(":") == 1:
        address, port = host.split(":")
        return address, port
    return host, None


def with_address(stored_host: str, ip: str) -> str:
    """The stored host pointed at a new IP address, keeping any custom port."""
    _, port = split_host(stored_host)
    if port is None:
        return ip
    return f"[{ip}]:{port}" if ":" in ip else f"{ip}:{port}"
