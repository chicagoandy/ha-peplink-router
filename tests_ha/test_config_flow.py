"""Adding a router, discovery, signing in again and options."""

from __future__ import annotations

from typing import Any

import aiohttp
import pytest
from homeassistant.config_entries import SOURCE_DHCP, SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from pytest_homeassistant.common import MockConfigEntry

from custom_components.peplink_router.const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_NAME,
    CONF_CLIENT_SECRET,
    CONF_MAC,
    CONF_POLL_FREQUENCY,
    CONF_TRACKED_CLIENTS,
    DOMAIN,
    SECTION_ADVANCED,
)

from .conftest import HOST, MAC, SERIAL, Router

REJECTED = {"stat": "fail", "code": 401, "message": "Invalid"}
LOGIN = {CONF_USERNAME: "admin", CONF_PASSWORD: "pw", SECTION_ADVANCED: {}}
FORM = {CONF_HOST: HOST, **LOGIN}


async def start(hass: HomeAssistant, source: str = SOURCE_USER, data: Any = None):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": source}, data=data
    )


async def submit(hass: HomeAssistant, result, user_input: dict[str, Any]):
    result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input)
    await hass.async_block_till_done()
    return result


def seen(ip: str, mac: str = MAC) -> DhcpServiceInfo:
    return DhcpServiceInfo(ip=ip, hostname="max-br1-3499", macaddress=mac.replace(":", ""))


async def test_add_router(hass: HomeAssistant, router: Router) -> None:
    """The admin login creates an API client and is not stored."""
    result = await start(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {}

    result = await submit(hass, result, {**FORM, CONF_HOST: f"https://{HOST}/"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "MAX-BR1-3499"
    assert result["result"].unique_id == SERIAL
    assert result["data"] == {
        CONF_HOST: HOST,
        CONF_VERIFY_SSL: False,
        CONF_POLL_FREQUENCY: 5,
        CONF_CLIENT_ID: "new-id",
        CONF_CLIENT_SECRET: "new-secret",
        CONF_CLIENT_NAME: "Home Assistant",
    }


async def test_add_router_with_client_credentials(hass: HomeAssistant, router: Router) -> None:
    """A client ID and secret under Advanced need no admin login."""
    result = await submit(hass, await start(hass), {
        CONF_HOST: HOST,
        SECTION_ADVANCED: {CONF_CLIENT_ID: "mine", CONF_CLIENT_SECRET: "s"},
    })
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_CLIENT_ID] == "mine"
    assert not router.called("post", "/api/login")


@pytest.mark.parametrize(("request_", "reply", "error"), [
    (("post", "/api/login"), {"json": REJECTED}, "invalid_auth"),
    (("post", "/api/login"), {"exc": aiohttp.ClientConnectionError("down")}, "cannot_connect"),
    (("post", "/api/auth.client"), {"json": {"stat": "fail", "message": "No"}}, "api_client_failed"),
])
async def test_error_then_success(
    hass: HomeAssistant, router: Router, request_: tuple[str, str], reply: dict, error: str
) -> None:
    """Each failure shows its own message, and the form can be sent again."""
    working = router._replies[request_]
    router.answer(*request_, **reply)
    result = await submit(hass, await start(hass), FORM)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    router.answer(*request_, **working)
    result = await submit(hass, result, FORM)
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize(("changes", "error"), [
    ({CONF_PASSWORD: ""}, "admin_login_required"),
    ({SECTION_ADVANCED: {CONF_CLIENT_ID: "only-id"}}, "client_credentials_incomplete"),
])
async def test_incomplete_form(
    hass: HomeAssistant, router: Router, changes: dict, error: str
) -> None:
    result = await submit(hass, await start(hass), {**FORM, **changes})
    assert result["errors"] == {"base": error}


async def test_same_router_is_not_added_twice(
    hass: HomeAssistant, router: Router, config_entry: MockConfigEntry
) -> None:
    """Adding it again at a new address updates the existing entry."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, data={**config_entry.data, CONF_HOST: "192.168.50.99"}
    )
    result = await submit(hass, await start(hass), FORM)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert config_entry.data[CONF_HOST] == HOST


async def test_discovered_router(hass: HomeAssistant, router: Router) -> None:
    result = await start(hass, SOURCE_DHCP, seen(HOST))
    assert result["type"] is FlowResultType.FORM
    assert result["data_schema"]({SECTION_ADVANCED: {}})[CONF_HOST] == HOST

    result = await submit(hass, result, LOGIN)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_MAC] == MAC
    assert result["result"].unique_id == SERIAL


async def test_discovery_follows_a_moved_router(
    hass: HomeAssistant, router: Router, config_entry: MockConfigEntry
) -> None:
    """The new address is stored, keeping a custom port."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry,
        data={**config_entry.data, CONF_MAC: MAC, CONF_HOST: "192.168.50.99:8443"},
    )
    result = await start(hass, SOURCE_DHCP, seen(HOST))
    assert result["reason"] == "already_configured"
    assert config_entry.data[CONF_HOST] == f"{HOST}:8443"


async def test_discovered_client_is_ignored(hass: HomeAssistant) -> None:
    result = await start(hass, SOURCE_DHCP, seen("192.168.50.20", "02:00:00:00:00:05"))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_peplink_router"


async def test_reauth(
    hass: HomeAssistant, router: Router, config_entry: MockConfigEntry
) -> None:
    config_entry.add_to_hass(hass)
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await submit(hass, result, LOGIN)
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_CLIENT_ID] == "new-id"
    assert CONF_PASSWORD not in config_entry.data


async def test_reauth_with_another_router(
    hass: HomeAssistant, router: Router, config_entry: MockConfigEntry
) -> None:
    """An address that now answers as another router keeps the old client."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(config_entry, unique_id="another-serial")
    result = await submit(hass, await config_entry.start_reauth_flow(hass), LOGIN)
    assert result["reason"] == "wrong_device"
    assert config_entry.data[CONF_CLIENT_ID] == "cid"


async def test_options(
    hass: HomeAssistant, router: Router, config_entry: MockConfigEntry
) -> None:
    """Tracked clients are picked from those the router knows; the entry reloads."""
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][config_entry.entry_id]["coordinator"]
    mac = coordinator.data["clients"]["client"][0]["mac"].lower()

    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["step_id"] == "settings"
    options = {CONF_VERIFY_SSL: False, CONF_POLL_FREQUENCY: 30, CONF_TRACKED_CLIENTS: [mac]}
    result = await hass.config_entries.options.async_configure(result["flow_id"], options)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY

    reloaded = hass.data[DOMAIN][config_entry.entry_id]["coordinator"]
    assert reloaded is not coordinator
    assert reloaded.update_interval.total_seconds() == 30
