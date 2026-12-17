"""SpeedFusion VPN status from the documented status.pepvpn (no Home Assistant imports).

status.pepvpn (fw 7.1.0+, "API beta") with infoType "profile peer" returns:
- profile: {"order": [ids], "siteId": str, "<id>": {name, master, status, type,
  peerCount, userCount, conflictCount, vlanId, userShared}}
- peer: [{serialNumber, status, name, profileId, secure, type, username, peerId,
  route...}]

status is one of START, AUTHEN, TUNNEL, ROUTE, CONFLICT, CONNECTED (Peplink's
spelling); only CONNECTED means traffic can flow.
"""
from __future__ import annotations

import re
from typing import Any

STATUSES = ("start", "authen", "tunnel", "route", "conflict", "connected")


# "SFC-ATL"; with several tunnels "SFC-ATL (1)", "SFC-ATL (2 - tester)".
_SFC_NAME = re.compile(r"^SFC-([A-Za-z]{3})(?: \((\d+)(?: - .*)?\))?$")
_SFC_RELAY = re.compile(r"^SFC-RELAY-SERVER-[A-Za-z]{3}$")


def profile_key(profile_id: str, name: Any) -> str:
    """Stable key: "sfc_ATL" for a SpeedFusion Connect exit node (its tunnel 1),
    "sfc_ATL_2" for its tunnel 2..., else the profile ID.

    The router reassigns SFC profile IDs when exit nodes are added or removed
    (SFC-ATL went from 60000 to 60001), so those are keyed by city code.
    """
    text = str(name or "")
    if _SFC_RELAY.match(text):
        return "sfc_relay"  # one relay at most; its city can change
    match = _SFC_NAME.match(text)
    if not match:
        return str(profile_id)
    tunnel = int(match.group(2) or 1)
    return f"sfc_{match.group(1).upper()}" + (f"_{tunnel}" if tunnel > 1 else "")


def _sfc_parts(name: Any) -> tuple[str | None, int | None]:
    """(city code, tunnel number) of an exit node profile name, else (None, None)."""
    match = _SFC_NAME.match(str(name or ""))
    return (match.group(1).upper(), int(match.group(2) or 1)) if match else (None, None)


def _status(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    return text if text in STATUSES else None


def parse(response: Any) -> dict[str, dict[str, Any]]:
    """{key: {name, city_code, status, connected, type, peer_count, peers: [...]}}.

    key is profile_key: "sfc_ATL" for SpeedFusion Connect, else the profile ID.

    Peers are grouped under their profile; a peer whose profile is not listed
    is dropped. Anything malformed is skipped rather than raised.
    """
    if not isinstance(response, dict):
        return {}
    profiles_raw = response.get("profile")
    if not isinstance(profiles_raw, dict):
        return {}
    order = profiles_raw.get("order")
    ids = [str(i) for i in order] if isinstance(order, list) else [
        k for k in profiles_raw if k not in ("order", "siteId")
    ]

    profiles: dict[str, dict[str, Any]] = {}
    by_id: dict[str, dict[str, Any]] = {}
    for pid in ids:
        raw = profiles_raw.get(pid)
        if not isinstance(raw, dict):
            continue
        status = _status(raw.get("status"))
        key = profile_key(pid, raw.get("name"))
        profiles[key] = by_id[pid] = {
            "name": raw.get("name") or f"Profile {pid}",
            "city_code": _sfc_parts(raw.get("name"))[0],
            "tunnel": _sfc_parts(raw.get("name"))[1],
            "status": status,
            "connected": status == "connected" if status else None,
            "type": raw.get("type"),
            "peer_count": raw.get("peerCount"),
            "peers": [],
        }

    peers = response.get("peer")
    for peer in peers if isinstance(peers, list) else []:
        if not isinstance(peer, dict):
            continue
        profile = by_id.get(str(peer.get("profileId")))
        if profile is None:
            continue
        status = _status(peer.get("status"))
        profile["peers"].append({
            k: v for k, v in {
                "name": peer.get("name"),
                "status": status,
                "connected": status == "connected" if status else None,
                "secure": peer.get("secure"),
                "type": peer.get("type"),
            }.items() if v is not None
        })

    for profile in profiles.values():
        if profile["peer_count"] is None:
            profile["peer_count"] = len(profile["peers"])
        profile["connected_peers"] = sum(1 for p in profile["peers"] if p.get("connected"))
    return profiles
