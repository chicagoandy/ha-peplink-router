"""Secrets in router responses must never reach the log, even at debug level."""

from __future__ import annotations

import logging
import re

import aiohttp
import pytest
from aioresponses import aioresponses

from test_api import BASE, HOST
from peplink_api import PeplinkAPI, redact_response

CLIENT_SECRET = "s3cr3t-client-value"
WIFI_KEY = "MyWiFiPassphrase123"
TOKEN = "tok-redact"


def any_query(path: str) -> re.Pattern:
    return re.compile(rf"^{re.escape(BASE + path)}(\?.*)?$")


def test_mask_secrets_masks_nested_values_and_keeps_the_rest() -> None:
    original = {
        "stat": "ok",
        "response": [
            {"name": "Home Assistant", "clientId": "cid", "clientSecret": CLIENT_SECRET},
            {"ssid": "Van", "security": {"policy": {"type": "wpa2", "detail": {"Key": WIFI_KEY}}}},
            {"accessToken": TOKEN, "expiresIn": 172800},
        ],
    }
    masked = redact_response(original)

    assert CLIENT_SECRET not in str(masked)
    assert WIFI_KEY not in str(masked)
    assert TOKEN not in str(masked)
    # Everything that is not a secret is still there for debugging.
    assert masked["response"][0]["clientId"] == "cid"
    assert masked["response"][1]["ssid"] == "Van"
    assert masked["response"][2]["expiresIn"] == 172800
    # The caller's data is untouched.
    assert original["response"][0]["clientSecret"] == CLIENT_SECRET


def test_mask_secrets_leaves_empty_values_and_scalars_alone() -> None:
    assert redact_response({"key": ""}) == {"key": ""}
    assert redact_response({"password": None}) == {"password": None}
    assert redact_response("plain") == "plain"
    assert redact_response(5) == 5


async def test_api_client_secrets_are_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="peplink_api")
    async with aiohttp.ClientSession() as session:
        admin = PeplinkAPI(host=HOST, username="admin", password="pw", session=session, verify_ssl=False)
        with aioresponses() as m:
            m.post(f"{BASE}/api/login", payload={"stat": "ok"},
                   headers={"Set-Cookie": "bauth=c; Path=/api"})
            m.get(f"{BASE}/api/status", payload={"stat": "ok"})
            m.get(any_query("/api/auth.client"),
                  payload={"stat": "ok", "response": [
                      {"clientId": "cid", "clientSecret": CLIENT_SECRET,
                       "name": "Home Assistant", "scope": "api"}]})
            assert await admin.connect()
            clients = await admin.list_api_clients()

    # The caller still gets the real secret; only the log is masked.
    assert CLIENT_SECRET in str(clients)
    assert CLIENT_SECRET not in caplog.text
    assert "Home Assistant" in caplog.text


async def test_wifi_passphrases_are_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="peplink_api")
    async with aiohttp.ClientSession() as session:
        api = PeplinkAPI(host=HOST, session=session, verify_ssl=False,
                         client_id="cid", client_secret=CLIENT_SECRET)
        with aioresponses() as m:
            m.post(f"{BASE}/api/auth.token.grant",
                   payload={"stat": "ok", "response": {"accessToken": TOKEN, "expiresIn": 172800}})
            m.get(any_query("/api/config.ssid.profile"),
                  payload={"stat": "ok", "response": {"1": {
                      "name": "Van", "security": {"policy": {"type": "wpa2",
                                                             "detail": {"key": WIFI_KEY}}}}}})
            assert await api.connect()
            await api._make_api_request("config.ssid.profile", public_api=True)

    assert WIFI_KEY not in caplog.text
    assert CLIENT_SECRET not in caplog.text
    assert TOKEN not in caplog.text
