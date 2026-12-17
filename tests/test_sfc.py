"""SpeedFusion Connect exit nodes and routing, against the web-admin recording
(tests/fixtures/webui/sfc-recording, BR1 Mini 5G, fw 8.5.2)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import aiohttp
import pytest
from aioresponses import CallbackResult, aioresponses

from test_api import BASE, FIXTURES, HOST
from peplink_api import PeplinkAPI, PeplinkCommandError
import sfc

REC = Path(__file__).parent / "fixtures" / "webui" / "sfc-recording"


def call(n: int) -> dict:
    return json.loads(next(REC.glob(f"{n:02d}_*.json")).read_text())


# --- parsing ---------------------------------------------------------------

def test_exit_nodes_from_the_web_admin_read() -> None:
    nodes = sfc.parse_exit_nodes(call(12)["response"] | {"stat": "ok"})
    assert list(nodes["configured"]) == ["MIA", "ATL"]
    assert nodes["configured"]["ATL"] == {
        "id": 60001, "name": "SFC-ATL", "enable": True, "label": "Atlanta (ATL)",
        "tunnels": [{"id": 1, "profile_id": 60001, "name": "",
                     "wan": {"1": 1, "2": 1, "3": 1, "4": 1, "5": 1}}]}
    available = nodes["available"]
    assert len(available) == 41  # 42 choices minus [Relay Sharing]
    assert available["auto"] == "Automatic" and available["HKG"] == "Hong Kong (HKG)"
    assert "sfh" not in available


def test_hash_is_kept() -> None:
    nodes = sfc.parse_exit_nodes(call(9)["response"])
    assert nodes["hash"] == "REDACTED"  # present (scrubbed in the fixture)


def test_add_body_matches_the_web_admin() -> None:
    sent = call(13)["body"]
    built = sfc.add_body("SFO", [1, 2, 3, 4, 5], "REDACTED")
    assert built == sent


def test_remove_body_matches_the_web_admin() -> None:
    sent = call(16)["body"]
    built = sfc.remove_body({"id": 60002, "name": "SFC-SFO"}, "REDACTED")
    assert built == sent


def test_routing_lists_match_the_web_admin() -> None:
    apps = sfc.parse_routing(call(31)["response"]["response"])
    assert apps["saas"] == {"ZOOM": "ATL", "SHPT": "MIA"}
    assert apps["services"]["ZOOM"] == "Zoom" and len(apps["services"]) == 23
    # Adding Zoom to an empty list gives the first item the web admin sent.
    assert sfc.routing_list("saas", {"saas": {}}, "ZOOM", "ATL") == [
        {k: v for k, v in call(30)["body"]["saas"][0].items()}]
    assert sfc.routing_list("saas", apps, "ZOOM", None) == [
        {"cityCode": "MIA", "service": "SHPT", "tunnelId": 1}]

    clients = sfc.parse_routing(call(67)["response"]["response"])
    assert clients["client"] == {"02:00:00:00:00:0A": "ATL", "02:00:00:00:00:0B": "ATL"}
    one = {"client": {"02:00:00:00:00:0A": "ATL"}}
    assert sfc.routing_list("client", one, "02:00:00:00:00:0b", "ATL") == [
        {"cityCode": "ATL", "mac": "02:00:00:00:00:0A", "tunnelId": 1},
        {"cityCode": "ATL", "mac": "02:00:00:00:00:0B", "tunnelId": 1}]

    wifi = sfc.parse_routing(call(52)["response"]["response"])
    assert wifi["accessPoint"] == {"ssid-4": {"code": "ATL", "reference": "ssid-3"}}
    sent = call(51)["body"]["accessPoint"]
    assert sfc.routing_list("accessPoint", {"accessPoint": {}}, sent[0]["ssid"], "ATL",
                            sent[0]["referenceSsid"]) == sent


def test_new_wifi_needs_its_base_network() -> None:
    with pytest.raises(ValueError):
        sfc.routing_list("accessPoint", {"accessPoint": {}}, "Van-ATL", "ATL")


def test_without_code_drops_only_that_exit_node() -> None:
    routing = {"saas": {"ZOOM": "ATL", "SHPT": "MIA"}, "client": {}, "accessPoint": {}}
    assert sfc.without_code("saas", routing, "MIA") == [
        {"cityCode": "ATL", "service": "ZOOM", "tunnelId": 1}]
    assert sfc.without_code("client", routing, "MIA") is None


def test_select_options() -> None:
    configured = sfc.parse_exit_nodes(call(12)["response"] | {"stat": "ok"})["configured"]
    assert sfc.options(configured) == ["Off", "Atlanta (ATL)", "Miami (MIA)"]  # A-Z
    assert sfc.code_for_option("Atlanta (ATL)", configured) == "ATL"
    assert sfc.code_for_option("Off", configured) is None
    assert sfc.option_for_code("MIA", configured) == "Miami (MIA)"
    assert sfc.option_for_code(None, configured) == "Off"
    with pytest.raises(ValueError):
        sfc.code_for_option("Tokyo (TYO)", configured)


# --- API calls --------------------------------------------------------------

CGI = re.compile(rf"^{re.escape(BASE)}/cgi-bin/MANGA/api\.cgi(\?.*)?$")
ROUTING = re.compile(rf"^{re.escape(BASE)}/api/config\.speedfusionConnectProtect(\?.*)?$")
APPLY = re.compile(rf"^{re.escape(BASE)}/api/cmd\.config\.apply(\?.*)?$")


async def _api(session) -> PeplinkAPI:
    return PeplinkAPI(host=HOST, session=session, verify_ssl=False,
                      client_id="cid", client_secret="secret")


def _grant(m) -> None:
    m.post(f"{BASE}/api/auth.token.grant",
           payload={"stat": "ok", "response": {"accessToken": "tok-sfc", "expiresIn": 172800}})


def _exit_nodes_answer() -> dict:
    answer = dict(call(9)["response"])
    answer["hash"] = "h1"
    return answer


def _routing_router(state: dict, posts: list):
    def answer(url, **kwargs):
        if kwargs.get("json") is not None:
            posts.append(kwargs["json"])
            return CallbackResult(payload={"stat": "ok", "response": {}})
        kind = str(url).split("infoType=")[1].split("&")[0]
        items = state[kind]
        return CallbackResult(payload={"stat": "ok", "response": {kind: items}})
    return answer


async def test_add_exit_node_reads_hash_posts_and_applies() -> None:
    posts: list = []
    async with aiohttp.ClientSession() as session:
        api = await _api(session)
        with aioresponses() as m:
            _grant(m)

            def cgi(url, **kwargs):
                if kwargs.get("json") is not None:
                    posts.append(kwargs["json"])
                    return CallbackResult(payload={"stat": "ok"})
                assert "hash=true" in str(url) and "reference=yes" in str(url)
                return CallbackResult(payload=_exit_nodes_answer())

            m.get(CGI, callback=cgi, repeat=True)
            m.post(CGI, callback=cgi, repeat=True)
            m.post(APPLY, payload={"stat": "ok"})
            assert await api.connect()
            await api.add_sfc_exit_node("TYO", [1, 2, 3, 4, 5])
    assert posts[0]["action"] == "add" and posts[0]["hash"] == "h1"
    assert posts[0]["list"][0]["cityCode"] == "TYO"


async def test_add_refuses_unknown_or_fourth_exit_node() -> None:
    async with aiohttp.ClientSession() as session:
        api = await _api(session)
        with aioresponses() as m:
            _grant(m)
            m.get(CGI, payload=_exit_nodes_answer(), repeat=True)
            assert await api.connect()
            with pytest.raises(ValueError):
                await api.add_sfc_exit_node("XXX", [1])
            three = _exit_nodes_answer()
            three["response"] = dict(three["response"])
            three["response"]["order"] = [60000, 60001, 60002]
            three["response"]["60002"] = {"cityCode": "SFO", "name": "SFC-SFO"}
            m.get(CGI, payload=three, repeat=True)
    async with aiohttp.ClientSession() as session:
        api = await _api(session)
        with aioresponses() as m:
            _grant(m)
            m.get(CGI, payload=three, repeat=True)
            assert await api.connect()
            with pytest.raises(ValueError, match="at most 3"):
                await api.add_sfc_exit_node("TYO", [1])


async def test_remove_exit_node_drops_its_rules_first() -> None:
    posts: list = []
    cgi_posts: list = []
    state = {"client": [{"cityCode": "MIA", "mac": "02:00:00:00:00:0A"}],
             "accessPoint": [],
             "saas": [{"cityCode": "ATL", "service": "ZOOM"}, {"cityCode": "MIA", "service": "SHPT"}]}
    async with aiohttp.ClientSession() as session:
        api = await _api(session)
        with aioresponses() as m:
            _grant(m)
            m.get(CGI, payload=_exit_nodes_answer(), repeat=True)

            def cgi_post(url, **kwargs):
                cgi_posts.append(kwargs["json"])
                return CallbackResult(payload={"stat": "ok"})

            m.post(CGI, callback=cgi_post, repeat=True)
            m.get(ROUTING, callback=_routing_router(state, posts), repeat=True)
            m.post(ROUTING, callback=_routing_router(state, posts), repeat=True)
            m.post(APPLY, payload={"stat": "ok"})
            assert await api.connect()
            await api.remove_sfc_exit_node("MIA")
    assert {"action": "replace", "client": []} in posts
    assert {"action": "replace", "saas": [{"cityCode": "ATL", "service": "ZOOM", "tunnelId": 1}]} in posts
    assert cgi_posts == [{"reference": "yes", "webui": "yes", "action": "remove", "id": 60000,
                          "name": "SFC-MIA", "func": sfc.EXIT_NODE_FUNC, "hash": "h1"}]


async def test_route_a_client() -> None:
    posts: list = []
    state = {"client": [], "accessPoint": [], "saas": []}
    async with aiohttp.ClientSession() as session:
        api = await _api(session)
        with aioresponses() as m:
            _grant(m)
            m.get(ROUTING, callback=_routing_router(state, posts), repeat=True)
            m.post(ROUTING, callback=_routing_router(state, posts), repeat=True)
            m.post(APPLY, payload={"stat": "ok"})
            assert await api.connect()
            await api.set_sfc_route("client", "02:00:00:00:00:0a", "ATL")
    assert posts == [{"action": "replace", "client": [
        {"cityCode": "ATL", "mac": "02:00:00:00:00:0A", "tunnelId": 1}]}]


async def test_refused_exit_node_read_raises() -> None:
    async with aiohttp.ClientSession() as session:
        api = await _api(session)
        with aioresponses() as m:
            _grant(m)
            m.get(CGI, payload={"stat": "fail", "code": 401, "message": "Unauthorized"}, repeat=True)
            m.post(f"{BASE}/api/auth.token.grant",
                   payload={"stat": "ok", "response": {"accessToken": "t2", "expiresIn": 172800}},
                   repeat=True)
            assert await api.connect()
            with pytest.raises(Exception):
                await api.get_sfc_exit_nodes()


# --- Recorded on the router through the documented /api/ path (third capture) ---

CAPTURE = Path(__file__).parent / "fixtures" / "MAX-BR1-MINI-5GN-T-PRM_8.5.2s150-build-5332_2026-12-16b"


def _cap(name: str) -> dict:
    return json.loads((CAPTURE / f"{name}.json").read_text())


def test_recorded_api_routing_reads() -> None:
    for kind in sfc.KINDS:
        answer = _cap(f"config.speedfusionConnectProtect.{kind}")
        assert answer["stat"] == "ok" and kind in answer["response"]
        assert sfc.parse_routing(answer["response"])[kind] == {}
    services = sfc.parse_routing(_cap("config.speedfusionConnectProtect.saas")["response"])["services"]
    assert services["ZOOM"] == "Zoom" and len(services) == 23


def test_recorded_no_exit_nodes() -> None:
    nodes = sfc.parse_exit_nodes(_cap("cgi.config.speedfusionConnectProtect.profile"))
    assert nodes["configured"] == {} and len(nodes["available"]) == 41
    assert nodes["hash"] == "REDACTED"
    assert sfc.options(nodes["configured"]) == ["Off"]


# --- Relay mode (tests/fixtures/webui/sfc-relay, sfc-relay-access) -----------

RELAY = Path(__file__).parent / "fixtures" / "webui" / "sfc-relay"
ACCESS = Path(__file__).parent / "fixtures" / "webui" / "sfc-relay-access"


def rcall(folder: Path, n: int) -> dict:
    return json.loads(next(folder.glob(f"{n:02d}_*.json")).read_text())


def test_relay_off_and_on_reads() -> None:
    off = sfc.parse_relay(rcall(RELAY, 5)["response"])
    assert off["node"] is None and len(off["available"]) == 18
    assert off["available"]["DFW"] == "Dallas (DFW)" and "auto" not in off["available"]
    on = sfc.parse_relay(rcall(RELAY, 15)["response"])
    assert on["node"] == {"code": "DFW", "id": 60000, "name": "SFC-RELAY-SERVER-DFW",
                          "label": "Dallas (DFW)"}
    assert "shareCode" not in json.dumps(on)  # the secret never leaves the parser


def test_relay_bodies_match_the_web_admin() -> None:
    assert sfc.relay_add_body("DFW", [1, 2, 3, 4, 5], "REDACTED") == rcall(RELAY, 15)["body"]
    node = {"id": 60000, "name": "SFC-RELAY-SERVER-DFW"}
    assert sfc.relay_remove_body(node, "REDACTED") == rcall(RELAY, 18)["body"]


def test_relay_access_reads_and_bodies() -> None:
    default = sfc.parse_relay_access(rcall(RELAY, 4)["response"])
    assert default["network"] == sfc.NETWORK_ALL and default["device"] == sfc.DEVICE_ALL
    assert default["devices"] == []

    listed = sfc.parse_relay_access(rcall(ACCESS, 3)["response"])
    assert listed["network"] == sfc.NETWORK_PROTECT and listed["device"] == sfc.DEVICE_LIST
    assert listed["devices"] == [{"serial": "serialnumber-1", "note": "test"}]

    # Protect private, allow all: what the web admin sent first (sfc-relay #7).
    assert sfc.relay_access_body(sfc.NETWORK_PROTECT, sfc.DEVICE_ALL, [], "REDACTED") == \
        rcall(RELAY, 7)["body"]
    # Allowed list with one device (sfc-relay-access #3; serial is a placeholder there).
    built = sfc.relay_access_body(sfc.NETWORK_PROTECT, sfc.DEVICE_LIST,
                                  [{"serial": "1111-2222-3333", "note": "test"}], "REDACTED")
    sent = rcall(ACCESS, 3)["body"]
    assert {**built, "deviceList": None} == {**sent, "deviceList": None}
    assert built["deviceList"] == [{"allow": True, "note": "test", "serialNumber": "1111-2222-3333"}]
    # All networks: no networkAccess at all, as the router reports it.
    assert "networkAccess" not in sfc.relay_access_body(sfc.NETWORK_ALL, sfc.DEVICE_ALL, [], "h")


def test_serials() -> None:
    assert sfc.normalize_serial(" abcd-1234-ef56 ") == "ABCD-1234-EF56"
    for bad in ("1234", "ABCD-1234-EF5", "ABCD_1234_EF56", ""):
        with pytest.raises(ValueError):
            sfc.normalize_serial(bad)


def test_incoming_devices() -> None:
    assert sfc.parse_incoming(rcall(RELAY, 6)["response"]) == []  # none connected
    assert sfc.parse_incoming({"stat": "ok", "response": [{"name": "Home"}]}) == [{"name": "Home"}]
    assert sfc.parse_incoming({"stat": "ok", "response": {"order": [1], "1": {"name": "x"}}}) == [{"name": "x"}]


def _relay_answer(node_code: str | None) -> dict:
    answer = json.loads(json.dumps(rcall(RELAY, 15 if node_code else 5)["response"]))
    answer["hash"] = "h1"
    if node_code and node_code != "DFW":
        answer["response"]["60000"]["cityCode"] = node_code
        answer["response"]["60000"]["name"] = f"SFC-RELAY-SERVER-{node_code}"
    return answer


async def _relay_run(start: str | None, target: str | None) -> list:
    posts: list = []
    async with aiohttp.ClientSession() as session:
        api = await _api(session)
        with aioresponses() as m:
            _grant(m)
            m.get(CGI, payload=_relay_answer(start), repeat=True)

            def cgi_post(url, **kwargs):
                posts.append(kwargs["json"])
                return CallbackResult(payload={"stat": "ok", "hash": "h2"})

            m.post(CGI, callback=cgi_post, repeat=True)
            m.post(APPLY, payload={"stat": "ok"}, repeat=True)
            assert await api.connect()
            await api.set_sfc_relay(target, [1, 2, 3, 4, 5])
    return posts


async def test_relay_on() -> None:
    posts = await _relay_run(None, "TYO")
    assert [p["action"] for p in posts] == ["add"]
    assert posts[0]["list"][0]["cityCode"] == "TYO" and posts[0]["hash"] == "h1"


async def test_relay_move_removes_then_adds_with_the_new_hash() -> None:
    posts = await _relay_run("DFW", "TYO")
    assert [p["action"] for p in posts] == ["remove", "add"]
    assert posts[1]["hash"] == "h2"


async def test_relay_off_and_unchanged() -> None:
    assert [p["action"] for p in await _relay_run("DFW", None)] == ["remove"]
    assert await _relay_run("DFW", "DFW") == []
    with pytest.raises(ValueError):
        await _relay_run(None, "ATL")  # Atlanta offers no relay


async def test_relay_access_keeps_what_is_not_changed() -> None:
    posts: list = []
    current = json.loads(json.dumps(rcall(ACCESS, 3)["response"]))
    current["hash"] = "h1"
    async with aiohttp.ClientSession() as session:
        api = await _api(session)
        with aioresponses() as m:
            _grant(m)
            m.get(CGI, payload=current, repeat=True)

            def cgi_post(url, **kwargs):
                posts.append(kwargs["json"])
                return CallbackResult(payload={"stat": "ok"})

            m.post(CGI, callback=cgi_post, repeat=True)
            m.post(APPLY, payload={"stat": "ok"}, repeat=True)
            assert await api.connect()
            await api.set_sfc_relay_access(network=sfc.NETWORK_ALL)
    body = posts[0]
    assert "networkAccess" not in body and body["deviceAccess"] == "white"
    assert body["deviceList"][0]["note"] == "test" and body["hash"] == "h1"


def test_location_lists_are_alphabetical_with_automatic_first() -> None:
    nodes = sfc.parse_exit_nodes(call(12)["response"] | {"stat": "ok"})
    ordered = sfc.sorted_labels(nodes["available"].values())
    assert ordered[0] == "Automatic"
    assert ordered[1:] == sorted(ordered[1:], key=str.casefold)
    assert ordered[1:4] == ["Amsterdam (AMS)", "Ashburn (IAD)", "Atlanta (ATL)"]
    relay = sfc.parse_relay(rcall(RELAY, 5)["response"])
    relay_order = sfc.sorted_labels(relay["available"].values())
    assert relay_order == sorted(relay_order, key=str.casefold) and "Automatic" not in relay_order


def test_active_exit_nodes_summary() -> None:
    nodes = sfc.parse_exit_nodes(call(12)["response"] | {"stat": "ok"})  # MIA, ATL
    status = {"sfc_ATL": {"status": "connected", "connected": True},
              "sfc_MIA": {"status": "tunnel", "connected": False}}
    state, attrs = sfc.active_summary(nodes, None, status)
    assert state == "Atlanta (ATL), Miami (MIA)"
    assert attrs["exit_nodes"] == [
        {"code": "ATL", "label": "Atlanta (ATL)", "status": "connected", "connected": True},
        {"code": "MIA", "label": "Miami (MIA)", "status": "tunnel", "connected": False}]
    assert attrs["count"] == 2 and attrs["max"] == 3 and attrs["relay"] is None

    relay = sfc.parse_relay(rcall(RELAY, 15)["response"])
    state, attrs = sfc.active_summary({"configured": {}}, relay, {"sfc_relay": {"status": "connected"}})
    assert state == "None"
    assert attrs["relay"] == "Dallas (DFW)" and attrs["relay_status"] == "connected"


# --- Configure > SpeedFusion Connect planning ---------------------------------

def test_ssid_names_from_capture() -> None:
    answer = _cap("config.ssid.profile")
    assert sfc.ssid_names(answer["response"]) == ["ssid-2"]


def test_routing_from_selection_and_conflicts() -> None:
    lists, conflicts = sfc.routing_from_selection({
        "ATL": {"apps": ["ZOOM"], "clients": ["02:00:00:00:00:0a"], "wifi": {"Van-ATL": "Van"}},
        "MIA": {"apps": ["SHPT"], "clients": [], "wifi": {}},
    })
    assert conflicts == []
    assert lists["saas"] == [{"cityCode": "ATL", "service": "ZOOM", "tunnelId": 1},
                             {"cityCode": "MIA", "service": "SHPT", "tunnelId": 1}]
    assert lists["client"] == [{"cityCode": "ATL", "mac": "02:00:00:00:00:0A", "tunnelId": 1}]
    assert lists["accessPoint"] == [{"cityCode": "ATL", "referenceSsid": "Van", "ssid": "Van-ATL", "tunnelId": 1}]
    _, conflicts = sfc.routing_from_selection({"ATL": {"apps": ["ZOOM"]}, "MIA": {"apps": ["ZOOM"]}})
    assert conflicts == ["ZOOM: ATL, MIA"]


def test_only_changed_lists_are_sent() -> None:
    current = sfc.lists_from_routing(sfc.parse_routing(call(31)["response"]["response"]) | {
        "client": {}, "accessPoint": {}})
    same, _ = sfc.routing_from_selection({"ATL": {"apps": ["ZOOM"]}, "MIA": {"apps": ["SHPT"]}})
    assert sfc.changed_lists(current, same) == {}
    moved, _ = sfc.routing_from_selection({"ATL": {"apps": ["ZOOM", "SHPT"]}})
    assert list(sfc.changed_lists(current, moved)) == ["saas"]


def test_serial_lines() -> None:
    devices = sfc.parse_serial_lines("1111-2222-3333 Home BR1\n\n abcd-eeee-ffff\n")
    assert devices == [{"serial": "1111-2222-3333", "note": "Home BR1"},
                       {"serial": "ABCD-EEEE-FFFF", "note": ""}]
    assert sfc.format_serial_lines(devices) == "1111-2222-3333 Home BR1\nABCD-EEEE-FFFF"
    with pytest.raises(ValueError):
        sfc.parse_serial_lines("not-a-serial")


async def test_apply_plan_order_and_minimal_writes() -> None:
    """Remove MIA (and its rules), add TYO, route Zoom to TYO; relay untouched."""
    cgi_posts: list = []
    api_posts: list = []
    state = {"client": [], "accessPoint": [],
             "saas": [{"cityCode": "MIA", "service": "SHPT"}]}
    async with aiohttp.ClientSession() as session:
        api = await _api(session)
        with aioresponses() as m:
            _grant(m)
            m.get(CGI, payload=_exit_nodes_answer(), repeat=True)  # MIA + ATL

            def cgi_post(url, **kwargs):
                cgi_posts.append(kwargs["json"])
                return CallbackResult(payload={"stat": "ok", "hash": "h2"})

            m.post(CGI, callback=cgi_post, repeat=True)
            m.get(ROUTING, callback=_routing_router(state, api_posts), repeat=True)
            m.post(ROUTING, callback=_routing_router(state, api_posts), repeat=True)
            m.post(APPLY, payload={"stat": "ok"}, repeat=True)
            assert await api.connect()
            lists, _ = sfc.routing_from_selection({"ATL": {}, "TYO": {"apps": ["ZOOM"]}})
            await api.apply_sfc_plan({"exit_nodes": ["ATL", "TYO"], "routing": lists}, [1, 2])
    assert [(p["action"], p.get("name") or p["list"][0]["cityCode"]) for p in cgi_posts] == [
        ("remove", "SFC-MIA"), ("add", "TYO")]
    assert {"action": "replace", "saas": []} in api_posts  # MIA's SharePoint rule dropped
    assert {"action": "replace", "saas": [{"cityCode": "TYO", "service": "ZOOM", "tunnelId": 1}]} in api_posts


# --- SpeedFusion Connect device: select choices --------------------------------

def test_pick_options_and_keys() -> None:
    items = {"MIA": "Miami (MIA)", "ATL": "Atlanta (ATL)", "auto": "Automatic"}
    assert sfc.pick_options(items) == ["None", "Automatic", "Atlanta (ATL)", "Miami (MIA)"]
    assert sfc.pick_options({}) == ["None"]
    assert sfc.key_for("Atlanta (ATL)", items) == "ATL"
    assert sfc.key_for("None", items) is None
    assert sfc.pick_options(items, sfc.BLANK)[0] == ""
    assert sfc.key_for("", items, sfc.BLANK) is None
    with pytest.raises(ValueError):
        sfc.key_for("Tokyo (TYO)", items)


def test_routed_and_unrouted_choices() -> None:
    configured = {"ATL": {"label": "Atlanta (ATL)"}, "MIA": {"label": "Miami (MIA)"}}
    routing = {"client": {"02:00:00:00:00:0A": "ATL"},
               "saas": {"ZOOM": "MIA"},
               "accessPoint": {"Van-ATL": {"code": "ATL", "reference": "Van"}}}
    clients = {"02:00:00:00:00:0A": "laptop (192.168.50.10, 02:00:00:00:00:0A)",
               "02:00:00:00:00:0B": "phone (192.168.50.11, 02:00:00:00:00:0B)"}
    assert sfc.unrouted("client", routing, clients) == {"02:00:00:00:00:0B": clients["02:00:00:00:00:0B"]}
    assert sfc.routed("client", routing, clients, configured) == {
        "02:00:00:00:00:0A": "laptop (192.168.50.10, 02:00:00:00:00:0A) → Atlanta (ATL)"}
    assert sfc.routed("saas", routing, {"ZOOM": "Zoom"}, configured) == {"ZOOM": "Zoom → Miami (MIA)"}
    assert sfc.routed_list("accessPoint", routing, {"Van-ATL": "Van-ATL"}, configured) == [
        {"name": "Van-ATL", "exit_node": "Atlanta (ATL)", "copy_of": "Van"}]
    # A client the router no longer lists still shows, by MAC.
    gone = {"client": {"02:00:00:00:00:0C": "ATL"}}
    assert sfc.routed("client", gone, clients, configured) == {
        "02:00:00:00:00:0C": "02:00:00:00:00:0C → Atlanta (ATL)"}


def test_through_and_names_state() -> None:
    routing = {"client": {"02:00:00:00:00:0A": "ATL", "02:00:00:00:00:0B": "MIA"},
               "saas": {"ZOOM": "ATL", "SHPT": "ATL"},
               "accessPoint": {"Van-ATL": {"code": "ATL", "reference": "Van"}}}
    assert sfc.through("client", routing, "ATL") == ["02:00:00:00:00:0A"]
    assert sorted(sfc.through("saas", routing, "ATL")) == ["SHPT", "ZOOM"]
    assert sfc.through("accessPoint", routing, "MIA") == []
    assert sfc.names_state(["Zoom", "SharePoint and OneDrive"]) == "SharePoint and OneDrive, Zoom"
    assert sfc.names_state([]) == "None"
    long = sfc.names_state([f"client-{i:03d}" for i in range(100)])
    assert len(long) <= 255 and long.endswith("…")



# --- exit nodes with several tunnels (2026-12-17) ------------------------------

TUNNELS = FIXTURES / "MAX-BR1-MINI-5GN-T-PRM_8.5.2s150-build-5332_2026-12-17"
TUNNEL_EDIT = FIXTURES / "webui" / "sfc-tunnel-edit"
TUNNEL_ADD_REMOVE = FIXTURES / "webui" / "sfc-tunnel-add-remove"


def _webui(folder, number: int) -> dict:
    return json.loads(next(folder.glob(f"{number:02d}_*.json")).read_text(encoding="utf-8"))


def test_exit_node_is_tunnel_one() -> None:
    answer = json.loads((TUNNELS / "cgi.config.speedfusionConnectProtect.profile.json").read_text())
    nodes = sfc.parse_exit_nodes(answer)["configured"]
    assert list(nodes) == ["ATL", "NYC"]
    atl = nodes["ATL"]
    # tunnel 1 (60000), not the last ATL entry (tunnel 2, 60002): removing it removes both
    assert atl["id"] == 60000 and atl["enable"] is True
    assert [(t["id"], t["profile_id"], t["name"]) for t in atl["tunnels"]] == [
        (1, 60000, ""), (2, 60002, "tester")]
    assert atl["tunnels"][1]["wan"] == {"1": 3, "2": 2, "3": 1, "4": 1, "5": 1}
    assert len(nodes["NYC"]["tunnels"]) == 1


def test_tunnel_wan_off_reads_as_none() -> None:
    saved = _webui(TUNNEL_EDIT, 5)
    sent = {t["id"]: t["wan"]["5"]["priority"] for t in saved["body"]["list"]}
    assert sent == {60000: "1", 60002: "0"}  # OFF is sent as "0"
    nodes = sfc.parse_exit_nodes(saved["response"] | {"stat": "ok"})["configured"]
    assert nodes["ATL"]["tunnels"][1]["wan"]["5"] is None  # and read back as null


def test_removing_tunnel_one_removes_the_node() -> None:
    remove = _webui(TUNNEL_ADD_REMOVE, 18)["body"]
    assert remove["action"] == "remove" and remove["id"] == 60003
    before = sfc.parse_exit_nodes(_webui(TUNNEL_ADD_REMOVE, 17)["response"] | {"stat": "ok"})
    mia = before["configured"]["MIA"]
    assert [t["profile_id"] for t in mia["tunnels"]] == [60003, 60004]
    assert sfc.remove_body(mia, "h") | {"hash": "REDACTED"} == remove
    after = sfc.parse_exit_nodes(_webui(TUNNEL_ADD_REMOVE, 19)["response"] | {"stat": "ok"})
    assert "MIA" not in after["configured"]


def test_rules_keep_their_tunnel() -> None:
    routing = sfc.parse_routing({"client": [
        {"cityCode": "ATL", "mac": "aa:aa:aa:aa:aa:01", "tunnelId": 2},
        {"cityCode": "ATL", "mac": "AA:AA:AA:AA:AA:02", "tunnelId": 1}]})
    out = sfc.routing_list("client", routing, "AA:AA:AA:AA:AA:03", "NYC")
    assert {e["mac"]: e["tunnelId"] for e in out} == {
        "AA:AA:AA:AA:AA:01": 2, "AA:AA:AA:AA:AA:02": 1, "AA:AA:AA:AA:AA:03": 1}
    moved = sfc.routing_list("client", routing, "AA:AA:AA:AA:AA:01", "NYC")
    assert {e["mac"]: e["tunnelId"] for e in moved}["AA:AA:AA:AA:AA:01"] == 1
