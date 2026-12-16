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

from typing import Any

STATUSES = ("start", "authen", "tunnel", "route", "conflict", "connected")


def _status(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    return text if text in STATUSES else None


def parse(response: Any) -> dict[str, dict[str, Any]]:
    """{profile_id: {name, status, connected, type, peer_count, peers: [...]}}.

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
    for pid in ids:
        raw = profiles_raw.get(pid)
        if not isinstance(raw, dict):
            continue
        status = _status(raw.get("status"))
        profiles[pid] = {
            "name": raw.get("name") or f"Profile {pid}",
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
        profile = profiles.get(str(peer.get("profileId")))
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
