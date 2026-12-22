"""Shared fixtures: a recorded router, answering through Home Assistant's HTTP mock."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from homeassistant.const import CONF_HOST, CONF_VERIFY_SSL
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.peplink_router.const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_POLL_FREQUENCY,
    DOMAIN,
)

FIXTURES = (
    Path(__file__).parent.parent
    / "tests" / "fixtures" / "MAX-BR1-MINI-5GN-T-PRM_8.5.2s150-build-5332"
)
HOST = "192.168.50.1"
MAC = "00:11:6e:00:00:01"  # a Peplink prefix
SERIAL = "SERIALNUMBER-1"  # as anonymised in the fixtures; stored in capitals
OK = {"stat": "ok"}


def load(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text())


class Router:
    """The recorded router. Call answer() to change one reply."""

    def __init__(self, mocker: AiohttpClientMocker, host: str = HOST) -> None:
        self._mocker = mocker
        self.host = host
        self._replies: dict[tuple[str, str], dict[str, Any]] = {
            ("post", "/api/auth.token.grant"): {
                "json": {**OK, "response": {"accessToken": "tok", "expiresIn": 172800}}
            },
            ("post", "/api/login"): {
                "json": OK, "headers": {"Set-Cookie": "bauth=c; Path=/api"}
            },
            ("post", "/api/logout"): {"json": OK},
            ("get", "/api/status"): {"json": OK},
            ("get", "/api/auth.client"): {"json": {**OK, "response": []}},
            ("post", "/api/auth.client"): {
                "json": {**OK, "response": {"clientId": "new-id", "clientSecret": "new-secret"}}
            },
            ("get", "/api/status.wan"): {"json": load("status.wan.connection")},
            ("get", "/api/status.wan.connection"): {"json": load("status.wan.connection")},
            ("get", "/api/status.wan.connection.allowance"): {
                "json": load("status.wan.connection.allowance")
            },
            ("get", "/api/status.client"): {"json": load("status.client")},
            ("get", "/api/info.location"): {"json": load("info.location")},
            ("get", "/api/info.firmware"): {"json": load("info.firmware")},
            ("get", "/api/config.wan.connection"): {"json": load("config.wan.connection")},
            ("post", "/api/status.cellularModule.temperature"): {
                "json": {**OK, "response": {"temperature": 42}}
            },
            ("get", "cgi:status.system.info"): {"json": load("cgi.status.system.info")},
            ("get", "cgi:status.traffic"): {"json": load("cgi.status.traffic")},
        }
        self._register()

    def _register(self) -> None:
        self._mocker.clear_requests()
        base = re.escape(f"https://{self.host}")
        for (method, path), reply in self._replies.items():
            if path.startswith("cgi:"):
                func = re.escape(path.removeprefix("cgi:"))
                pattern = rf"^{base}/cgi-bin/MANGA/api\.cgi\?(.*&)?func={func}(&.*)?$"
            else:
                pattern = rf"^{base}{re.escape(path)}(\?.*)?$"
            self._mocker.request(method, re.compile(pattern), **reply)

    def answer(self, method: str, path: str, **reply: Any) -> None:
        """Replace one reply (json=, status=, exc=, ...). Clears the call log."""
        assert (method, path) in self._replies, f"unknown request {method} {path}"
        self._replies[method, path] = reply
        self._register()

    def called(self, method: str, path: str) -> bool:
        return any(
            call[0].lower() == method and call[1].path == path
            for call in self._mocker.mock_calls
        )


@pytest.fixture
def router(aioclient_mock: AiohttpClientMocker) -> Router:
    return Router(aioclient_mock)


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """A set-up entry, as the config flow stores it."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="MAX-BR1-3499",
        unique_id=SERIAL,
        data={
            CONF_HOST: HOST,
            CONF_VERIFY_SSL: False,
            CONF_POLL_FREQUENCY: 5,
            CONF_CLIENT_ID: "cid",
            CONF_CLIENT_SECRET: "secret",
        },
    )
