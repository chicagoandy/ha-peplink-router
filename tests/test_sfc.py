"""SpeedFusion Connect exit nodes and routing, against the web-admin recording
(tests/fixtures/webui/sfc-recording, BR1 Mini 5G, fw 8.5.2)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import aiohttp
import pytest
from aioresponses import CallbackResult, aioresponses

from test_api import BASE, HOST
from peplink_api import PeplinkAPI, PeplinkCommandError
import sfc

REC = Path(__file__).parent / "fixtures" / "webui" / "sfc-recording"


def call(n: int) -> dict:
    return json.loads(next(REC.glob(f"{n:02d}_*.json")).read_text())


# --- parsing ---------------------------------------------------------------

def test_exit_nodes_from_the_web_admin_read() -> None:
    nodes = sfc.parse_exit_nodes(call(12)["response"] | {"stat": "ok"})
    assert list(nodes["configured"]) == ["MIA", "ATL"]
    assert nodes["configured"]["ATL"] == {"id": 60001, "name": "SFC-ATL", "enable": True,
                                          "label": "Atlanta (ATL)"}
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
    assert sfc.options(configured) == ["Off", "Miami (MIA)", "Atlanta (ATL)"]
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
