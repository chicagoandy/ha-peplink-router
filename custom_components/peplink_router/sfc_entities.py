"""SpeedFusion Connect entities (option sfc_control; data and requests in sfc.py).

Router page: Add exit node, Entry node. Each exit node is its own device under
the router ("<router> Atlanta (ATL) exit node", next to the WANs) with its
tunnel status, what goes through it (clients, apps, SFC Wi-Fi networks) and
the selects to add or remove those, plus Remove exit node. The entry node
(relay mode) is a device too, with its access settings and allowed devices.
Devices appear on the next poll after a node is added and are removed (with
their entities) when it goes (`async_prune_devices`, called from __init__).

Each platform module calls `async_setup_platform` with its own name.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.components.button import ButtonEntity
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.components.text import TextEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity import DeviceInfo, EntityCategory

from . import clients as client_util
from . import sfc
from .const import DOMAIN
from .devices import sfc_entry_node_device_info, sfc_exit_node_device_info
from .entity_base import PeplinkControlEntity
from .speedfusion import STATUSES


# ---- shared bases --------------------------------------------------------------


class _SfcEntity(PeplinkControlEntity):
    """Base: unique ID "<entry>_<key>", unavailable until SFC data is read."""

    def __init__(self, coordinator: Any, key: str, device_info: DeviceInfo) -> None:
        super().__init__(coordinator, None, key)
        self._attr_device_info = device_info

    @property
    def _configured(self) -> dict[str, Any]:
        return (self.coordinator.sfc_exit_nodes or {}).get("configured", {})

    @property
    def _routing(self) -> dict[str, Any]:
        return self.coordinator.sfc_routing or {}

    @property
    def available(self) -> bool:
        return (super().available and self.coordinator.sfc_exit_nodes is not None
                and self.coordinator.sfc_routing is not None)


class _NodeEntity(_SfcEntity):
    """On an exit node's device; unavailable once that exit node is gone."""

    def __init__(self, coordinator: Any, code: str, key: str) -> None:
        super().__init__(coordinator, f"sfcnode_{code}_{key}",
                         sfc_exit_node_device_info(coordinator, code))
        self._code = code

    @property
    def available(self) -> bool:
        return super().available and self._code in self._configured


class _EntryEntity(_SfcEntity):
    """On the entry node's device; unavailable while relay mode is off."""

    def __init__(self, coordinator: Any, key: str) -> None:
        super().__init__(coordinator, f"sfcentry_{key}", sfc_entry_node_device_info(coordinator))

    @property
    def available(self) -> bool:
        return (super().available and self.coordinator.sfc_relay_access is not None
                and bool((self.coordinator.sfc_relay or {}).get("node")))


class _PickMixin:
    """A select that acts on the picked item right away, then shows blank."""

    def _items(self) -> dict[str, str]:
        raise NotImplementedError

    async def _act(self, key: str) -> None:
        raise NotImplementedError

    @property
    def options(self) -> list[str]:
        return sfc.pick_options(self._items(), sfc.BLANK)

    @property
    def current_option(self) -> str:
        return sfc.BLANK

    async def async_select_option(self, option: str) -> None:
        try:
            key = sfc.key_for(option, self._items(), sfc.BLANK)
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        if key is not None:
            await self._run(lambda: self._act(key), f"{self.name}: {option}")
        self.async_write_ha_state()


def _router_device(coordinator: Any) -> DeviceInfo:
    return DeviceInfo(identifiers={(DOMAIN, coordinator.config_entry.entry_id)})


def _client_names(coordinator: Any, full: bool) -> dict[str, str]:
    """MAC -> name ("laptop") or full label ("laptop (192.168.50.10, MAC)")."""
    clients = ((coordinator.data or {}).get("clients") or {}).get("client", [])
    out = {}
    for c in clients:
        if client_util.is_mac(c.get("mac")):
            mac = client_util.norm_mac(c["mac"])
            out[mac] = client_util.label(c) if full else (client_util.client_name(c) or mac)
    return out


# ---- router page ---------------------------------------------------------------


class AddExitNodeSelect(_PickMixin, _SfcEntity, SelectEntity):
    """Pick a location to add it as an exit node (up to 3)."""

    _attr_name = "Add exit node"
    _attr_icon = "mdi:map-marker-plus"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, "sfcrouter_add_exit_node", _router_device(coordinator))

    def _items(self) -> dict[str, str]:
        available = (self.coordinator.sfc_exit_nodes or {}).get("available", {})
        return {c: lbl for c, lbl in available.items() if c not in self._configured}

    async def _act(self, key: str) -> None:
        await self.coordinator.async_sfc_add_exit_node(key)


class RemoveExitNodeSelect(_PickMixin, _SfcEntity, SelectEntity):
    """Pick a configured exit node to remove it (same as its page's Remove exit node)."""

    _attr_name = "Remove exit node"
    _attr_icon = "mdi:map-marker-remove"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, "sfcrouter_remove_exit_node", _router_device(coordinator))

    def _items(self) -> dict[str, str]:
        return {code: node["label"] for code, node in self._configured.items()}

    async def _act(self, key: str) -> None:
        await self.coordinator.async_sfc_remove_exit_node(key)


class EntryNodeSelect(_SfcEntity, SelectEntity):
    """None (relay mode off) or the city the entry node runs at."""

    _attr_name = "Entry node"
    _attr_icon = "mdi:transit-connection-variant"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, "sfcrouter_entry_node", _router_device(coordinator))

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


# ---- exit node page ------------------------------------------------------------


class NodeConnected(_NodeEntity, BinarySensorEntity):
    _attr_name = "Connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator: Any, code: str) -> None:
        super().__init__(coordinator, code, "connected")

    @property
    def is_on(self) -> bool | None:
        tunnel = ((self.coordinator.data or {}).get("speedfusion") or {}).get(f"sfc_{self._code}")
        return tunnel.get("connected") if tunnel else False


class NodeTunnelStatus(_NodeEntity, SensorEntity):
    """start -> authen -> tunnel -> route -> connected (Peplink's steps)."""

    _attr_name = "Tunnel status"
    _attr_icon = "mdi:vpn"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(STATUSES)

    def __init__(self, coordinator: Any, code: str) -> None:
        super().__init__(coordinator, code, "tunnel_status")

    @property
    def native_value(self) -> str | None:
        tunnel = ((self.coordinator.data or {}).get("speedfusion") or {}).get(f"sfc_{self._code}")
        return tunnel.get("status") if tunnel else None


class NodeTunnels(_NodeEntity, SensorEntity):
    """How many tunnels the exit node has; each tunnel's name, status and WAN
    priorities (None = OFF) are in 'tunnels'. Edited in the web admin."""

    _attr_name = "Tunnels"
    _attr_icon = "mdi:tunnel"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _unrecorded_attributes = frozenset({"tunnels"})

    def __init__(self, coordinator: Any, code: str) -> None:
        super().__init__(coordinator, code, "tunnels")

    def _tunnels(self) -> list[dict[str, Any]]:
        return (self._configured.get(self._code) or {}).get("tunnels", [])

    @property
    def native_value(self) -> int:
        return len(self._tunnels())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data or {}
        wan_names = {str(c.get("id")): c.get("name") or f"WAN {c.get('id')}"
                     for c in (data.get("wan_status") or {}).get("connection", [])}
        status = data.get("speedfusion") or {}
        tunnels = []
        for t in self._tunnels():
            key = f"sfc_{self._code}" + (f"_{t['id']}" if t["id"] > 1 else "")
            tunnels.append({
                "tunnel": t["id"],
                "name": t["name"] or ("default" if t["id"] == 1 else ""),
                "status": (status.get(key) or {}).get("status"),
                "wan_priority": {wan_names.get(w, f"WAN {w}"): (p if p is not None else "Off")
                                 for w, p in t["wan"].items()},
            })
        return {"tunnels": tunnels}


_LIST_NAMES = {"client": "Clients", "saas": "Apps", "accessPoint": "Wi-Fi networks"}
_LIST_ICONS = {"client": "mdi:laptop", "saas": "mdi:apps", "accessPoint": "mdi:wifi-lock"}


class NodeRoutedSensor(_NodeEntity, SensorEntity):
    """The clients, apps or SFC Wi-Fi networks that go out through this node,
    by name ("None" without any); the list is also in 'names'."""

    _unrecorded_attributes = frozenset({"names"})

    def __init__(self, coordinator: Any, code: str, kind: str) -> None:
        super().__init__(coordinator, code, f"routed_{kind.lower()}")
        self._kind = kind
        self._attr_name = _LIST_NAMES[kind]
        self._attr_icon = _LIST_ICONS[kind]

    def _names(self) -> list[str]:
        keys = sfc.through(self._kind, self._routing, self._code)
        if self._kind == "client":
            names = _client_names(self.coordinator, full=False)
        elif self._kind == "saas":
            names = self._routing.get("services", {})
        else:
            names = {}
        return [names.get(k, k) for k in keys]

    @property
    def native_value(self) -> str:
        return sfc.names_state(self._names())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        names = sorted(self._names(), key=str.casefold)
        attrs: dict[str, Any] = {"names": names, "count": len(names)}
        if self._kind == "accessPoint":
            attrs["copy_of"] = {s: self._routing["accessPoint"][s]["reference"]
                                for s in sfc.through(self._kind, self._routing, self._code)}
        return attrs


# Home Assistant lists a device's entities A-Z with no separators, so the
# names start with what they act on: "Apps – add", "Apps – remove", "Clients
# – add"... keeps each pair together.


class _NodeRouteSelect(_PickMixin, _NodeEntity, SelectEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _kind = ""
    _adding = True

    def __init__(self, coordinator: Any, code: str) -> None:
        super().__init__(coordinator, code, f"{'add' if self._adding else 'remove'}_{self._kind.lower()}")

    def _candidates(self) -> dict[str, str]:
        raise NotImplementedError

    def _items(self) -> dict[str, str]:
        candidates = self._candidates()
        if self._adding:
            return sfc.unrouted(self._kind, self._routing, candidates)
        return {k: candidates.get(k, k) for k in sfc.through(self._kind, self._routing, self._code)}

    async def _act(self, key: str) -> None:
        await self.coordinator.async_sfc_route(self._kind, key, self._code if self._adding else None)


class AddClient(_NodeRouteSelect):
    """Route a client (any device the router knows) through this exit node."""

    _kind, _adding = "client", True
    _attr_name = "Clients – add"
    _attr_icon = "mdi:laptop"

    def _candidates(self) -> dict[str, str]:
        return _client_names(self.coordinator, full=True)


class RemoveClient(AddClient):
    _adding = False
    _attr_name = "Clients – remove"
    _attr_icon = "mdi:laptop-off"


class AddApp(_NodeRouteSelect):
    """Route a cloud app (Zoom, Teams, Office 365...) through this exit node."""

    _kind, _adding = "saas", True
    _attr_name = "Apps – add"
    _attr_icon = "mdi:view-grid-plus"

    def _candidates(self) -> dict[str, str]:
        return self._routing.get("services", {})


class RemoveApp(AddApp):
    _adding = False
    _attr_name = "Apps – remove"
    _attr_icon = "mdi:close-box-multiple"


class AddWifi(_PickMixin, _NodeEntity, SelectEntity):
    """Create an SFC Wi-Fi network through this exit node: a copy of the picked
    network, named as typed in New Wi-Fi network name."""

    _attr_name = "Wi-Fi networks – add"
    _attr_icon = "mdi:wifi-plus"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Any, code: str) -> None:
        super().__init__(coordinator, code, "add_accesspoint")

    def _items(self) -> dict[str, str]:
        return {ssid: f"Copy of {ssid}" for ssid in self.coordinator.sfc_ssids}

    async def _act(self, key: str) -> None:
        name = self.coordinator.sfc_new_wifi_names.get(self._code, "").strip()
        if not name:
            raise HomeAssistantError("Type the new network's name in 'Wi-Fi networks – new name' first")
        if name in self._routing.get("accessPoint", {}) or name in self.coordinator.sfc_ssids:
            raise HomeAssistantError(f"A Wi-Fi network named {name!r} already exists")
        await self.coordinator.async_sfc_route("accessPoint", name, self._code, key)
        self.coordinator.sfc_new_wifi_names.pop(self._code, None)


class RemoveWifi(_NodeRouteSelect):
    """Delete an SFC Wi-Fi network of this exit node."""

    _kind, _adding = "accessPoint", False
    _attr_name = "Wi-Fi networks – remove"
    _attr_icon = "mdi:wifi-remove"

    def _candidates(self) -> dict[str, str]:
        return {}


class NewWifiName(_NodeEntity, TextEntity):
    """Name of the next SFC Wi-Fi network (then pick the network to copy)."""

    _attr_name = "Wi-Fi networks – new name"
    _attr_icon = "mdi:wifi-cog"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min = 0
    _attr_native_max = 32  # SSID limit

    def __init__(self, coordinator: Any, code: str) -> None:
        super().__init__(coordinator, code, "new_wifi_name")

    @property
    def native_value(self) -> str:
        return self.coordinator.sfc_new_wifi_names.get(self._code, "")

    async def async_set_value(self, value: str) -> None:
        self.coordinator.sfc_new_wifi_names[self._code] = value.strip()
        self.async_write_ha_state()


class RemoveExitNode(_NodeEntity, ButtonEntity):
    """Remove this exit node; what went through it stops using SpeedFusion Connect."""

    _attr_name = "Remove exit node"
    _attr_icon = "mdi:map-marker-remove"

    def __init__(self, coordinator: Any, code: str) -> None:
        super().__init__(coordinator, code, "remove")

    async def async_press(self) -> None:
        await self._run(lambda: self.coordinator.async_sfc_remove_exit_node(self._code),
                        f"remove exit node {self._code}")


# ---- entry node page -----------------------------------------------------------


class EntryConnected(_EntryEntity, BinarySensorEntity):
    _attr_name = "Connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, "connected")

    @property
    def is_on(self) -> bool | None:
        tunnel = ((self.coordinator.data or {}).get("speedfusion") or {}).get("sfc_relay")
        return tunnel.get("connected") if tunnel else False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        node = (self.coordinator.sfc_relay or {}).get("node") or {}
        return {"location": node.get("label")}


class EntryDevices(_EntryEntity, SensorEntity):
    """Remote Peplink devices connected in through the entry node."""

    _attr_name = "Connected devices"
    _attr_icon = "mdi:account-network"
    _attr_native_unit_of_measurement = "devices"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"devices", "allowed_devices"})

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, "connected_devices")

    @property
    def native_value(self) -> int:
        return len(self.coordinator.sfc_relay_incoming)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"devices": self.coordinator.sfc_relay_incoming,
                "allowed_devices": (self.coordinator.sfc_relay_access or {}).get("devices", [])}


class _EntryAccess(_EntryEntity, SelectEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _field = ""

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, f"{self._field}_access")

    @property
    def current_option(self) -> str | None:
        return (self.coordinator.sfc_relay_access or {}).get(self._field)

    async def async_select_option(self, option: str) -> None:
        await self._run(lambda: self.coordinator.async_sfc_set_relay_access(**{self._field: option}),
                        f"set entry node {self._field} access to {option}")


class EntryNetworkAccess(_EntryAccess):
    _field = "network"
    _attr_name = "Network access"
    _attr_icon = "mdi:lan"
    _attr_options = sfc.NETWORK_OPTIONS


class EntryDeviceAccess(_EntryAccess):
    _field = "device"
    _attr_name = "Device access"
    _attr_icon = "mdi:shield-account"
    _attr_options = sfc.DEVICE_OPTIONS


class RemoveAllowedDevice(_PickMixin, _EntryEntity, SelectEntity):
    _attr_name = "Allowed devices – remove"
    _attr_icon = "mdi:account-remove"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, "remove_allowed_device")

    def _devices(self) -> list[dict[str, str]]:
        return (self.coordinator.sfc_relay_access or {}).get("devices", [])

    def _items(self) -> dict[str, str]:
        return {d["serial"]: f"{d['serial']} {d['note']}".strip() for d in self._devices()}

    async def _act(self, key: str) -> None:
        await self.coordinator.async_sfc_set_relay_access(
            devices=[d for d in self._devices() if d["serial"] != key])


class AddAllowedDevice(_EntryEntity, TextEntity):
    """Type a Peplink serial number (optionally followed by a note) and press Enter."""

    _attr_name = "Allowed devices – add"
    _attr_icon = "mdi:account-plus"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min = 0
    _attr_native_max = 64
    _attr_native_value = ""

    def __init__(self, coordinator: Any) -> None:
        super().__init__(coordinator, "add_allowed_device")

    async def async_set_value(self, value: str) -> None:
        try:
            if not value.strip():
                return
            try:
                new = sfc.parse_serial_lines(value)
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            current = (self.coordinator.sfc_relay_access or {}).get("devices", [])
            known = {d["serial"] for d in current}
            devices = current + [d for d in new if d["serial"] not in known]
            await self._run(lambda: self.coordinator.async_sfc_set_relay_access(devices=devices),
                            f"allow {', '.join(d['serial'] for d in new)}")
        finally:
            self._attr_native_value = ""
            self.async_write_ha_state()


# ---- wiring --------------------------------------------------------------------

ROUTER: dict[str, list[Callable[[Any], Any]]] = {
    "select": [AddExitNodeSelect, RemoveExitNodeSelect, EntryNodeSelect],
}
NODE: dict[str, list[Callable[[Any, str], Any]]] = {
    "binary_sensor": [NodeConnected],
    "sensor": [NodeTunnelStatus, NodeTunnels] + [
        (lambda c, code, kind=kind: NodeRoutedSensor(c, code, kind)) for kind in sfc.KINDS],
    "select": [AddClient, RemoveClient, AddApp, RemoveApp, AddWifi, RemoveWifi],
    "text": [NewWifiName],
    "button": [RemoveExitNode],
}
ENTRY: dict[str, list[Callable[[Any], Any]]] = {
    "binary_sensor": [EntryConnected],
    "sensor": [EntryDevices],
    "select": [EntryNetworkAccess, EntryDeviceAccess, RemoveAllowedDevice],
    "text": [AddAllowedDevice],
}


def async_setup_platform(platform: str, coordinator: Any, entry: ConfigEntry,
                         async_add_entities: Callable) -> None:
    """Add this platform's SpeedFusion Connect entities, and those of exit nodes
    and the entry node as they appear."""
    if not coordinator.sfc_control:
        return
    async_add_entities([cls(coordinator) for cls in ROUTER.get(platform, [])])
    nodes: set[str] = set()
    entry_added = [False]

    @callback
    def _sync() -> None:
        configured = (coordinator.sfc_exit_nodes or {}).get("configured")
        if configured is not None:
            nodes.intersection_update(configured)  # a removed node's device is pruned
            new = [code for code in configured if code not in nodes]
            if new:
                nodes.update(new)
                async_add_entities([make(coordinator, code) for code in new
                                    for make in NODE.get(platform, [])])
        if coordinator.sfc_relay is not None:
            on = bool(coordinator.sfc_relay.get("node"))
            if on and not entry_added[0]:
                entry_added[0] = True
                async_add_entities([make(coordinator) for make in ENTRY.get(platform, [])])
            elif not on:
                entry_added[0] = False

    _sync()
    entry.async_on_unload(coordinator.async_add_listener(_sync))


@callback
def async_prune_devices(hass: HomeAssistant, entry: ConfigEntry, coordinator: Any) -> None:
    """Remove the device (and entities) of an exit node or entry node that is gone."""
    device_registry = dr.async_get(hass)
    configured = (coordinator.sfc_exit_nodes or {}).get("configured")
    relay = coordinator.sfc_relay
    node_prefix = f"{entry.entry_id}_sfcnode_"
    entry_id = f"{entry.entry_id}_sfcentry"
    for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id):
        for domain, ident in device.identifiers:
            if domain != DOMAIN:
                continue
            gone = (
                (configured is not None and ident.startswith(node_prefix)
                 and ident[len(node_prefix):] not in configured)
                or (relay is not None and ident == entry_id and not relay.get("node"))
                or (not coordinator.sfc_control and (ident.startswith(node_prefix) or ident == entry_id))
            )
            if gone:
                device_registry.async_remove_device(device.id)
                break
