"""WAN routing mode selects (NAT / IP Forwarding)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
import voluptuous as vol

from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import sfc, wan_data, wifi
from .const import DOMAIN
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
        entities += [cls(coordinator) for cls in SFC_SELECTS]
    async_add_entities(entities)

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


# ---- SpeedFusion Connect device (option sfc_control) -------------------------
#
# Like the Wi-Fi networks on a WAN: everything on one device page. Add/Remove
# selects act as soon as something is picked and go back to "None". Routing
# controls need an exit node, entry-node controls need the entry node (relay).


class _SfcSelect(PeplinkControlEntity, SelectEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _key = ""
    _needs = ""  # "", "exit" (an exit node configured) or "entry" (relay on)

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, None, f"sfcui_{self._key}")
        self._attr_device_info = sfc_device_info(coordinator)

    @property
    def _configured(self) -> dict[str, Any]:
        return (self.coordinator.sfc_exit_nodes or {}).get("configured", {})

    @property
    def _routing(self) -> dict[str, Any]:
        return self.coordinator.sfc_routing or {}

    @property
    def available(self) -> bool:
        c = self.coordinator
        if not super().available or c.sfc_exit_nodes is None or c.sfc_routing is None:
            return False
        if self._needs == "exit":
            return bool(self._configured)
        if self._needs == "entry":
            return bool((c.sfc_relay or {}).get("node"))
        return True


class _SfcPickSelect(_SfcSelect):
    """Pick an item to act on it right away; always shows None afterwards."""

    def _items(self) -> dict[str, str]:
        raise NotImplementedError

    async def _act(self, key: str) -> None:
        raise NotImplementedError

    def _what(self, option: str) -> str:
        return f"{self.name}: {option}"

    @property
    def options(self) -> list[str]:
        return sfc.pick_options(self._items())

    @property
    def current_option(self) -> str:
        return sfc.NONE

    async def async_select_option(self, option: str) -> None:
        try:
            key = sfc.key_for(option, self._items())
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        if key is not None:
            await self._run(lambda: self._act(key), self._what(option))
        self.async_write_ha_state()


class PeplinkSfcAddExitNode(_SfcPickSelect):
    _key = "add_exit_node"
    _attr_name = "Add exit node"
    _attr_icon = "mdi:map-marker-plus"

    def _items(self) -> dict[str, str]:
        available = (self.coordinator.sfc_exit_nodes or {}).get("available", {})
        return {c: lbl for c, lbl in available.items() if c not in self._configured}

    async def _act(self, key: str) -> None:
        await self.coordinator.async_sfc_add_exit_node(key)


class PeplinkSfcRemoveExitNode(_SfcPickSelect):
    _key = "remove_exit_node"
    _needs = "exit"
    _attr_name = "Remove exit node"
    _attr_icon = "mdi:map-marker-remove"

    def _items(self) -> dict[str, str]:
        return {c: n["label"] for c, n in self._configured.items()}

    async def _act(self, key: str) -> None:
        await self.coordinator.async_sfc_remove_exit_node(key)


class PeplinkSfcRouteThrough(_SfcSelect):
    """The exit node the Add client / app / Wi-Fi network selects route through."""

    _key = "route_through"
    _needs = "exit"
    _attr_name = "Route through"
    _attr_icon = "mdi:routes"

    @property
    def options(self) -> list[str]:
        return sfc.sorted_labels(n["label"] for n in self._configured.values()) or [sfc.NONE]

    @property
    def current_option(self) -> str:
        code = self.coordinator.sfc_target()
        return self._configured[code]["label"] if code else sfc.NONE

    async def async_select_option(self, option: str) -> None:
        self.coordinator.sfc_route_through = next(
            (c for c, n in self._configured.items() if n["label"] == option), None)
        self.coordinator.async_update_listeners()


class _SfcAddRoute(_SfcPickSelect):
    _needs = "exit"
    _kind = ""

    def _names(self) -> dict[str, str]:
        raise NotImplementedError

    def _items(self) -> dict[str, str]:
        return sfc.unrouted(self._kind, self._routing, self._names())

    def _what(self, option: str) -> str:
        target = self._configured.get(self.coordinator.sfc_target() or "", {}).get("label", "?")
        return f"route {option} through {target}"

    async def _act(self, key: str) -> None:
        target = self.coordinator.sfc_target()
        if target is None:
            raise HomeAssistantError("Add an exit node first")
        await self.coordinator.async_sfc_route(self._kind, key, target)


class _SfcRemoveRoute(_SfcPickSelect):
    _needs = "exit"
    _kind = ""

    def _names(self) -> dict[str, str]:
        raise NotImplementedError

    def _items(self) -> dict[str, str]:
        return sfc.routed(self._kind, self._routing, self._names(), self._configured)

    async def _act(self, key: str) -> None:
        await self.coordinator.async_sfc_route(self._kind, key, None)


class PeplinkSfcAddClient(_SfcAddRoute):
    _key, _kind = "add_client", "client"
    _attr_name = "Add client"
    _attr_icon = "mdi:laptop"

    def _names(self) -> dict[str, str]:
        return self.coordinator.sfc_client_labels()


class PeplinkSfcRemoveClient(_SfcRemoveRoute):
    _key, _kind = "remove_client", "client"
    _attr_name = "Remove client"
    _attr_icon = "mdi:laptop-off"

    def _names(self) -> dict[str, str]:
        return self.coordinator.sfc_client_labels()


class PeplinkSfcAddApp(_SfcAddRoute):
    _key, _kind = "add_app", "saas"
    _attr_name = "Add app"
    _attr_icon = "mdi:apps"

    def _names(self) -> dict[str, str]:
        return self._routing.get("services", {})


class PeplinkSfcRemoveApp(_SfcRemoveRoute):
    _key, _kind = "remove_app", "saas"
    _attr_name = "Remove app"
    _attr_icon = "mdi:application-remove"

    def _names(self) -> dict[str, str]:
        return self._routing.get("services", {})


class PeplinkSfcAddWifi(_SfcPickSelect):
    """Copy a Wi-Fi network under the name in New Wi-Fi network name; its
    traffic goes out through the Route through exit node."""

    _key = "add_wifi"
    _needs = "exit"
    _attr_name = "Add Wi-Fi network"
    _attr_icon = "mdi:wifi-plus"

    def _items(self) -> dict[str, str]:
        return {ssid: f"Copy of {ssid}" for ssid in self.coordinator.sfc_ssids}

    def _what(self, option: str) -> str:
        return f"add Wi-Fi network {self.coordinator.sfc_new_wifi_name!r} ({option})"

    async def _act(self, key: str) -> None:
        name = self.coordinator.sfc_new_wifi_name.strip()
        if not name:
            raise HomeAssistantError("Type the new network's name in 'New Wi-Fi network name' first")
        if name in self._routing.get("accessPoint", {}) or name in self.coordinator.sfc_ssids:
            raise HomeAssistantError(f"A Wi-Fi network named {name!r} already exists")
        target = self.coordinator.sfc_target()
        if target is None:
            raise HomeAssistantError("Add an exit node first")
        await self.coordinator.async_sfc_route("accessPoint", name, target, key)
        self.coordinator.sfc_new_wifi_name = ""


class PeplinkSfcRemoveWifi(_SfcRemoveRoute):
    _key, _kind = "remove_wifi", "accessPoint"
    _attr_name = "Remove Wi-Fi network"
    _attr_icon = "mdi:wifi-remove"

    def _names(self) -> dict[str, str]:
        return {ssid: ssid for ssid in self._routing.get("accessPoint", {})}


class PeplinkSfcEntryNode(_SfcSelect):
    """None (relay mode off) or the city the entry node runs at."""

    _key = "entry_node"
    _attr_name = "Entry node"
    _attr_icon = "mdi:transit-connection-variant"

    def _cities(self) -> dict[str, str]:
        return (self.coordinator.sfc_relay or {}).get("available", {})

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.sfc_relay is not None

    @property
    def options(self) -> list[str]:
        return sfc.pick_options(self._cities())

    @property
    def current_option(self) -> str:
        node = (self.coordinator.sfc_relay or {}).get("node")
        return node["label"] if node else sfc.NONE

    async def async_select_option(self, option: str) -> None:
        try:
            code = sfc.key_for(option, self._cities())
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await self._run(lambda: self.coordinator.async_sfc_set_relay(code),
                        "turn the entry node off" if code is None else f"run the entry node at {option}")


class _SfcEntryAccess(_SfcSelect):
    _needs = "entry"
    _field = ""

    @property
    def current_option(self) -> str | None:
        return (self.coordinator.sfc_relay_access or {}).get(self._field)

    async def async_select_option(self, option: str) -> None:
        await self._run(lambda: self.coordinator.async_sfc_set_relay_access(**{self._field: option}),
                        f"set entry {self._field} access to {option}")


class PeplinkSfcEntryNetwork(_SfcEntryAccess):
    _key, _field = "entry_network_access", "network"
    _attr_name = "Entry network access"
    _attr_icon = "mdi:lan"
    _attr_options = sfc.NETWORK_OPTIONS


class PeplinkSfcEntryDevice(_SfcEntryAccess):
    _key, _field = "entry_device_access", "device"
    _attr_name = "Entry device access"
    _attr_icon = "mdi:shield-account"
    _attr_options = sfc.DEVICE_OPTIONS


class PeplinkSfcRemoveAllowedDevice(_SfcPickSelect):
    _key = "remove_allowed_device"
    _needs = "entry"
    _attr_name = "Remove allowed device"
    _attr_icon = "mdi:account-remove"

    def _devices(self) -> list[dict[str, str]]:
        return (self.coordinator.sfc_relay_access or {}).get("devices", [])

    def _items(self) -> dict[str, str]:
        return {d["serial"]: f"{d['serial']} {d['note']}".strip() for d in self._devices()}

    async def _act(self, key: str) -> None:
        await self.coordinator.async_sfc_set_relay_access(
            devices=[d for d in self._devices() if d["serial"] != key])


SFC_SELECTS = (
    PeplinkSfcAddExitNode, PeplinkSfcRemoveExitNode, PeplinkSfcRouteThrough,
    PeplinkSfcAddClient, PeplinkSfcRemoveClient, PeplinkSfcAddApp, PeplinkSfcRemoveApp,
    PeplinkSfcAddWifi, PeplinkSfcRemoveWifi,
    PeplinkSfcEntryNode, PeplinkSfcEntryNetwork, PeplinkSfcEntryDevice, PeplinkSfcRemoveAllowedDevice,
)
