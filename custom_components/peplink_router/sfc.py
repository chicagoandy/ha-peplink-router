"""SpeedFusion Connect (SFC) exit nodes and routing (no Home Assistant imports).

Learned from the web admin (tests/fixtures/webui/sfc-recording, BR1 Mini 5G,
fw 8.5.2):

Exit nodes: config.speedfusionConnectProtect.profile, undocumented, on the
web-UI API. GET with reference=yes&hash=true returns the configured exit nodes
keyed by profile ID (cityCode, name "SFC-<code>"), the 42 choices under
reference.location, and a top-level `hash`. POST action "add" (a full
profile, as the web admin sends it) or "remove" (id and name) carries that
hash as a version check; cmd.config.apply makes it live. Profile IDs are
reassigned, so everything here is keyed by city code.

Routing: config.speedfusionConnectProtect, documented (8.3.0+) for
`client` and `accessPoint`; `saas` (cloud applications) is the same
function with a list Peplink doesn't document. Each list is written whole
(action "replace") and applied with cmd.config.apply. The router decides by
app first, then Wi-Fi network, then client (trafficPriority).
"""
from __future__ import annotations

import re
from typing import Any

EXIT_NODE_FUNC = "config.speedfusionConnectProtect.profile"
ROUTING_FUNC = "config.speedfusionConnectProtect"
MAX_EXIT_NODES = 3  # "You can connect up to 3 different sfc locations."
OFF = "Off"
RELAY_CODE = "sfh"  # [Relay Sharing]: relay mode, not an exit node
KINDS = ("client", "accessPoint", "saas")
_KEY = {"client": "mac", "accessPoint": "ssid", "saas": "service"}
_CODE = re.compile(r"^[A-Za-z]{3}$|^auto$")


def label(location: dict[str, Any]) -> str:
    """Short option label: 'Atlanta (ATL)', 'Hong Kong (HKG)', 'Automatic'."""
    code = location.get("cityCode")
    city = location.get("city")
    if code == "auto":
        return "Automatic"
    if city:
        return f"{city} ({code})"
    return location.get("name") or str(code)


def parse_exit_nodes(answer: Any) -> dict[str, Any] | None:
    """{"hash", "configured": {code: {id, name, enable, label}}, "available": {code: label}}.

    `answer` is the router's whole reply (the hash sits beside "response").
    None if it isn't an ok answer.
    """
    if not isinstance(answer, dict) or answer.get("stat") != "ok":
        return None
    resp = answer.get("response")
    if not isinstance(resp, dict):
        return None
    reference = resp.get("reference") if isinstance(resp.get("reference"), dict) else {}
    available: dict[str, str] = {}
    for loc in reference.get("location") or []:
        if not isinstance(loc, dict) or loc.get("sfh") or loc.get("cityCode") == RELAY_CODE:
            continue
        code = loc.get("cityCode")
        if isinstance(code, str) and _CODE.match(code):
            available[code] = label(loc)

    configured: dict[str, dict[str, Any]] = {}
    order = resp.get("order")
    for pid in order if isinstance(order, list) else []:
        profile = resp.get(str(pid))
        if not isinstance(profile, dict):
            continue
        code = profile.get("cityCode")
        if not isinstance(code, str) or code == RELAY_CODE:
            continue
        configured[code] = {
            "id": int(pid),
            "name": profile.get("name") or f"SFC-{code}",
            "enable": profile.get("enable", True),
            "label": available.get(code, code),
        }
    return {"hash": answer.get("hash"), "configured": configured, "available": available}


def add_body(code: str, wan_ids: list[int], hash_: str | None) -> dict[str, Any]:
    """The web admin's "add exit node" request (green tick), for city `code`."""
    wans: dict[str, Any] = {
        str(w): {
            "priority": "1", "remote": "0", "direction": "0",
            "latency": {"value": "", "unit": "ms"}, "pullback": {"unit": "ms"},
        }
        for w in wan_ids
    }
    wans["order"] = list(wan_ids)
    profile = {
        "id": 0, "masterId": 0, "wanSmoothingOnSameLink": "", "tos": False,
        "wanSmoothing": "", "forwardErrorCorrection": {"level": None, "burst": False},
        "fragmentationScheme": "", "tunnel": {"name": "", "id": 1},
        "bandwidthLimit": None,
        "trafficDistribution": {"mode": "dynamic_wrr", "detail": {
            "congestionLatency": 100, "detectPacketLoss": True,
            "handleBufferbloat": True, "optimizeTcpAck": True, "jitterBuffer": None}},
        "wan": wans, "enable": True, "encryption": "aes256",
        "authentication": {"type": "", "shareRemoteId": False},
        "nat": {"enable": False, "lan": 0}, "remoteServer": None,
        "cityCode": code, "checkPoint": False,
    }
    return {"reference": "yes", "webui": "yes", "action": "add", "list": [profile],
            "func": EXIT_NODE_FUNC, "hash": hash_}


def remove_body(node: dict[str, Any], hash_: str | None) -> dict[str, Any]:
    """The web admin's "remove exit node" request (red cross)."""
    return {"reference": "yes", "webui": "yes", "action": "remove", "id": node["id"],
            "name": node["name"], "func": EXIT_NODE_FUNC, "hash": hash_}


def _norm_mac(mac: Any) -> str:
    return str(mac or "").upper().replace("-", ":")


def parse_routing(response: Any) -> dict[str, Any] | None:
    """{"client": {MAC: code}, "accessPoint": {ssid: {code, reference}},
    "saas": {service: code}, "services": {service: name}} from the `response`
    part of config.speedfusionConnectProtect (any infoType)."""
    if not isinstance(response, dict):
        return None
    result: dict[str, Any] = {"client": {}, "accessPoint": {}, "saas": {}, "services": {}}
    for entry in response.get("client") or []:
        if isinstance(entry, dict) and entry.get("mac"):
            result["client"][_norm_mac(entry["mac"])] = entry.get("cityCode") or entry.get("cloudLocation")
    for entry in response.get("accessPoint") or []:
        if isinstance(entry, dict) and entry.get("ssid"):
            result["accessPoint"][entry["ssid"]] = {
                "code": entry.get("cityCode"), "reference": entry.get("referenceSsid")}
    for entry in response.get("saas") or []:
        if isinstance(entry, dict) and entry.get("service"):
            result["saas"][entry["service"]] = entry.get("cityCode")
    saas_ref = ((response.get("reference") or {}).get("saas") or {}) if isinstance(
        response.get("reference"), dict) else {}
    order = saas_ref.get("order") if isinstance(saas_ref.get("order"), list) else [
        k for k in saas_ref if k != "order"]
    for code in order:
        item = saas_ref.get(code)
        if isinstance(item, dict) and item.get("name"):
            result["services"][code] = item["name"]
    return result


def routing_list(kind: str, routing: dict[str, Any], key: str, code: str | None,
                 reference: str | None = None) -> list[dict[str, Any]]:
    """The whole `kind` list to send with action "replace", with `key` routed to
    `code` (added or changed) or removed (code None). Others stay as they are."""
    if kind not in KINDS:
        raise ValueError(f"Unknown routing kind {kind!r}")
    if kind == "client":
        key = _norm_mac(key)
        current = dict(routing.get("client") or {})
        if code:
            current[key] = code
        else:
            current.pop(key, None)
        return [{"cityCode": c, "mac": m, "tunnelId": 1} for m, c in current.items()]
    if kind == "saas":
        current = dict(routing.get("saas") or {})
        if code:
            current[key] = code
        else:
            current.pop(key, None)
        return [{"cityCode": c, "service": s, "tunnelId": 1} for s, c in current.items()]
    current = {s: dict(v) for s, v in (routing.get("accessPoint") or {}).items()}
    if code:
        entry = current.setdefault(key, {"reference": reference})
        entry["code"] = code
        if reference:
            entry["reference"] = reference
        if not entry.get("reference"):
            raise ValueError(f"Wi-Fi network {key!r} needs the network it is based on")
    else:
        current.pop(key, None)
    return [{"cityCode": v["code"], "referenceSsid": v["reference"], "ssid": s, "tunnelId": 1}
            for s, v in current.items()]


def without_code(kind: str, routing: dict[str, Any], code: str) -> list[dict[str, Any]] | None:
    """The whole `kind` list minus rules through exit node `code`; None if none use it."""
    entries = routing.get(kind) or {}
    stale = [k for k, v in entries.items() if (v.get("code") if isinstance(v, dict) else v) == code]
    if not stale:
        return None
    kept = {**routing, kind: {k: v for k, v in entries.items() if k not in stale}}
    # Removing a key that is already gone returns the list as it stands.
    return routing_list(kind, kept, stale[0], None)


def code_for_option(option: str, configured: dict[str, dict[str, Any]]) -> str | None:
    """Exit-node select option ('Off' or a label) -> city code (None for Off)."""
    if option == OFF:
        return None
    for code, node in configured.items():
        if option in (node["label"], code):
            return code
    raise ValueError(f"{option!r} is not one of the router's exit nodes")


def options(configured: dict[str, dict[str, Any]]) -> list[str]:
    """Select options: Off, then each configured exit node by label."""
    return [OFF] + [node["label"] for node in configured.values()]


def option_for_code(code: str | None, configured: dict[str, dict[str, Any]]) -> str | None:
    if not code:
        return OFF
    node = configured.get(code)
    return node["label"] if node else code
