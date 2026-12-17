"""SpeedFusion status parsing (status.pepvpn).

SAMPLE is shaped as in Peplink's 8.6.0 API docs (site-to-site profiles with
several peers); the recorded tests at the end use a BR1 Mini 5G with
SpeedFusion Connect turned on.
"""

from __future__ import annotations

import re

import aiohttp
from aioresponses import aioresponses

from test_api import BASE, HOST
from peplink_api import SPEEDFUSION_QUERY, PeplinkAPI
from speedfusion import STATUSES, parse, profile_key

SAMPLE = {
    "profile": {
        "order": [1, 2],
        "siteId": "site-a",
        "1": {"name": "HQ", "master": True, "status": "CONNECTED", "type": "l3",
              "peerCount": 1, "userCount": 0, "conflictCount": 0, "userShared": False},
        "2": {"name": "Backup", "master": True, "status": "TUNNEL", "type": "l3",
              "peerCount": 1},
    },
    "peer": [
        {"serialNumber": "1111-2222-3333", "status": "CONNECTED", "name": "HQ Balance",
         "profileId": 1, "secure": True, "type": "l3", "peerId": "1-1",
         "route": ["10.0.0.0/24"]},
        {"serialNumber": "4444-5555-6666", "status": "TUNNEL", "name": "DC",
         "profileId": 2, "secure": True, "type": "l3", "peerId": "2-1"},
        {"name": "orphan", "status": "CONNECTED", "profileId": 9},
    ],
}


def test_profiles_and_peers() -> None:
    profiles = parse(SAMPLE)
    assert list(profiles) == ["1", "2"]
    hq = profiles["1"]
    assert hq["name"] == "HQ" and hq["status"] == "connected" and hq["connected"] is True
    assert hq["peer_count"] == 1 and hq["connected_peers"] == 1
    assert hq["peers"] == [{"name": "HQ Balance", "status": "connected",
                            "connected": True, "secure": True, "type": "l3"}]
    backup = profiles["2"]
    assert backup["status"] == "tunnel" and backup["connected"] is False
    assert backup["connected_peers"] == 0


def test_peer_details_that_identify_sites_stay_out() -> None:
    text = str(parse(SAMPLE))
    for value in ("1111-2222-3333", "10.0.0.0/24", "1-1", "orphan"):
        assert value not in text


def test_unknown_or_missing_status() -> None:
    profiles = parse({"profile": {"order": [3], "3": {"name": "X", "status": "WEIRD"}}})
    assert profiles["3"]["status"] is None and profiles["3"]["connected"] is None
    assert profiles["3"]["peer_count"] == 0


def test_lite_answer_without_status() -> None:
    profiles = parse({"profile": {"order": [1], "1": {"name": "HQ", "master": True}}})
    assert profiles["1"]["status"] is None


def test_nothing_usable() -> None:
    for bad in (None, [], {}, {"profile": []}, {"profile": {"order": [1], "1": "x"}}):
        assert parse(bad) == {}


def test_statuses_cover_peplinks_list() -> None:
    assert set(STATUSES) == {"start", "authen", "tunnel", "route", "conflict", "connected"}


async def test_api_asks_for_profiles_and_peers() -> None:
    seen: list[str] = []
    async with aiohttp.ClientSession() as session:
        api = PeplinkAPI(host=HOST, session=session, verify_ssl=False,
                         client_id="cid", client_secret="secret")
        with aioresponses() as m:
            m.post(f"{BASE}/api/auth.token.grant",
                   payload={"stat": "ok", "response": {"accessToken": "t", "expiresIn": 172800}})

            def answer(url, **kwargs):
                seen.append(str(url))
                from aioresponses import CallbackResult
                return CallbackResult(payload={"stat": "ok", "response": SAMPLE})

            m.get(re.compile(rf"^{re.escape(BASE)}/api/status\.pepvpn\?.*$"), callback=answer)
            assert await api.connect()
            raw = await api.get_speedfusion_status()
    assert "infoType=profile" in seen[0] and "peer" in seen[0]
    assert SPEEDFUSION_QUERY.startswith("status.pepvpn?")
    assert parse(raw)["1"]["connected"] is True


# --- Recorded on the BR1 Mini 5G with SpeedFusion Connect on (2026-12-16) ---

from test_api import FIXTURES, load  # noqa: E402

CAPTURE = FIXTURES / "MAX-BR1-MINI-5GN-T-PRM_8.5.2s150-build-5332_2026-12-16"


def test_recorded_speedfusion_connect() -> None:
    profiles = parse(load(CAPTURE, "status.pepvpn")["response"])
    assert list(profiles) == ["sfc_ATL"]  # keyed by city: SFC profile IDs move
    sfc = profiles["sfc_ATL"]
    assert sfc["city_code"] == "ATL"
    assert sfc["name"] == "SFC-ATL"
    assert sfc["status"] == "connected" and sfc["connected"] is True
    assert sfc["type"] == "SFC Client"  # not in the documented l3/l2/nats/natc list
    assert sfc["peer_count"] == 1 and sfc["connected_peers"] == 1
    assert sfc["peers"] == [{"name": "SFC-ATL-023", "status": "connected",
                             "connected": True, "type": "SFC Client"}]


def test_recorded_peer_identity_stays_out() -> None:
    text = str(parse(load(CAPTURE, "status.pepvpn")["response"]))
    for key in ("serialnumber", "username", "peerId", "bandwidthLimit", "60000-1"):
        assert key not in text


def test_recorded_lite_answer_still_has_status() -> None:
    profiles = parse(load(CAPTURE, "status.pepvpn.lite")["response"])
    assert profiles["sfc_ATL"]["status"] == "connected"
    assert profiles["sfc_ATL"]["peers"] == []  # lite peers lack profileId


def test_sfc_keys_survive_id_changes() -> None:
    """The router renumbered SFC-ATL from 60000 to 60001 when Miami was added."""
    before = parse({"profile": {"order": [60000], "60000": {"name": "SFC-ATL", "status": "CONNECTED"}}})
    after = parse({"profile": {"order": [60000, 60001],
                               "60000": {"name": "SFC-MIA", "status": "TUNNEL"},
                               "60001": {"name": "SFC-ATL", "status": "CONNECTED"}},
                   "peer": [{"name": "SFC-ATL-023", "profileId": 60001, "status": "CONNECTED"}]})
    assert list(before) == ["sfc_ATL"] and list(after) == ["sfc_MIA", "sfc_ATL"]
    assert after["sfc_ATL"]["connected"] is True and after["sfc_MIA"]["connected"] is False
    assert after["sfc_ATL"]["peers"][0]["name"] == "SFC-ATL-023"
    assert after["sfc_MIA"]["peers"] == []
    # Site-to-site profiles keep their ID as key.
    assert profile_key("3", "HQ") == "3" and profile_key("7", "SFC-Office") == "7"


def test_relay_profile_has_a_stable_key() -> None:
    profiles = parse({"profile": {"order": [60000], "60000": {
        "name": "SFC-RELAY-SERVER-DFW", "status": "CONNECTED", "type": "SFC Relay"}}})
    assert list(profiles) == ["sfc_relay"]
    assert profiles["sfc_relay"]["city_code"] is None
    assert profile_key("1", "SFC-RELAY-SERVER-TYO") == "sfc_relay"



def test_tunnel_names_key_to_the_exit_node() -> None:
    assert profile_key("60000", "SFC-ATL (1)") == "sfc_ATL"
    assert profile_key("60002", "SFC-ATL (2 - tester)") == "sfc_ATL_2"
    assert profile_key("60001", "SFC-NYC") == "sfc_NYC"
    assert profile_key("3", "Office (2)") == "3"


def test_recorded_two_tunnels() -> None:
    capture = FIXTURES / "MAX-BR1-MINI-5GN-T-PRM_8.5.2s150-build-5332_2026-12-17"
    result = parse(load(capture, "status.pepvpn")["response"])
    assert sorted(result) == ["sfc_ATL", "sfc_ATL_2", "sfc_NYC"]  # nothing for the router page
    assert result["sfc_ATL"]["name"] == "SFC-ATL (1)" and result["sfc_ATL"]["connected"] is True
    assert (result["sfc_ATL_2"]["city_code"], result["sfc_ATL_2"]["tunnel"]) == ("ATL", 2)
