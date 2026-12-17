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
NONE = "None"
BLANK = ""  # unselected option of the act-on-pick selects (shown empty)  # pick selects with nothing picked (instead of "unknown")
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
    """{"hash", "configured": {code: {id, name, enable, label, tunnels}}, "available": {code: label}}.

    tunnels: [{id (1, 2...), profile_id, name, wan: {wan_id: priority or None}}].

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

    # An exit node with several tunnels is several profiles with the same
    # cityCode and name: tunnel 1 holds tunnel.chain (all its tunnels' IDs),
    # the others have tunnel {id: n, name}. A node with one tunnel has no
    # "tunnel" key. The node is tunnel 1 (removing it removes them all).
    configured: dict[str, dict[str, Any]] = {}
    tunnels: dict[str, list[dict[str, Any]]] = {}
    order = resp.get("order")
    for pid in order if isinstance(order, list) else []:
        profile = resp.get(str(pid))
        if not isinstance(profile, dict):
            continue
        code = profile.get("cityCode")
        if not isinstance(code, str) or code == RELAY_CODE:
            continue
        tunnel = profile.get("tunnel") if isinstance(profile.get("tunnel"), dict) else {}
        number = tunnel.get("id") if isinstance(tunnel.get("id"), int) else 1
        tunnels.setdefault(code, []).append({
            "id": number, "profile_id": int(pid),
            "name": tunnel.get("name") or "", "wan": wan_priorities(profile.get("wan")),
        })
        if number == 1 or code not in configured:
            configured[code] = {
                "id": int(pid),
                "name": profile.get("name") or f"SFC-{code}",
                "enable": profile.get("enable", True),
                "label": available.get(code, code),
            }
    for code, node in configured.items():
        node["tunnels"] = sorted(tunnels[code], key=lambda t: t["id"])
    return {"hash": answer.get("hash"), "configured": configured, "available": available}


def wan_priorities(wan: Any) -> dict[str, int | None]:
    """{wan_id: priority, None = OFF} of one exit node tunnel (OFF reads back as null)."""
    if not isinstance(wan, dict):
        return {}
    order = wan.get("order") if isinstance(wan.get("order"), list) else [k for k in wan if k != "order"]
    out: dict[str, int | None] = {}
    for wan_id in order:
        entry = wan.get(str(wan_id))
        if isinstance(entry, dict):
            p = entry.get("priority")
            out[str(wan_id)] = p if isinstance(p, int) and not isinstance(p, bool) and p > 0 else None
    return out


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
    result: dict[str, Any] = {"client": {}, "accessPoint": {}, "saas": {}, "services": {},
                              "tunnels": {kind: {} for kind in KINDS}}

    def _tunnel(kind: str, key: str, entry: dict[str, Any]) -> None:
        # Which tunnel of the exit node the rule uses; kept when the list is rewritten.
        tid = entry.get("tunnelId")
        if isinstance(tid, int) and not isinstance(tid, bool) and tid != 1:
            result["tunnels"][kind][key] = tid

    for entry in response.get("client") or []:
        if isinstance(entry, dict) and entry.get("mac"):
            mac = _norm_mac(entry["mac"])
            result["client"][mac] = entry.get("cityCode") or entry.get("cloudLocation")
            _tunnel("client", mac, entry)
    for entry in response.get("accessPoint") or []:
        if isinstance(entry, dict) and entry.get("ssid"):
            result["accessPoint"][entry["ssid"]] = {
                "code": entry.get("cityCode"), "reference": entry.get("referenceSsid")}
            _tunnel("accessPoint", entry["ssid"], entry)
    for entry in response.get("saas") or []:
        if isinstance(entry, dict) and entry.get("service"):
            result["saas"][entry["service"]] = entry.get("cityCode")
            _tunnel("saas", entry["service"], entry)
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
    `code` (added or changed) or removed (code None). Others stay as they are,
    on the tunnel they use; a rule that is added or moved uses tunnel 1."""
    if kind not in KINDS:
        raise ValueError(f"Unknown routing kind {kind!r}")
    tunnels = dict(((routing.get("tunnels") or {}).get(kind)) or {})
    if kind == "client":
        key = _norm_mac(key)
        current = dict(routing.get("client") or {})
        if code:
            current[key] = code
        else:
            current.pop(key, None)
        tunnels.pop(key, None)
        return [{"cityCode": c, "mac": m, "tunnelId": tunnels.get(m, 1)} for m, c in current.items()]
    if kind == "saas":
        current = dict(routing.get("saas") or {})
        if code:
            current[key] = code
        else:
            current.pop(key, None)
        tunnels.pop(key, None)
        return [{"cityCode": c, "service": s, "tunnelId": tunnels.get(s, 1)} for s, c in current.items()]
    tunnels.pop(key, None)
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
    return [{"cityCode": v["code"], "referenceSsid": v["reference"], "ssid": s,
             "tunnelId": tunnels.get(s, 1)} for s, v in current.items()]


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


def sorted_labels(labels: Any) -> list[str]:
    """Labels A-Z by city, with Automatic first."""
    return sorted(labels, key=lambda lbl: (lbl != "Automatic", lbl.casefold()))


def options(configured: dict[str, dict[str, Any]]) -> list[str]:
    """Select options: Off, then the configured exit nodes A-Z."""
    return [OFF] + sorted_labels(node["label"] for node in configured.values())


def option_for_code(code: str | None, configured: dict[str, dict[str, Any]]) -> str | None:
    if not code:
        return OFF
    node = configured.get(code)
    return node["label"] if node else code


# ---- Relay mode (web-UI API; tests/fixtures/webui/sfc-relay*) ----------------
#
# config.speedfusionConnectRelay: one relay at most, at one of fewer cities
# (18 on fw 8.5.2); add/remove like exit nodes, the profile carrying
# speedfusionConnectRelay.shareCode (the router fills it in; it is a secret
# and never exposed). config.speedfusionConnectRelay.accessControl: who may
# come in. status.speedfusionConnectRelay.incomingDevice: who is connected.

RELAY_FUNC = "config.speedfusionConnectRelay"
RELAY_ACCESS_FUNC = "config.speedfusionConnectRelay.accessControl"
RELAY_INCOMING_FUNC = "status.speedfusionConnectRelay.incomingDevice"

NETWORK_ALL = "All networks"
NETWORK_PROTECT = "Protect private networks"
NETWORK_OPTIONS = [NETWORK_ALL, NETWORK_PROTECT]
DEVICE_ALL = "Allow all remote devices"
DEVICE_LIST = "Block all except the allowed list"
DEVICE_OPTIONS = [DEVICE_ALL, DEVICE_LIST]
_SERIAL = re.compile(r"^[0-9A-Z]{4}-[0-9A-Z]{4}-[0-9A-Z]{4}$")


def parse_relay(answer: Any) -> dict[str, Any] | None:
    """{"hash", "node": {code, id, name, label} or None, "available": {code: label}}."""
    if not isinstance(answer, dict) or answer.get("stat") != "ok":
        return None
    resp = answer.get("response") if isinstance(answer.get("response"), dict) else {}
    reference = resp.get("reference") if isinstance(resp.get("reference"), dict) else {}
    available = {
        loc["cityCode"]: label(loc)
        for loc in reference.get("location") or []
        if isinstance(loc, dict) and isinstance(loc.get("cityCode"), str)
        and _CODE.match(loc["cityCode"]) and loc["cityCode"] != "auto"
    }
    node = None
    order = resp.get("order")
    for pid in order if isinstance(order, list) else []:
        profile = resp.get(str(pid))
        if isinstance(profile, dict) and isinstance(profile.get("cityCode"), str):
            code = profile["cityCode"]
            node = {"code": code, "id": int(pid),
                    "name": profile.get("name") or f"SFC-RELAY-SERVER-{code}",
                    "label": available.get(code, code)}
            break
    return {"hash": answer.get("hash"), "node": node, "available": available}


def relay_add_body(code: str, wan_ids: list[int], hash_: str | None) -> dict[str, Any]:
    """The web admin's "turn relay on" request: the exit-node profile, plus an
    empty share code for the router to fill in."""
    body = add_body(code, wan_ids, hash_)
    body["func"] = RELAY_FUNC
    body["list"][0]["speedfusionConnectRelay"] = {"shareCode": ""}
    return body


def relay_remove_body(node: dict[str, Any], hash_: str | None) -> dict[str, Any]:
    return {"reference": "yes", "webui": "yes", "action": "remove", "id": node["id"],
            "name": node["name"], "func": RELAY_FUNC, "hash": hash_}


def parse_relay_access(answer: Any) -> dict[str, Any] | None:
    """{"hash", "network": NETWORK_*, "device": DEVICE_*, "devices": [{serial, note}]}."""
    if not isinstance(answer, dict) or answer.get("stat") != "ok":
        return None
    resp = answer.get("response") if isinstance(answer.get("response"), dict) else {}
    block = (resp.get("networkAccess") or {}).get("block") if isinstance(
        resp.get("networkAccess"), dict) else None
    devices = [
        {"serial": d.get("serialNumber"), "note": d.get("note") or ""}
        for d in resp.get("deviceList") or []
        if isinstance(d, dict) and d.get("serialNumber") and d.get("allow", True)
    ]
    return {
        "hash": answer.get("hash"),
        "network": NETWORK_PROTECT if block == "private" else NETWORK_ALL,
        "device": DEVICE_LIST if resp.get("deviceAccess") == "white" else DEVICE_ALL,
        "devices": devices,
    }


def normalize_serial(serial: str) -> str:
    """'abcd-1234-ef56' -> 'ABCD-1234-EF56'; ValueError if it isn't a Peplink serial."""
    text = str(serial or "").strip().upper()
    if not _SERIAL.match(text):
        raise ValueError(f"{serial!r} is not a Peplink serial number (XXXX-XXXX-XXXX)")
    return text


def relay_access_body(network: str, device: str, devices: list[dict[str, str]],
                      hash_: str | None) -> dict[str, Any]:
    """The web admin's access-control Save (action replace)."""
    if network not in NETWORK_OPTIONS or device not in DEVICE_OPTIONS:
        raise ValueError(f"Unknown relay access {network!r} / {device!r}")
    body: dict[str, Any] = {
        "action": "replace",
        "deviceAccess": "white" if device == DEVICE_LIST else None,
        # Serials typed by the user are checked by the action (normalize_serial);
        # the router's own list is sent back as it is.
        "deviceList": [{"allow": True, "note": d.get("note") or "",
                        "serialNumber": d["serial"]} for d in devices],
        "func": RELAY_ACCESS_FUNC,
        "hash": hash_,
    }
    if network == NETWORK_PROTECT:
        body["networkAccess"] = {"block": "private"}
    return body


def parse_incoming(answer: Any) -> list[dict[str, Any]]:
    """Remote devices connected through the relay. With none the router answers
    {"stat": "ok"} without a response; the shape with devices is not recorded
    yet, so this keeps whatever list it finds."""
    if not isinstance(answer, dict) or answer.get("stat") != "ok":
        return []
    resp = answer.get("response")
    if isinstance(resp, list):
        return [d for d in resp if isinstance(d, dict)]
    if isinstance(resp, dict):
        if isinstance(resp.get("list"), list):
            return [d for d in resp["list"] if isinstance(d, dict)]
        order = resp.get("order")
        if isinstance(order, list):
            return [resp[str(k)] for k in order if isinstance(resp.get(str(k)), dict)]
    return []


def active_summary(exit_nodes: dict[str, Any] | None, relay: dict[str, Any] | None,
                   status: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """State and attributes of the Exit nodes sensor: the active exit nodes A-Z
    ("None" without any), each with its tunnel status from status.pepvpn."""
    configured = (exit_nodes or {}).get("configured", {})
    nodes = []
    for code, node in configured.items():
        tunnel = status.get(f"sfc_{code}") or {}
        nodes.append({"code": code, "label": node["label"],
                      "status": tunnel.get("status"), "connected": tunnel.get("connected")})
    nodes.sort(key=lambda n: (n["label"] != "Automatic", n["label"].casefold()))
    relay_node = (relay or {}).get("node")
    relay_tunnel = status.get("sfc_relay") or {}
    state = ", ".join(n["label"] for n in nodes) or NONE
    return state, {
        "exit_nodes": nodes,
        "count": len(nodes),
        "max": MAX_EXIT_NODES,
        "relay": relay_node["label"] if relay_node else None,
        "relay_status": relay_tunnel.get("status") if relay_node else None,
    }


# ---- Configure > SpeedFusion Connect (options flow) planning ----------------


def ssid_names(response: Any) -> list[str]:
    """Wi-Fi network names from config.ssid.profile (documented), A-Z."""
    if not isinstance(response, dict):
        return []
    names = {p.get("name") for k, p in response.items()
             if k not in ("order", "reference") and isinstance(p, dict) and p.get("name")}
    return sorted(names, key=str.casefold)


def lists_from_routing(routing: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """The router's current routing as the lists a replace would send."""
    return {
        "saas": [{"cityCode": c, "service": s, "tunnelId": 1}
                 for s, c in (routing.get("saas") or {}).items()],
        "client": [{"cityCode": c, "mac": m, "tunnelId": 1}
                   for m, c in (routing.get("client") or {}).items()],
        "accessPoint": [{"cityCode": v["code"], "referenceSsid": v["reference"], "ssid": s, "tunnelId": 1}
                        for s, v in (routing.get("accessPoint") or {}).items()],
    }


def routing_from_selection(selection: dict[str, dict[str, Any]]) -> tuple[dict[str, list], list[str]]:
    """Lists for each kind from what was ticked per exit node, and conflicts.

    selection: {code: {"apps": [service], "clients": [MAC], "wifi": {ssid: base ssid}}}.
    Something ticked under two exit nodes is a conflict ("ZOOM: ATL, MIA").
    """
    lists: dict[str, list] = {"saas": [], "client": [], "accessPoint": []}
    seen: dict[tuple[str, str], list[str]] = {}
    for code in selection:
        chosen = selection[code]
        for service in chosen.get("apps", []):
            seen.setdefault(("app", service), []).append(code)
            lists["saas"].append({"cityCode": code, "service": service, "tunnelId": 1})
        for mac in chosen.get("clients", []):
            mac = _norm_mac(mac)
            seen.setdefault(("client", mac), []).append(code)
            lists["client"].append({"cityCode": code, "mac": mac, "tunnelId": 1})
        for ssid, base in (chosen.get("wifi") or {}).items():
            seen.setdefault(("wifi", ssid), []).append(code)
            lists["accessPoint"].append({"cityCode": code, "referenceSsid": base, "ssid": ssid, "tunnelId": 1})
    conflicts = [f"{key}: {', '.join(codes)}" for (_, key), codes in seen.items() if len(codes) > 1]
    return lists, conflicts


def changed_lists(current: dict[str, list], wanted: dict[str, list]) -> dict[str, list]:
    """Only the kinds whose rules differ (order doesn't matter)."""
    def key(items: list) -> list:
        return sorted(json_key(i) for i in items)
    return {kind: wanted[kind] for kind in wanted if key(wanted[kind]) != key(current.get(kind, []))}


def json_key(item: dict[str, Any]) -> str:
    return "|".join(f"{k}={item[k]}" for k in sorted(item))


def parse_serial_lines(text: str | None) -> list[dict[str, str]]:
    """Allowed relay devices typed one per line: "SERIAL" or "SERIAL note"."""
    devices = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        serial, _, note = line.partition(" ")
        devices.append({"serial": normalize_serial(serial.rstrip(",")), "note": note.strip(" ,")})
    return devices


def format_serial_lines(devices: list[dict[str, str]]) -> str:
    return "\n".join(f"{d['serial']} {d['note']}".strip() for d in devices)


# ---- SpeedFusion Connect device: choices for its selects --------------------


def pick_options(items: dict[str, str], unselected: str = NONE) -> list[str]:
    """Options of an Add/Remove select: the unselected option, then the labels A-Z."""
    return [unselected] + sorted_labels(items.values())


def key_for(option: str, items: dict[str, str], unselected: str = NONE) -> str | None:
    """The key (city code, MAC, service, SSID) of a picked label; None for the
    unselected option."""
    if option == unselected:
        return None
    for key, lbl in items.items():
        if lbl == option:
            return key
    raise ValueError(f"{option!r} is no longer available")


def routed(kind: str, routing: dict[str, Any], names: dict[str, str],
           configured: dict[str, dict[str, Any]]) -> dict[str, str]:
    """What is routed of one kind: key -> "name → Atlanta (ATL)"."""
    out = {}
    for key, value in (routing.get(kind) or {}).items():
        code = value.get("code") if isinstance(value, dict) else value
        node = (configured.get(code) or {}).get("label", code)
        out[key] = f"{names.get(key, key)} → {node}"
    return out


def unrouted(kind: str, routing: dict[str, Any], names: dict[str, str]) -> dict[str, str]:
    """Candidates to add: every known item of `kind` not routed yet."""
    taken = set(routing.get(kind) or {})
    return {key: lbl for key, lbl in names.items() if key not in taken}


def routed_list(kind: str, routing: dict[str, Any], names: dict[str, str],
                configured: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Attribute list for a Routed ... sensor: name and exit node, A-Z."""
    items = []
    for key, value in (routing.get(kind) or {}).items():
        code = value.get("code") if isinstance(value, dict) else value
        item = {"name": names.get(key, key), "exit_node": (configured.get(code) or {}).get("label", code)}
        if kind == "accessPoint":
            item["copy_of"] = value.get("reference")
        items.append(item)
    return sorted(items, key=lambda i: str(i["name"]).casefold())


def through(kind: str, routing: dict[str, Any], code: str) -> list[str]:
    """Keys (MAC, service, SSID) of `kind` routed through exit node `code`."""
    out = []
    for key, value in (routing.get(kind) or {}).items():
        if (value.get("code") if isinstance(value, dict) else value) == code:
            out.append(key)
    return out


def names_state(names: list[str], limit: int = 255) -> str:
    """Sensor state listing names A-Z ("None" without any), cut to fit."""
    if not names:
        return NONE
    text = ", ".join(sorted(names, key=str.casefold))
    return text if len(text) <= limit else text[: limit - 1].rstrip(", ") + "…"
