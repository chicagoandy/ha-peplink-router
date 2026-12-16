"""WAN routing mode selects (NAT / IP Forwarding)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import EntityCategory
import voluptuous as vol

from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import clients as client_util, sfc, wan_data, wifi
from .const import CONF_TRACKED_CLIENTS, DOMAIN
from .devices import sfc_device_info, wan_device_info
from .entity_base import PeplinkControlEntity
from .peplink_api import MAX_PRIORITY, MIN_PRIORITY, ROUTING_MODES
from homeassistant.exceptions import HomeAssistantError


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    connections = coordinator.data.get("wan_status", {}).get("connection", [])
    entities: list[SelectEntity] = [
        PeplinkRoutingModeSelect(coordinator, conn)
        for conn in connections
        if wan_data.routing_mode(conn) is not None
    ]
    entities += [
        PeplinkPrioritySelect(coordinator, conn)
        for conn in connections
        if conn.get("enable", True) is not False and wan_data.priority(conn) is not None
    ]
    entities += [
        PeplinkWifiNetworkSelect(coordinator, conn)
        for conn in connections
        if wan_data.is_wifi(conn)
    ]
    if coordinator.sfc_control:
        entities += [PeplinkSfcPickSelect(coordinator, "add"), PeplinkSfcPickSelect(coordinator, "remove")]
        tracked = entry.options.get(CONF_TRACKED_CLIENTS, [])
        entities += [PeplinkSfcClientSelect(coordinator, mac) for mac in tracked]
        services = (coordinator.sfc_routing or {}).get("services", {})
        entities += [PeplinkSfcAppSelect(coordinator, code, name) for code, name in services.items()]
        entities += [PeplinkSfcRelayLocationSelect(coordinator),
                     PeplinkSfcRelayAccessSelect(coordinator, "network"),
                     PeplinkSfcRelayAccessSelect(coordinator, "device")]
    async_add_entities(entities)

    if coordinator.sfc_control:
        # SFC Wi-Fi networks are created and removed over time: add a select
        # for each new one; a removed one turns unavailable.
        known_wifi: set[str] = set()

        @callback
        def _add_sfc_wifi() -> None:
            ssids = ((coordinator.sfc_routing or {}).get("accessPoint") or {})
            new = [ssid for ssid in ssids if ssid not in known_wifi]
            if new:
                known_wifi.update(new)
                async_add_entities(PeplinkSfcWifiSelect(coordinator, ssid) for ssid in new)

        _add_sfc_wifi()
        entry.async_on_unload(coordinator.async_add_listener(_add_sfc_wifi))

    # Actions targeting a Wi-Fi WAN's Network select.
    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        "join_wifi",
        {vol.Optional("ssid"): cv.string, vol.Optional("password"): cv.string},
        "async_join_wifi",
    )
    platform.async_register_entity_service(
        "forget_wifi",
        {vol.Optional("ssid"): cv.string},
        "async_forget_wifi",
    )


class PeplinkRoutingModeSelect(PeplinkControlEntity, SelectEntity):
    """NAT or IP Forwarding for one WAN (config.wan.connection + apply)."""

    _attr_name = "Routing Mode"
    _attr_icon = "mdi:swap-horizontal"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(ROUTING_MODES)

    def __init__(self, coordinator: Any, conn: dict[str, Any]) -> None:
        super().__init__(coordinator, str(conn.get("id")), "routing_mode")
        self._attr_device_info = wan_device_info(coordinator, conn)

    @property
    def current_option(self) -> str | None:
        conn = self._connection()
        mode = wan_data.routing_mode(conn) if conn else None
        return mode if mode in ROUTING_MODES else None

    async def async_select_option(self, option: str) -> None:
        await self._run(
            lambda: self.coordinator.api.set_wan_routing_mode(self._wan_id, option),
            f"set WAN {self._wan_id} routing mode to {option}",
        )


PRIORITY_OPTIONS = [str(n) for n in range(MIN_PRIORITY, MAX_PRIORITY + 1)]


class PeplinkPrioritySelect(PeplinkControlEntity, SelectEntity):
    """Priority group of one WAN, 1 = highest (config.wan.connection + apply).

    WANs in a lower group are only used when every WAN in the groups above is down.
    """

    _attr_name = "Priority"
    _attr_icon = "mdi:sort-numeric-ascending"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = PRIORITY_OPTIONS

    def __init__(self, coordinator: Any, conn: dict[str, Any]) -> None:
        super().__init__(coordinator, str(conn.get("id")), "priority")
        self._attr_device_info = wan_device_info(coordinator, conn)

    @property
    def current_option(self) -> str | None:
        conn = self._connection()
        prio = wan_data.priority(conn) if conn else None
        return str(prio) if prio is not None and str(prio) in PRIORITY_OPTIONS else None

    async def async_select_option(self, option: str) -> None:
        await self._run(
            lambda: self.coordinator.api.set_wan_priorities({self._wan_id: int(option)}),
            f"set WAN {self._wan_id} priority to {option}",
        )


NO_SCAN_YET = "Press Scan Networks"


class PeplinkWifiNetworkSelect(PeplinkControlEntity, SelectEntity):
    """Choose a network found by the last scan. Choosing does not join.

    Join with the Join button (open/saved networks) or the join_wifi action
    (password), which acts on the network chosen here unless given an SSID.
    """

    _attr_name = "Network"
    _attr_icon = "mdi:wifi-star"

    _requires_enabled_wan = True

    def __init__(self, coordinator: Any, conn: dict[str, Any]) -> None:
        super().__init__(coordinator, str(conn.get("id")), "wifi_network")
        self._attr_device_info = wan_device_info(coordinator, conn)

    def _networks(self) -> list[dict[str, Any]]:
        return self.coordinator.wifi_networks.get(self._wan_id, [])

    def _connected_ssid(self) -> str | None:
        conn = self._connection()
        return wan_data.wifi(conn).get("ssid") if conn else None

    def _saved(self) -> list[dict[str, Any]]:
        return self.coordinator.wifi_saved.get(self._wan_id, [])

    @property
    def options(self) -> list[str]:
        # Scanned networks (strongest first), then saved ones not in range.
        ssids = [n["ssid"] for n in self._networks()]
        ssids += [n["ssid"] for n in self._saved() if n["ssid"] not in ssids]
        for extra in (self.coordinator.wifi_selected.get(self._wan_id), self._connected_ssid()):
            if extra and extra not in ssids:
                ssids.append(extra)
        return ssids or [NO_SCAN_YET]

    @property
    def current_option(self) -> str | None:
        choice = self.coordinator.wifi_selected.get(self._wan_id) or self._connected_ssid()
        return choice if choice in self.options else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        choice = self.current_option
        net = wifi.find(self._networks(), choice) if choice else None
        saved = wifi.find(self._saved(), choice) if choice else None
        if net is not None and saved is not None:
            net = {**net, "saved": True}
        return {
            "in_range": net is not None,
            "needs_password": wifi.needs_password(net) if saved is None else False,
            "security": net.get("security") if net else None,
            "signal_dbm": net.get("signal_dbm") if net else None,
            "saved": saved is not None or bool(net and net.get("saved")),
        }

    async def async_select_option(self, option: str) -> None:
        if option == NO_SCAN_YET:
            return
        if self.coordinator.wifi_selected.get(self._wan_id) != option:
            self.coordinator.wifi_pending_password.pop(self._wan_id, None)
        self.coordinator.wifi_selected[self._wan_id] = option
        self.async_write_ha_state()

    async def async_join_wifi(self, ssid: str | None = None, password: str | None = None) -> None:
        """Action peplink_router.join_wifi: join (with a password if given)."""
        wan_id = self._wan_id
        ssid = ssid or self.coordinator.wifi_selected.get(wan_id)
        if not ssid:
            raise HomeAssistantError("No network given and none chosen in the Network list")
        self.coordinator.wifi_selected[wan_id] = ssid
        net = wifi.find(self._networks(), ssid)

        async def join() -> None:
            await self.coordinator.api.wifi_connect(
                wan_id, ssid, password or None, net.get("security") if net else None
            )
            self.coordinator.watch_wifi_result(wan_id)
            await self.coordinator.async_refresh_wifi_saved()

        await self._run(join, f"join '{ssid}' on WAN {wan_id}")

    async def async_forget_wifi(self, ssid: str | None = None) -> None:
        """Action peplink_router.forget_wifi: delete a saved network."""
        wan_id = self._wan_id
        ssid = ssid or self.current_option
        if not ssid or ssid == NO_SCAN_YET:
            raise HomeAssistantError("No network given and none chosen in the Network list")
        policy = wifi.policy_for(wifi.find(self._saved(), ssid), wifi.find(self._networks(), ssid))

        async def forget() -> None:
            await self.coordinator.api.wifi_forget(wan_id, ssid, policy)
            if self.coordinator.wifi_selected.get(wan_id) == ssid:
                self.coordinator.wifi_selected.pop(wan_id)
            await self.coordinator.async_refresh_wifi_saved()

        await self._run(forget, f"forget '{ssid}' on WAN {wan_id}")


# ---- SpeedFusion Connect (option sfc_control; see sfc.py) -------------------


class _PeplinkSfcSelect(PeplinkControlEntity, SelectEntity):
    """Base for SFC selects: unavailable until the router's SFC data is read."""

    def __init__(self, coordinator: Any, key: str) -> None:
        super().__init__(coordinator, None, key)

    def _configured(self) -> dict[str, Any]:
        return (self.coordinator.sfc_exit_nodes or {}).get("configured", {})

    def _routing(self) -> dict[str, Any]:
        return self.coordinator.sfc_routing or {}

    @property
    def available(self) -> bool:
        return (super().available and self.coordinator.sfc_exit_nodes is not None
                and self.coordinator.sfc_routing is not None)


class PeplinkSfcPickSelect(_PeplinkSfcSelect):
    """Exit node to add (all locations not yet set up) or to remove.

    Picking only chooses; the Add exit node / Remove exit node button acts.
    """

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Any, which: str) -> None:
        super().__init__(coordinator, f"sfc_{which}_choice")
        self._which = which
        self._attr_name = "Exit node to add" if which == "add" else "Exit node to remove"
        self._attr_icon = "mdi:map-marker-plus" if which == "add" else "mdi:map-marker-minus"
        self._attr_device_info = sfc_device_info(coordinator)

    def _choices(self) -> dict[str, str]:
        nodes = self.coordinator.sfc_exit_nodes or {}
        if self._which == "remove":
            return {code: node["label"] for code, node in nodes.get("configured", {}).items()}
        configured = nodes.get("configured", {})
        return {code: lbl for code, lbl in nodes.get("available", {}).items() if code not in configured}

    @property
    def options(self) -> list[str]:
        return [sfc.NONE] + sfc.sorted_labels(self._choices().values())

    @property
    def current_option(self) -> str | None:
        code = getattr(self.coordinator, f"sfc_{self._which}_choice")
        return self._choices().get(code, sfc.NONE) if code else sfc.NONE

    async def async_select_option(self, option: str) -> None:
        code = next((c for c, lbl in self._choices().items() if lbl == option), None)
        setattr(self.coordinator, f"sfc_{self._which}_choice", code)
        self.async_write_ha_state()


class _PeplinkSfcRouteSelect(_PeplinkSfcSelect):
    """Which exit node something goes out through: Off or one of the router's."""

    _attr_icon = "mdi:routes"
    _kind = ""

    def _key(self) -> str:
        raise NotImplementedError

    def _current_code(self) -> str | None:
        value = (self._routing().get(self._kind) or {}).get(self._key())
        return value.get("code") if isinstance(value, dict) else value

    @property
    def options(self) -> list[str]:
        return sfc.options(self._configured())

    @property
    def current_option(self) -> str | None:
        return sfc.option_for_code(self._current_code(), self._configured())

    async def async_select_option(self, option: str) -> None:
        try:
            code = sfc.code_for_option(option, self._configured())
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await self._run(
            lambda: self.coordinator.async_sfc_route(self._kind, self._key(), code),
            f"route {self._key()} through {option}",
        )


class PeplinkSfcClientSelect(_PeplinkSfcRouteSelect):
    """SFC exit node for a tracked client, on that client's device."""

    _attr_name = "SFC exit node"
    _kind = "client"

    def __init__(self, coordinator: Any, mac: str) -> None:
        self._mac = client_util.norm_mac(mac)
        super().__init__(coordinator, f"sfc_client_{self._mac.replace(':', '').lower()}")
        self._attr_device_info = {"connections": {(dr.CONNECTION_NETWORK_MAC, dr.format_mac(self._mac))}}

    def _key(self) -> str:
        return self._mac


class PeplinkSfcAppSelect(_PeplinkSfcRouteSelect):
    """SFC exit node for a cloud application (Zoom, Teams...). Off by default:
    enable the ones you use."""

    _kind = "saas"
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: Any, service: str, name: str) -> None:
        super().__init__(coordinator, f"sfc_app_{service.lower()}")
        self._service = service
        self._attr_name = f"{name} exit node"
        self._attr_device_info = sfc_device_info(coordinator)

    def _key(self) -> str:
        return self._service


class PeplinkSfcWifiSelect(_PeplinkSfcRouteSelect):
    """SFC exit node of an SFC Wi-Fi network; Off removes that network."""

    _kind = "accessPoint"
    _attr_icon = "mdi:wifi-lock"

    def __init__(self, coordinator: Any, ssid: str) -> None:
        super().__init__(coordinator, f"sfc_wifi_{ssid}")
        self._ssid = ssid
        self._attr_name = f"Wi-Fi {ssid} exit node"
        self._attr_device_info = sfc_device_info(coordinator)

    def _key(self) -> str:
        return self._ssid

    @property
    def available(self) -> bool:
        return super().available and self._ssid in (self._routing().get("accessPoint") or {})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        entry = (self._routing().get("accessPoint") or {}).get(self._ssid) or {}
        return {"based_on": entry.get("reference")}


class PeplinkSfcRelayLocationSelect(PeplinkControlEntity, SelectEntity):
    """Relay mode: Off, or the SFC city the relay runs at (lets other Peplink
    devices on your account come in through this router)."""

    _attr_name = "Relay location"
    _attr_icon = "mdi:transit-connection-variant"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, None, "sfc_relay_location")
        self._attr_device_info = sfc_device_info(coordinator)

    def _relay(self) -> dict[str, Any]:
        return self.coordinator.sfc_relay or {}

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.sfc_relay is not None

    @property
    def options(self) -> list[str]:
        return [sfc.OFF] + sfc.sorted_labels(self._relay().get("available", {}).values())

    @property
    def current_option(self) -> str | None:
        node = self._relay().get("node")
        return node["label"] if node else sfc.OFF

    async def async_select_option(self, option: str) -> None:
        code = None
        if option != sfc.OFF:
            code = next((c for c, lbl in self._relay().get("available", {}).items() if lbl == option), None)
            if code is None:
                raise HomeAssistantError(f"{option!r} is not a relay location")
        await self._run(
            lambda: self.coordinator.async_sfc_set_relay(code),
            "turn relay mode off" if code is None else f"run the relay at {option}",
        )


class PeplinkSfcRelayAccessSelect(PeplinkControlEntity, SelectEntity):
    """Relay Network Access or Device Access, as on the web admin's relay page."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Any, which: str) -> None:
        super().__init__(coordinator, None, f"sfc_relay_{which}_access")
        self._which = which
        self._attr_name = "Relay network access" if which == "network" else "Relay device access"
        self._attr_icon = "mdi:lan" if which == "network" else "mdi:shield-account"
        self._attr_options = sfc.NETWORK_OPTIONS if which == "network" else sfc.DEVICE_OPTIONS
        self._attr_device_info = sfc_device_info(coordinator)

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.sfc_relay_access is not None

    @property
    def current_option(self) -> str | None:
        return (self.coordinator.sfc_relay_access or {}).get(self._which)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self._which != "device":
            return None
        return {"allowed_devices": (self.coordinator.sfc_relay_access or {}).get("devices", [])}

    async def async_select_option(self, option: str) -> None:
        await self._run(
            lambda: self.coordinator.async_sfc_set_relay_access(**{self._which: option}),
            f"set relay {self._which} access to {option}",
        )
