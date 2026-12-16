"""Binary sensor platform for Peplink Router integration."""
from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import Any, Callable

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
    BinarySensorDeviceClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PeplinkDataUpdateCoordinator
from .const import DOMAIN
from .devices import sfc_node_device_info, wan_device_info

_LOGGER = logging.getLogger(__name__)


@dataclass
class PeplinkBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Class describing Peplink binary sensor entities."""

    value_fn: Callable[[dict], Any] | None = None
    icon: str | None = None


BINARY_SENSOR_TYPES: tuple[PeplinkBinarySensorEntityDescription, ...] = (
    PeplinkBinarySensorEntityDescription(
        key="connection_status",
        translation_key=None,
        name="Connection Status",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        value_fn=lambda x: x.get("message", "").startswith("Connected"),
        icon="mdi:network",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up Peplink binary sensors based on a config entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    
    entities = []
    
    # Get the WAN status data
    wan_status = coordinator.data.get("wan_status", {})
    wan_connections = wan_status.get("connection", [])
    
    # Add binary sensors for each WAN connection
    for connection in wan_connections:
        wan_id = str(connection.get("id", ""))
        wan_name = connection.get("name", f"WAN {wan_id}")
        
        # Skip disabled WANs
        if connection.get("enable") is False:
            continue
            
        device_info = wan_device_info(coordinator, connection)

        # Add all binary sensors
        for description in BINARY_SENSOR_TYPES:
            entities.append(
                PeplinkWANBinarySensor(
                    coordinator=coordinator,
                    description=description,
                    sensor_data=connection,
                    device_info=device_info,
                    wan_id=wan_id,
                )
            )
    
    async_add_entities(entities)

    # SpeedFusion profiles (exit nodes) come and go: add sensors for new ones
    # on the next poll; removed ones turn unavailable.
    known: set[str] = set()

    @callback
    def _add_speedfusion() -> None:
        current = (coordinator.data or {}).get("speedfusion") or {}
        known.intersection_update(current)  # removed nodes' devices are pruned; allow re-adding
        new = [k for k in current if k not in known]
        if new:
            known.update(new)
            async_add_entities(PeplinkSpeedFusionBinarySensor(coordinator, key) for key in new)

    _add_speedfusion()
    entry.async_on_unload(coordinator.async_add_listener(_add_speedfusion))


class PeplinkWANBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """Implementation of a Peplink WAN binary sensor."""

    entity_description: PeplinkBinarySensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: PeplinkDataUpdateCoordinator,
        description: PeplinkBinarySensorEntityDescription,
        sensor_data: dict[str, Any],
        device_info: DeviceInfo,
        wan_id: str,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator)

        self.entity_description = description
        self._initial_sensor_data = sensor_data  # Keep reference to initial data as fallback
        self._wan_id = wan_id  # Store WAN ID to find the right data in updates
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_wan{wan_id}_{description.key}_binary"
        self._attr_device_info = device_info
        
        # Set custom icon if provided
        if description.icon:
            self._attr_icon = description.icon

    @property
    def is_on(self):
        """Return true if the binary sensor is on."""
        if self.entity_description.value_fn is None:
            return None

        # Try to get fresh data from coordinator
        if self.coordinator.data:
            try:
                # For WAN sensors, get data from wan_status
                wan_status = self.coordinator.data.get("wan_status", {})
                connections = wan_status.get("connection", [])
                
                for connection in connections:
                    if str(connection.get("id", "")) == self._wan_id:
                        return self.entity_description.value_fn(connection)
            except Exception:
                # If anything goes wrong, fall back to initial data
                pass
                
        # Fall back to initial sensor data
        return self.entity_description.value_fn(self._initial_sensor_data)


class PeplinkSpeedFusionBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """On while a SpeedFusion VPN profile is connected (status CONNECTED)."""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator: PeplinkDataUpdateCoordinator, profile_id: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._profile_id = profile_id
        name = (self._profile() or {}).get("name") or f"Profile {profile_id}"
        self._attr_name = "Connected" if profile_id.startswith("sfc_") else f"SpeedFusion {name}"
        self._attr_unique_id = f"{entry_id}_speedfusion_{profile_id}_connected"
        # SpeedFusion Connect exit nodes and the relay sit with their controls.
        self._attr_device_info = (
            sfc_node_device_info(coordinator, profile_id) if profile_id.startswith("sfc_")
            else DeviceInfo(identifiers={(DOMAIN, entry_id)})
        )

    def _profile(self) -> dict[str, Any] | None:
        return ((self.coordinator.data or {}).get("speedfusion") or {}).get(self._profile_id)

    @property
    def available(self) -> bool:
        profile = self._profile()
        return super().available and profile is not None and profile.get("connected") is not None

    @property
    def is_on(self) -> bool | None:
        profile = self._profile()
        return profile.get("connected") if profile else None
