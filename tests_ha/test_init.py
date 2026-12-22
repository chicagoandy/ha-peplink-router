"""Setup, unload and update failures inside Home Assistant."""

from __future__ import annotations

from datetime import timedelta

import aiohttp
import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_USERNAME,
    STATE_UNAVAILABLE,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.peplink_router.const import (
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    DOMAIN,
)

from .conftest import HOST, SERIAL, Router

CONNECTED_WAN = 4  # "Wi-Fi WAN on 5 GHz" in the recording
REJECTED = {"stat": "fail", "code": 401, "message": "Invalid client"}


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def wan_connected(hass: HomeAssistant, entry: MockConfigEntry, wan_id: int):
    """State of a WAN's connection status binary sensor."""
    entity_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_wan{wan_id}_connection_status_binary"
    )
    assert entity_id is not None
    return hass.states.get(entity_id)


async def test_setup_and_unload(
    hass: HomeAssistant, router: Router, config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The recorded router sets up every platform without errors, then unloads."""
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED

    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, config_entry.entry_id), config_entry.entry_id
    )
    assert device is not None
    assert device.name == "MAX-BR1-3499"
    assert device.serial_number.upper() == SERIAL
    assert device.sw_version == "8.5.2s150 build 5332"

    entities = er.async_entries_for_config_entry(er.async_get(hass), config_entry.entry_id)
    assert {entity.domain for entity in entities} == {
        Platform.BINARY_SENSOR, Platform.BUTTON, Platform.DEVICE_TRACKER,
        Platform.SELECT, Platform.SENSOR, Platform.SWITCH, Platform.TEXT,
    }
    assert wan_connected(hass, config_entry, CONNECTED_WAN).state == "on"
    assert not [r for r in caplog.records if r.levelname in ("ERROR", "CRITICAL")]

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.NOT_LOADED


@pytest.mark.parametrize("reply", [
    {"exc": aiohttp.ClientConnectionError("down")},
    {"json": {"stat": "fail", "message": "Internal Error"}},
])
async def test_unreachable_or_busy_router_is_retried(
    hass: HomeAssistant, router: Router, config_entry: MockConfigEntry, reply: dict
) -> None:
    router.answer("post", "/api/auth.token.grant", **reply)
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert not hass.config_entries.flow.async_progress()


async def test_rejected_client_starts_reauth(
    hass: HomeAssistant, router: Router, config_entry: MockConfigEntry
) -> None:
    router.answer("post", "/api/auth.token.grant", json=REJECTED)
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    [flow] = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH


async def test_stored_admin_login_is_replaced(hass: HomeAssistant, router: Router) -> None:
    """Old entries get an API client, and the admin password is deleted."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: HOST, CONF_USERNAME: "admin", CONF_PASSWORD: "pw"},
    )
    await setup_entry(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data == {
        CONF_HOST: HOST, CONF_CLIENT_ID: "new-id", CONF_CLIENT_SECRET: "new-secret"
    }
    assert entry.unique_id == SERIAL
    assert router.called("post", "/api/logout")


async def test_entities_recover_after_an_outage(
    hass: HomeAssistant, router: Router, config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await setup_entry(hass, config_entry)
    recorded = router._replies["get", "/api/status.wan"]

    async def poll() -> None:
        freezer.tick(timedelta(seconds=6))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    router.answer("get", "/api/status.wan", exc=aiohttp.ClientConnectionError("down"))
    await poll()
    assert wan_connected(hass, config_entry, CONNECTED_WAN).state == STATE_UNAVAILABLE

    router.answer("get", "/api/status.wan", **recorded)
    await poll()
    assert wan_connected(hass, config_entry, CONNECTED_WAN).state == "on"
