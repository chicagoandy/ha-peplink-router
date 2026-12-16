"""Check the client-list helpers against recorded router responses."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).parent.parent
_spec = importlib.util.spec_from_file_location(
    "clients", ROOT / "custom_components" / "peplink_router" / "clients.py"
)
clients = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(clients)

BR1_MINI = ROOT / "tests" / "fixtures" / "MAX-BR1-MINI-5GN-T-PRM_8.5.2s150-build-5332"


def client_list(name: str = "status.client") -> list[dict]:
    return json.loads((BR1_MINI / f"{name}.json").read_text())["response"]["list"]


def test_active_summaries():
    raw = client_list()
    summary = clients.active_summaries(raw)
    assert len(summary) == sum(1 for c in raw if c.get("active", True) is not False)
    assert all(r["active"] for r in summary)
    names = [r.get("name") or "~" for r in summary]
    assert names == sorted(names, key=str.lower)
    for record in summary:
        assert clients.is_mac(record["mac"])
        assert record["ip"].startswith("192.168.")


def test_macs_and_labels():
    raw = client_list()
    found = clients.macs(raw)
    assert len(found) == len({c["mac"].upper() for c in raw})
    assert all(m == m.upper() for m in found)
    assert "(" in clients.label(raw[0]) and raw[0]["mac"] in clients.label(raw[0])


def test_helpers():
    assert clients.norm_mac("aa-bb-cc-dd-ee-ff") == "AA:BB:CC:DD:EE:FF"
    assert not clients.is_mac("01ENTRY_gps")
    assert clients.client_name({"name": "Unknown Device"}) is None
    assert clients.client_name({"hostname": "pve"}) == "pve"
    assert clients.is_active({}) is True
    assert clients.is_active({"active": False}) is False
    rec = clients.summary({"name": "x", "mac": "AA:BB:CC:DD:EE:FF", "signal": {"strength": -60}})
    assert rec["signal_dbm"] == -60
    legacy = clients.summary({"name": "y", "signalStrength": {"value": -70}})
    assert legacy["signal_dbm"] == -70


def test_detailed_summary_has_speed_signal_and_lease():
    """The infoType=signalStrength list (BR1 Mini 5G, fw 8.5.2) carries the extra fields."""
    raw = client_list("status.client.active")
    wireless = next(c for c in raw if c.get("connectionType") == "wireless")
    rec = clients.summary(wireless)
    assert rec["signal_dbm"] == -65
    assert rec["signal_level"] == 4
    assert rec["download_kbps"] == 0 and rec["upload_kbps"] == 0
    assert rec["lease_expires_in"] == 54490
    assert rec["lease_type"] == "dhcp"
    assert rec["ssid"] == "essid-1"
    wired = clients.summary(next(c for c in raw if c.get("connectionType") == "ethernet"))
    assert "download_kbps" in wired and "signal_dbm" not in wired


def test_summary_without_details_leaves_them_out():
    rec = clients.summary(client_list("status.client")[0])
    for key in ("download_kbps", "upload_kbps", "signal_dbm", "signal_level"):
        assert key not in rec
    assert "lease_expires_in" in rec


SECOND_CAPTURE = ROOT / "tests" / "fixtures" / "MAX-BR1-MINI-5GN-T-PRM_8.5.2s150-build-5332_2026-12-16"


def test_recorded_detail_call_gives_every_client_the_extras():
    """The integration's exact client call (no activeOnly), recorded 2026-12-16."""
    raw = json.loads((SECOND_CAPTURE / "status.client.detail.json").read_text())["response"]["list"]
    assert raw and all("speed" in c and "lease" in c for c in raw)
    wireless = [clients.summary(c) for c in raw if c.get("connectionType") == "wireless"]
    assert wireless and all("signal_dbm" in r and "signal_level" in r for r in wireless)
    assert all("download_kbps" in r for r in (clients.summary(c) for c in raw))
