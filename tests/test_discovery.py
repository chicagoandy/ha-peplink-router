"""DHCP discovery helpers: which MACs are Peplink routers, and following a new IP."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import test_api  # noqa: F401  (puts the integration folder on sys.path)
from discovery import PEPLINK_OUIS, is_peplink_mac, split_host, with_address

MANIFEST = Path(__file__).parent.parent / "custom_components" / "peplink_router" / "manifest.json"


@pytest.mark.parametrize("mac", [
    "d4:13:f8:40:e9:e0",  # BR1 Mini (MAX-BR1-3499)
    "d413f840e9e0",       # as DhcpServiceInfo gives it
    "00-11-6E-01-02-03",
    "10:56:ca:aa:bb:cc",
    "6C:A3:D3:00:00:01",
    "a8:c0:ea:12:34:56",  # Pepwave Limited
])
def test_peplink_macs_are_recognised(mac: str) -> None:
    assert is_peplink_mac(mac)


@pytest.mark.parametrize("mac", ["78:1c:3c:b9:4f:a8", "c0:61:9a:b8:8e:d0", "", "d4:13"])
def test_other_macs_are_not(mac: str) -> None:
    assert not is_peplink_mac(mac)


def test_manifest_lists_the_same_prefixes() -> None:
    dhcp = json.loads(MANIFEST.read_text())["dhcp"]
    prefixes = {m["macaddress"].rstrip("*") for m in dhcp if "macaddress" in m}
    assert prefixes == PEPLINK_OUIS
    assert {"registered_devices": True} in dhcp


@pytest.mark.parametrize(("stored", "expected"), [
    ("192.168.50.1", ("192.168.50.1", None)),
    ("192.168.50.1:8443", ("192.168.50.1", "8443")),
    ("router.lan", ("router.lan", None)),
    ("[fe80::1]:8443", ("fe80::1", "8443")),
    ("fe80::1", ("fe80::1", None)),
])
def test_split_host(stored: str, expected: tuple) -> None:
    assert split_host(stored) == expected


@pytest.mark.parametrize(("stored", "ip", "expected"), [
    ("192.168.50.1", "192.168.60.1", "192.168.60.1"),
    ("192.168.50.1:8443", "192.168.60.1", "192.168.60.1:8443"),
    ("router.lan", "192.168.60.1", "192.168.60.1"),
    ("[fe80::1]:8443", "fe80::2", "[fe80::2]:8443"),
])
def test_with_address_keeps_the_port(stored: str, ip: str, expected: str) -> None:
    assert with_address(stored, ip) == expected
