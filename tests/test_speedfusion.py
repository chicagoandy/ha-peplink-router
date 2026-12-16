"""SpeedFusion status parsing (status.pepvpn, shaped as in Peplink's 8.6.0 API docs).

No recording from a real router yet: replace SAMPLE with a capture
(tests/capture_fixtures.py writes status.pepvpn.json) when one exists.
"""

from __future__ import annotations

import re

import aiohttp
from aioresponses import aioresponses

from test_api import BASE, HOST
from peplink_api import SPEEDFUSION_QUERY, PeplinkAPI
from speedfusion import STATUSES, parse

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
