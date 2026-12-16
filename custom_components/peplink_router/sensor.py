"""Support for Peplink sensors."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass
import logging
from typing import Any, Callable
import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
    BinarySensorDeviceClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    UnitOfTemperature,
    UnitOfDataRate,
    UnitOfInformation,
    UnitOfTime,
    UnitOfLength,
    UnitOfSpeed,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
    DataUpdateCoordinator,
)
from homeassistant.util import dt as dt_util
from homeassistant.util.variance import ignore_variance
from homeassistant.config_entries import ConfigEntry

from . import PeplinkDataUpdateCoordinator
from .const import DOMAIN
from . import allowance as allowance_util
from . import wan_data
from . import clients as client_util
from . import speedfusion as speedfusion_util
from . import sfc as sfc_util
from . import wifi as wifi_util
from .devices import sfc_device_info, wan_device_info

_LOGGER = logging.getLogger(__name__)


@dataclass
class PeplinkSensorEntityDescription(SensorEntityDescription):
    """Class describing Peplink sensor entities."""

    value_fn: Callable[[dict], Any] | None = None
    icon: str | None = None
    # Per-WAN sensors: only create for WANs this returns True for.
    wan_filter: Callable[[dict], bool] | None = None
    # Per-WAN sensors: skip if the value is missing when the WAN is set up.
    require_value: bool = False
    attrs_fn: Callable[[dict], dict[str, Any]] | None = None


@dataclass
class PeplinkBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Class describing Peplink binary sensor entities."""

    value_fn: Callable[[dict], Any] | None = None
    icon: str | None = None


def _make_up_since() -> Callable[[Any], datetime.datetime | None]:
    """Per-entity 'up since' converter.

    The router reports uptime in whole seconds while we poll every few
    seconds, so now() - uptime wobbles by a second or two. ignore_variance
    keeps the previous timestamp unless it moves by more than a minute. Each
    sensor needs its own instance: a shared one keeps being overwritten by
    the other WANs' values, so the state changed on every poll.
    A WAN that is down reports uptime 0: no timestamp then.
    """
    stable = ignore_variance(
        lambda value: dt_util.utcnow() - datetime.timedelta(seconds=value),
        datetime.timedelta(minutes=1),
    )

    def convert(uptime: Any) -> datetime.datetime | None:
        if not isinstance(uptime, (int, float)) or uptime <= 0:
            return None
        return stable(uptime)

    return convert


SENSOR_TYPES: tuple[PeplinkSensorEntityDescription, ...] = (
    # System-level bandwidth sensors
    PeplinkSensorEntityDescription(
        key="system_download_rate",
        translation_key=None,
        name="System Download",
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda x: round(x.get("rx_rate") / 1_000_000, 2) if x.get("rx_rate") is not None else None,
        icon="mdi:download-network",
    ),
    PeplinkSensorEntityDescription(
        key="system_upload_rate",
        translation_key=None,
        name="System Upload",
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda x: round(x.get("tx_rate") / 1_000_000, 2) if x.get("tx_rate") is not None else None,
        icon="mdi:upload-network",
    ),
    # Device info sensors
    PeplinkSensorEntityDescription(
        key="device_serial_number",
        translation_key=None,
        name="Serial Number",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda x: x.get("serial_number"),
        icon="mdi:barcode",
    ),
    PeplinkSensorEntityDescription(
        key="device_name",
        translation_key=None,
        name="Device Name",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda x: x.get("name"),
        icon="mdi:label",
    ),
    PeplinkSensorEntityDescription(
        key="device_firmware_version",
        translation_key=None,
        name="Firmware Version",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda x: x.get("firmware_version"),
        icon="mdi:package-variant-closed",
    ),
    # WAN traffic sensors - these will be created dynamically per WAN
    PeplinkSensorEntityDescription(
        key="wan_download_rate",
        translation_key=None,
        name="Download",
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda x: round(x.get("rx_rate") / 1_000_000, 2) if x.get("rx_rate") is not None else None,
        icon="mdi:download-network",
    ),
    PeplinkSensorEntityDescription(
        key="wan_upload_rate",
        translation_key=None,
        name="Upload",
        native_unit_of_measurement=UnitOfDataRate.MEGABITS_PER_SECOND,
        device_class=SensorDeviceClass.DATA_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda x: round(x.get("tx_rate") / 1_000_000, 2) if x.get("tx_rate") is not None else None,
        icon="mdi:upload-network",
    ),
    PeplinkSensorEntityDescription(
        key="wan_type",
        translation_key=None,
        name="Type",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        value_fn=lambda x: _translate_wan_type(x.get("type")),
        icon="mdi:lan",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PeplinkSensorEntityDescription(
        key="wan_name",
        translation_key=None,
        name="Name",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        value_fn=lambda x: x.get("name"),
        icon="mdi:tag",
    ),
    PeplinkSensorEntityDescription(
        key="wan_ip",
        translation_key=None,
        name="IP Address",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        value_fn=lambda x: x.get("ip"),
        icon="mdi:ip-network",
    ),
    PeplinkSensorEntityDescription(
        key="wan_up_since",
        translation_key=None,
        name="Up Since",
        native_unit_of_measurement=None,
        device_class=SensorDeviceClass.TIMESTAMP,
        state_class=None,
        # Calculate the "up since" timestamp by subtracting uptime from current time
        # Placeholder: PeplinkWANSensor gives each Up Since sensor its own
        # converter (see _make_up_since).
        value_fn=lambda x: x.get("uptime"),
        icon="mdi:clock-start",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # WiFi specific sensors for WiFi WAN connections
    PeplinkSensorEntityDescription(
        key="wifi_signal_strength",
        translation_key=None,
        name="WiFi Signal Strength",
        native_unit_of_measurement="dBm",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda x: (wan_data.wifi(x).get("signal") or {}).get("strength"),
        icon="mdi:wifi-strength-4",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PeplinkSensorEntityDescription(
        key="wifi_ssid",
        translation_key=None,
        name="WiFi SSID",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        value_fn=lambda x: wan_data.wifi(x).get("ssid"),
        icon="mdi:wifi",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PeplinkSensorEntityDescription(
        key="wifi_bssid",
        translation_key=None,
        name="WiFi BSSID",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=None,
        value_fn=lambda x: wan_data.wifi(x).get("bssid"),
        icon="mdi:wifi-marker",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PeplinkSensorEntityDescription(
        key="wifi_channel",
        translation_key=None,
        name="WiFi Channel",
        native_unit_of_measurement=None,
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda x: wan_data.wifi(x).get("channel"),
        icon="mdi:wifi-settings",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    # GPS Location sensors
    PeplinkSensorEntityDescription(
        key="heading",
        translation_key=None,
        name="Heading",
        native_unit_of_measurement="°",
        device_class=None,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda x: x.get('heading'),
        icon="mdi:compass",
    ),
    PeplinkSensorEntityDescription(
        key="speed",
        translation_key=None,
        name="Speed",
        native_unit_of_measurement=UnitOfSpeed.METERS_PER_SECOND,
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda x: x.get('speed'),
        icon="mdi:speedometer",
    ),
    PeplinkSensorEntityDescription(
        key="altitude",
        translation_key=None,
        name="Altitude",
        native_unit_of_measurement=UnitOfLength.METERS,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda x: x.get('altitude'),
        icon="mdi:arrow-up-bold",
    ),
)


# Per-WAN status and cellular sensors (read from status.wan.connection).
WAN_STATUS_SENSOR_TYPES: tuple[PeplinkSensorEntityDescription, ...] = (
    PeplinkSensorEntityDescription(
        key="status_led",
        name="Status",
        device_class=SensorDeviceClass.ENUM,
        options=wan_data.STATUS_LED_OPTIONS,
        value_fn=wan_data.status_led,
        icon="mdi:led-on",
    ),
    PeplinkSensorEntityDescription(
        key="priority",
        name="Priority",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=wan_data.priority,  # None (unknown) while the WAN is disabled
        icon="mdi:sort-numeric-ascending",
    ),
    # Routing mode is a select (select.py), so it can be changed.
    # WiFi WAN sensors (descriptions above, were never created before)
    *(d for d in SENSOR_TYPES if d.key.startswith("wifi_")),
    # Cellular
    PeplinkSensorEntityDescription(
        key="cellular_signal_level",
        name="Signal Level",
        native_unit_of_measurement="bars",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=wan_data.signal_level,
        wan_filter=wan_data.is_cellular,
        icon="mdi:signal-cellular-3",
    ),
    PeplinkSensorEntityDescription(
        key="cellular_rsrp",
        name="RSRP",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: wan_data.band_signal(c, "rsrp"),
        wan_filter=wan_data.is_cellular,
        require_value=True,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PeplinkSensorEntityDescription(
        key="cellular_rsrq",
        name="RSRQ",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: wan_data.band_signal(c, "rsrq"),
        wan_filter=wan_data.is_cellular,
        require_value=True,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PeplinkSensorEntityDescription(
        key="cellular_sinr",
        name="SINR",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: wan_data.band_signal(c, "sinr"),
        wan_filter=wan_data.is_cellular,
        require_value=True,
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PeplinkSensorEntityDescription(
        key="cellular_rssi",
        name="RSSI",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: wan_data.band_signal(c, "rssi"),
        wan_filter=wan_data.is_cellular,
        require_value=True,  # 5G NR bands don't report RSSI
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PeplinkSensorEntityDescription(
        key="cellular_carrier",
        name="Carrier",
        value_fn=wan_data.carrier,
        wan_filter=wan_data.is_cellular,
        icon="mdi:radio-tower",
    ),
    PeplinkSensorEntityDescription(
        key="cellular_technology",
        name="Network Type",
        value_fn=wan_data.technology,
        wan_filter=wan_data.is_cellular,
        icon="mdi:signal-5g",
    ),
    PeplinkSensorEntityDescription(
        key="cellular_band",
        name="Band",
        value_fn=lambda c: (wan_data.band_names(c) or [None])[0],
        attrs_fn=lambda c: {
            "bands": wan_data.band_names(c),
            "carrier_aggregation": wan_data.cellular(c).get("carrierAggregation"),
        },
        wan_filter=wan_data.is_cellular,
        icon="mdi:antenna",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PeplinkSensorEntityDescription(
        key="cellular_active_sim",
        name="Active SIM",
        value_fn=wan_data.active_sim,
        wan_filter=wan_data.is_cellular,
        icon="mdi:sim",
        entity_category=EntityCategory.DIAGNOSTIC,
    ),
    PeplinkSensorEntityDescription(
        key="cellular_modem_temperature",
        name="Modem Temperature",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: c.get("modemTemperature"),
        wan_filter=wan_data.is_cellular,
        require_value=True,
        icon="mdi:thermometer",
    ),
    PeplinkSensorEntityDescription(
        key="cellular_roaming",
        name="Roaming",
        value_fn=wan_data.roaming,
        wan_filter=wan_data.is_cellular,
        require_value=True,
        icon="mdi:earth",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Peplink sensors."""
    coordinator = hass.data[DOMAIN][config_entry.entry_id]["coordinator"]

    entities = []

    # Add system-level bandwidth sensors
    if coordinator.data.get("traffic_stats", {}).get("stats"):
        raw_traffic_data = coordinator.data["traffic_stats"]["stats"]
        # Create system download/upload sensors
        for description in SENSOR_TYPES:
            if description.key in ["system_download_rate", "system_upload_rate"]:
                # Prepare system-level traffic data
                system_traffic_data = {
                    "rx_rate": 0,
                    "tx_rate": 0,
                }
                # Sum up all WAN interfaces data
                for wan in raw_traffic_data:
                    system_traffic_data["rx_rate"] += wan.get("rx_rate", 0)
                    system_traffic_data["tx_rate"] += wan.get("tx_rate", 0)
                
                entities.append(
                    PeplinkSensor(
                        coordinator=coordinator,
                        description=description,
                        sensor_data=system_traffic_data,
                    )
                )

    # Add device info sensors
    # The coordinator stores device info flat under "device_info".
    device_info = coordinator.data.get("device_info", {})
    if device_info:
        for description in SENSOR_TYPES:
            if description.key.startswith("device_"):
                entities.append(
                    PeplinkSensor(
                        coordinator=coordinator,
                        description=description,
                        sensor_data=device_info,
                    )
                )

    # Connected clients: count of active clients, full list as an attribute.
    entities.append(PeplinkConnectedClientsSensor(coordinator))
    if coordinator.sfc_control:
        entities += [PeplinkSfcExitNodesSensor(coordinator), PeplinkSfcEntryNodeSensor(coordinator)]
        entities += [PeplinkSfcRoutedSensor(coordinator, kind) for kind in sfc_util.KINDS]
    entities.extend(
        PeplinkSimPrioritySensor(coordinator, conn)
        for conn in coordinator.data.get("wan_status", {}).get("connection", [])
        if wan_data.is_cellular(conn)
    )

    # Wi-Fi WAN scan results and last join result.
    for conn in coordinator.data.get("wan_status", {}).get("connection", []):
        if wan_data.is_wifi(conn):
            entities.append(PeplinkWifiNetworksSensor(coordinator, conn))
            entities.append(PeplinkWifiJoinResultSensor(coordinator, conn))
            entities.append(PeplinkWifiSavedSensor(coordinator, conn))

    # Per-WAN sensors: one sub-device per WAN reported by status.wan.connection
    # (disabled WANs included), traffic sensors where traffic stats exist.
    wan_connections = coordinator.data.get("wan_status", {}).get("connection", [])
    wan_stats = {
        str(stat.get("wan_id")): stat
        for stat in coordinator.data.get("traffic_stats", {}).get("stats", [])
    }

    def _wan_copy(description: PeplinkSensorEntityDescription, key: str) -> PeplinkSensorEntityDescription:
        return PeplinkSensorEntityDescription(
            key=key,
            translation_key=description.translation_key,
            name=description.name,
            native_unit_of_measurement=description.native_unit_of_measurement,
            device_class=description.device_class,
            state_class=description.state_class,
            entity_category=description.entity_category,
            options=description.options,
            icon=description.icon,
            value_fn=description.value_fn,
            attrs_fn=description.attrs_fn,
        )

    for wan_connection in wan_connections:
        wan_id = str(wan_connection.get("id"))
        device_info = wan_device_info(coordinator, wan_connection)

        def _add(description: PeplinkSensorEntityDescription, data: dict) -> None:
            entities.append(
                PeplinkWANSensor(
                    coordinator=coordinator,
                    description=description,
                    sensor_data=data,
                    device_info=device_info,
                    wan_id=wan_id,
                )
            )

        # Traffic rates
        if wan_id in wan_stats:
            for description in SENSOR_TYPES:
                if description.key in ("wan_download_rate", "wan_upload_rate"):
                    _add(_wan_copy(description, description.key.replace("wan_", "")), wan_stats[wan_id])

        # Message, name, type, IP, up since
        _add(
            PeplinkSensorEntityDescription(
                key="message",
                name="Message",
                value_fn=lambda x: x.get("message"),
                icon="mdi:network",
            ),
            wan_connection,
        )
        for description in SENSOR_TYPES:
            if not description.key.startswith("wan_") or description.key in (
                "wan_download_rate", "wan_upload_rate", "wan_up_since",
            ):
                continue
            _add(_wan_copy(description, description.key.replace("wan_", "")), wan_connection)
        if "uptime" in wan_connection:
            up_since = next(d for d in SENSOR_TYPES if d.key == "wan_up_since")
            _add(_wan_copy(up_since, "up_since"), wan_connection)

        # Status, priority, routing mode, Wi-Fi and cellular
        for description in WAN_STATUS_SENSOR_TYPES:
            if description.key.startswith("wifi_") and not wan_data.is_wifi(wan_connection):
                continue
            if description.wan_filter and not description.wan_filter(wan_connection):
                continue
            if description.require_value and description.value_fn(wan_connection) is None:
                continue
            _add(_wan_copy(description, description.key), wan_connection)

        # Bandwidth Allowance Monitor: one set per monitor switched on (one
        # per SIM on cellular WANs). Monitors switched on later appear after
        # a reload.
        monitors = coordinator.data.get("allowance", {}).get(wan_id, {})
        for sim_id, monitor in monitors.items():
            if monitor.get("enable"):
                entities.extend(
                    PeplinkAllowanceSensor(coordinator, wan_connection, sim_id, kind)
                    for kind in ALLOWANCE_KINDS
                )

    # Add GPS location sensors
    location_info = coordinator.data.get("location_info", {})
    has_gps = location_info.get("gps", False)
    _LOGGER.debug("GPS capability check: %s (has_gps=%s)", location_info, has_gps)
    
    if has_gps:
        location_data = location_info.get("location", {})
        if location_data:
            for description in SENSOR_TYPES:
                if description.key in ["heading", "speed", "altitude"]:
                    entities.append(
                        PeplinkSensor(
                            coordinator=coordinator,
                            description=description,
                            sensor_data=location_data,
                        )
                    )
            _LOGGER.debug("Added GPS sensors for heading, speed, and altitude")
        else:
            _LOGGER.debug("Router has GPS capability but no valid location data")
    else:
        _LOGGER.debug("Router does not have GPS capability - skipping GPS sensors")

    # Add all entities
    async_add_entities(entities)

    # SpeedFusion profiles (exit nodes) come and go: add sensors for new ones
    # on the next poll; removed ones turn unavailable.
    known: set[str] = set()

    @callback
    def _add_speedfusion() -> None:
        # Site-to-site profiles only: SpeedFusion Connect exit nodes and the
        # entry node are shown by the SpeedFusion Connect device's sensors.
        current = [k for k in ((coordinator.data or {}).get("speedfusion") or {})
                   if not k.startswith("sfc_")]
        new = [k for k in current if k not in known]
        if new:
            known.update(new)
            async_add_entities(PeplinkSpeedFusionStatusSensor(coordinator, k) for k in new)

    _add_speedfusion()
    config_entry.async_on_unload(coordinator.async_add_listener(_add_speedfusion))


class PeplinkSensor(CoordinatorEntity, SensorEntity):
    """Implementation of a Peplink sensor."""

    entity_description: PeplinkSensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: PeplinkDataUpdateCoordinator,
        description: PeplinkSensorEntityDescription,
        sensor_data: dict[str, Any],
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)

        self.entity_description = description
        self._sensor_data_key = None
        self._sensor_data_id = None
        
        # Store identifiers to find data in coordinator updates
        if description.key.startswith("device_"):
            self._sensor_data_key = "device_info"
        elif description.key in ["heading", "speed", "altitude"]:
            self._sensor_data_key = "location_info"
            
        # Keep a reference to the initial data as fallback
        self._initial_sensor_data = sensor_data
        
        # Config entry ID prefix: stable across IP and router-name changes
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{description.key}"
        
        # Use the device name from API if available, otherwise fallback to IP
        device_name = coordinator.device_name or f"Peplink {coordinator.host}"
        
        # Create model string with available info
        model_string = coordinator.model or "Router"
        if coordinator.product_code and coordinator.hardware_revision:
            model_string = f"{model_string} ({coordinator.product_code} HW {coordinator.hardware_revision})"
        elif coordinator.product_code:
            model_string = f"{model_string} ({coordinator.product_code})"
        elif coordinator.hardware_revision:
            model_string = f"{model_string} (HW {coordinator.hardware_revision})"
        
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.config_entry.entry_id)},
            manufacturer="Peplink",
            model=model_string,
            name=device_name,
            sw_version=coordinator.firmware,
        )
        # Set custom icon if provided
        if description.icon:
            self._attr_icon = description.icon

    @property
    def native_value(self) -> StateType:
        """Return the state of the sensor."""
        value = None
        
        if self.coordinator.data:
            # Handle location data differently
            if self.entity_description.key in ["heading", "speed", "altitude"]:
                location_data = self.coordinator.data.get("location_info", {}).get("location", {})
                if location_data and self.entity_description.value_fn:
                    value = self.entity_description.value_fn(location_data)
            # Handle system-level bandwidth sensors
            elif self.entity_description.key.startswith("system_") and self.entity_description.key in ["system_download_rate", "system_upload_rate"]:
                raw_traffic_data = self.coordinator.data.get("traffic_stats", {}).get("stats", [])
                if raw_traffic_data and self.entity_description.value_fn:
                    # Prepare system-level traffic data
                    system_traffic_data = {
                        "rx_rate": 0,
                        "tx_rate": 0,
                    }
                    # Sum up all WAN interfaces data
                    for wan in raw_traffic_data:
                        system_traffic_data["rx_rate"] += wan.get("rx_rate", 0)
                        system_traffic_data["tx_rate"] += wan.get("tx_rate", 0)

                    value = self.entity_description.value_fn(system_traffic_data)
            # Check if we need to extract from a specific data category
            elif self._sensor_data_key:
                # Handle device info
                if self._sensor_data_key == "device_info":
                    device_info = self.coordinator.data.get("device_info", {})
                    if device_info and self.entity_description.value_fn:
                        value = self.entity_description.value_fn(device_info)
            # Handle sensors with no specific data category
            elif self.entity_description.value_fn:
                value = self.entity_description.value_fn(self._initial_sensor_data)
        
        # Fallback to initial data if no value found
        if value is None and self.entity_description.value_fn:
            value = self.entity_description.value_fn(self._initial_sensor_data)
            
        return value


class PeplinkWANSensor(CoordinatorEntity, SensorEntity):
    """Implementation of a Peplink WAN sensor."""

    entity_description: PeplinkSensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: PeplinkDataUpdateCoordinator,
        description: PeplinkSensorEntityDescription,
        sensor_data: dict[str, Any],
        device_info: DeviceInfo,
        wan_id: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)

        self.entity_description = description
        self._wan_id = str(wan_id)
        if description.key == "up_since":
            up_since = _make_up_since()
            self.entity_description = dataclasses.replace(
                description, value_fn=lambda x: up_since(x.get("uptime"))
            )
        # Keep reference to initial data
        self._initial_sensor_data = sensor_data
        
        # Config entry ID prefix: stable across IP and router-name changes
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_wan{wan_id}_{description.key}"
        
        # Use the device name from API if available, otherwise fallback to IP
        device_name = coordinator.device_name or f"Peplink {coordinator.host}"
        
        self._attr_device_info = device_info
        
        # Add extra attributes for IP sensor
        self._extra_attrs = {}
        if description.key == "ip" and sensor_data:
            self._extra_attrs = {
                "gateway": sensor_data.get("gateway"),
                "dns": sensor_data.get("dns", []),
                "mask": sensor_data.get("mask"),
            }
            
        # Set custom icon if provided
        if description.icon:
            self._attr_icon = description.icon

    @property
    def native_value(self):
        """Return the state of the sensor."""
        if self.entity_description.value_fn is None:
            return None

        # Check if we're dealing with traffic rate sensors
        is_traffic_sensor = self.entity_description.key in ["download_rate", "upload_rate"]
        
        # Try to get fresh data from coordinator
        if self.coordinator.data:
            try:
                if is_traffic_sensor:
                    # For traffic sensors, get data from traffic_stats
                    stats = self.coordinator.data.get("traffic_stats", {}).get("stats", [])
                    for stat in stats:
                        if str(stat.get("wan_id", "")) == self._wan_id:
                            return self.entity_description.value_fn(stat)
                else:
                    # For other WAN sensors, get data from wan_status
                    wan_status = self.coordinator.data.get("wan_status", {})
                    connections = wan_status.get("connection", [])  # Use the correct key based on setup_entry
                    
                    for connection in connections:
                        if str(connection.get("id", "")) == self._wan_id:
                            # Update extra attributes if needed
                            if self.entity_description.key == "ip":
                                self._extra_attrs = {
                                    "gateway": connection.get("gateway"),
                                    "dns": connection.get("dns", []),
                                    "mask": connection.get("mask"),
                                }
                            return self.entity_description.value_fn(connection)
            except Exception:
                # If anything goes wrong, fall back to initial data
                pass
                
        # Fall back to initial sensor data
        return self.entity_description.value_fn(self._initial_sensor_data)
        
    def _connection(self) -> dict[str, Any] | None:
        """This WAN's current status.wan.connection object."""
        for connection in (self.coordinator.data or {}).get("wan_status", {}).get("connection", []):
            if str(connection.get("id", "")) == self._wan_id:
                return connection
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return entity specific state attributes."""
        if self.entity_description.attrs_fn:
            connection = self._connection() or self._initial_sensor_data
            return self.entity_description.attrs_fn(connection)
        return self._extra_attrs


class PeplinkConnectedClientsSensor(CoordinatorEntity, SensorEntity):
    """Number of active clients; the client list is in the 'clients' attribute.

    The list is kept out of the recorder so it doesn't bloat the database.
    """

    _attr_has_entity_name = True
    _attr_name = "Connected Clients"
    _attr_icon = "mdi:devices"
    _attr_native_unit_of_measurement = "clients"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"clients"})

    def __init__(self, coordinator: PeplinkDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_connected_clients"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry_id)})

    def _clients(self) -> list[dict[str, Any]]:
        return ((self.coordinator.data or {}).get("clients") or {}).get("client", [])

    @property
    def native_value(self) -> int:
        return sum(1 for c in self._clients() if client_util.is_active(c))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"clients": client_util.active_summaries(self._clients())}


class PeplinkWifiNetworksSensor(CoordinatorEntity, SensorEntity):
    """Networks found by the last scan (count; list in 'networks')."""

    _attr_has_entity_name = True
    _attr_name = "Nearby Networks"
    _attr_icon = "mdi:wifi-marker"
    _attr_native_unit_of_measurement = "networks"
    _unrecorded_attributes = frozenset({"networks"})

    def __init__(self, coordinator: PeplinkDataUpdateCoordinator, conn: dict[str, Any]) -> None:
        super().__init__(coordinator)
        self._wan_id = str(conn.get("id"))
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_wan{self._wan_id}_wifi_networks"
        self._attr_device_info = wan_device_info(coordinator, conn)

    @property
    def native_value(self) -> int | None:
        nets = self.coordinator.wifi_networks.get(self._wan_id)
        return None if nets is None else len(nets)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        scanned = self.coordinator.wifi_scanned_at.get(self._wan_id)
        current_ssid = None
        for conn in (self.coordinator.data or {}).get("wan_status", {}).get("connection", []):
            if str(conn.get("id")) == self._wan_id and str(conn.get("message", "")).startswith("Connected"):
                current_ssid = wan_data.wifi(conn).get("ssid")
        nets = wifi_util.mark_connected(
            self.coordinator.wifi_networks.get(self._wan_id, []), current_ssid
        )
        return {
            "networks": [{k: v for k, v in n.items() if k != "bssid"} for n in nets],
            "last_scan": scanned.isoformat() if scanned else None,
        }


class PeplinkWifiJoinResultSensor(CoordinatorEntity, SensorEntity):
    """Outcome of the last join on this Wi-Fi WAN (Connected, Wrong password...)."""

    _attr_has_entity_name = True
    _attr_name = "Last Join Result"
    _attr_icon = "mdi:wifi-check"

    def __init__(self, coordinator: PeplinkDataUpdateCoordinator, conn: dict[str, Any]) -> None:
        super().__init__(coordinator)
        self._wan_id = str(conn.get("id"))
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_wan{self._wan_id}_wifi_join_result"
        self._attr_device_info = wan_device_info(coordinator, conn)

    @property
    def native_value(self) -> str | None:
        return wifi_util.result_text(self.coordinator.wifi_results.get(self._wan_id))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        result = self.coordinator.wifi_results.get(self._wan_id) or {}
        return {k: result.get(k) for k in ("ssid", "result", "message", "timestamp") if k in result}


class PeplinkWifiSavedSensor(CoordinatorEntity, SensorEntity):
    """Networks saved on the router for this Wi-Fi WAN (count; list in 'networks').

    Each entry: ssid, security type, auto_connect, priority (router order).
    Passwords are never exposed.
    """

    _attr_has_entity_name = True
    _attr_name = "Saved Networks"
    _attr_icon = "mdi:wifi-lock"
    _attr_native_unit_of_measurement = "networks"

    def __init__(self, coordinator: PeplinkDataUpdateCoordinator, conn: dict[str, Any]) -> None:
        super().__init__(coordinator)
        self._wan_id = str(conn.get("id"))
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_wan{self._wan_id}_wifi_saved"
        self._attr_device_info = wan_device_info(coordinator, conn)

    @property
    def native_value(self) -> int | None:
        saved = self.coordinator.wifi_saved.get(self._wan_id)
        return None if saved is None else len(saved)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"networks": self.coordinator.wifi_saved.get(self._wan_id, [])}


def _translate_wan_type(wan_type: str) -> str | None:
    """Translate WAN type to more user-friendly format."""
    return wan_data.type_label(wan_type)


# Bandwidth Allowance Monitor: kind -> (name, icon)
ALLOWANCE_KINDS = {
    "usage": ("Allowance Usage", "mdi:chart-donut"),
    "limit": ("Allowance Limit", "mdi:gauge-full"),
    "percent": ("Allowance Used", "mdi:percent"),
    "reset": ("Allowance Reset", "mdi:calendar-refresh"),
}


class PeplinkAllowanceSensor(CoordinatorEntity, SensorEntity):
    """One value of a WAN's (or a cellular SIM's) Bandwidth Allowance Monitor.

    Usage and limit are data sizes in the router's unit, which counts in
    powers of 1024 (shown in GiB, so a 200 GB limit reads 200); "used" is usage as a % of the limit; "reset" is the
    next day the monthly cycle restarts, from the router's start day.
    Unavailable while the monitor is switched off on the router.
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: PeplinkDataUpdateCoordinator,
        conn: dict[str, Any],
        sim_id: str,
        kind: str,
    ) -> None:
        super().__init__(coordinator)
        self._wan_id = str(conn.get("id"))
        self._sim_id = sim_id
        self._kind = kind
        name, icon = ALLOWANCE_KINDS[kind]
        prefix = allowance_util.sim_label(sim_id)
        self._attr_name = f"{prefix} {name}" if prefix else name
        self._attr_icon = icon
        sim_part = f"_sim{sim_id}" if sim_id else ""
        self._attr_unique_id = (
            f"{coordinator.config_entry.entry_id}_wan{self._wan_id}_allowance{sim_part}_{kind}"
        )
        self._attr_device_info = wan_device_info(coordinator, conn)
        if kind in ("usage", "limit"):
            self._attr_device_class = SensorDeviceClass.DATA_SIZE
            self._attr_suggested_unit_of_measurement = UnitOfInformation.GIBIBYTES
            self._attr_suggested_display_precision = 2
            if kind == "usage":
                # Counts up through the cycle, back to 0 at the reset.
                self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        elif kind == "percent":
            self._attr_native_unit_of_measurement = PERCENTAGE
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_suggested_display_precision = 1
        else:
            self._attr_device_class = SensorDeviceClass.DATE

    def _monitor(self) -> dict[str, Any] | None:
        monitors = (self.coordinator.data or {}).get("allowance", {}).get(self._wan_id, {})
        monitor = monitors.get(self._sim_id)
        return monitor if monitor and monitor.get("enable") else None

    @property
    def available(self) -> bool:
        monitor = self._monitor()
        if not super().available or monitor is None:
            return False
        # A data size is meaningless without a unit we know.
        return self._kind not in ("usage", "limit") or allowance_util.unit(monitor) is not None

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self._kind in ("usage", "limit"):
            monitor = self._monitor()
            return allowance_util.unit(monitor) if monitor else None
        return super().native_unit_of_measurement

    @property
    def native_value(self) -> Any:
        monitor = self._monitor()
        if monitor is None:
            return None
        if self._kind in ("usage", "limit"):
            return monitor.get(self._kind)
        if self._kind == "percent":
            return allowance_util.percent_used(monitor)
        return allowance_util.next_reset(monitor.get("start"), dt_util.now().date())

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self._kind != "reset":
            return None
        monitor = self._monitor() or {}
        return {"start_day": monitor.get("start")}


class PeplinkSpeedFusionStatusSensor(CoordinatorEntity, SensorEntity):
    """Status of one SpeedFusion VPN profile (status.pepvpn).

    start -> authen -> tunnel -> route -> connected; conflict means a route
    clash with a peer. Peers are listed in the 'peers' attribute.
    """

    _attr_has_entity_name = True
    _attr_icon = "mdi:vpn"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(speedfusion_util.STATUSES)
    _unrecorded_attributes = frozenset({"peers", "apps", "wifi", "clients"})

    def __init__(self, coordinator: PeplinkDataUpdateCoordinator, profile_id: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._profile_id = profile_id
        name = (self._profile() or {}).get("name") or f"Profile {profile_id}"
        # On its own exit-node device the device name says which node it is.
        self._attr_name = f"SpeedFusion {name} Status"
        self._attr_unique_id = f"{entry_id}_speedfusion_{profile_id}_status"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry_id)})

    def _profile(self) -> dict[str, Any] | None:
        return ((self.coordinator.data or {}).get("speedfusion") or {}).get(self._profile_id)

    @property
    def available(self) -> bool:
        return super().available and self._profile() is not None

    @property
    def native_value(self) -> str | None:
        profile = self._profile()
        return profile.get("status") if profile else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        profile = self._profile() or {}
        attrs: dict[str, Any] = {
            "type": profile.get("type"),
            "peer_count": profile.get("peer_count"),
            "connected_peers": profile.get("connected_peers"),
            "peers": profile.get("peers", []),
        }
        code = profile.get("city_code")
        routing = getattr(self.coordinator, "sfc_routing", None)
        if code and routing is not None:
            # What goes out through this exit node (SpeedFusion Connect controls on).
            services = routing.get("services", {})
            names = {
                client_util.norm_mac(c["mac"]): client_util.client_name(c) or c["mac"]
                for c in ((self.coordinator.data or {}).get("clients") or {}).get("client", [])
                if client_util.is_mac(c.get("mac"))
            }
            attrs["apps"] = [services.get(s, s) for s, c in routing.get("saas", {}).items() if c == code]
            attrs["wifi"] = [s for s, v in routing.get("accessPoint", {}).items() if v.get("code") == code]
            attrs["clients"] = [names.get(m, m) for m, c in routing.get("client", {}).items() if c == code]
        return attrs


class PeplinkSimPrioritySensor(CoordinatorEntity, SensorEntity):
    """SIM priority of a cellular WAN, e.g. "SpeedFusion Connect 5G → SIM 1 + SIM 2".

    Read only, from the WAN config (re-read every 10 minutes). SIMs joined by
    "+" share a priority group; disabled sources are in 'disabled'.
    """

    _attr_has_entity_name = True
    _attr_name = "SIM Priority"
    _attr_icon = "mdi:sim"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: PeplinkDataUpdateCoordinator, conn: dict[str, Any]) -> None:
        super().__init__(coordinator)
        self._wan_id = str(conn.get("id"))
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_wan{self._wan_id}_sim_priority"
        self._attr_device_info = wan_device_info(coordinator, conn)

    def _priority(self) -> dict[str, Any] | None:
        return self.coordinator.sim_priority.get(self._wan_id)

    @property
    def available(self) -> bool:
        return super().available and self._priority() is not None

    @property
    def native_value(self) -> str | None:
        priority = self._priority()
        return priority.get("summary") if priority else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        priority = self._priority() or {}
        return {
            "scheme": priority.get("scheme"),
            "groups": priority.get("groups", []),
            "disabled": priority.get("disabled", []),
        }



# ---- SpeedFusion Connect device (option sfc_control) -------------------------


class _PeplinkSfcSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: PeplinkDataUpdateCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_sfcui_{key}"
        self._attr_device_info = sfc_device_info(coordinator)

    def _configured(self) -> dict[str, Any]:
        return (self.coordinator.sfc_exit_nodes or {}).get("configured", {})


class PeplinkSfcExitNodesSensor(_PeplinkSfcSensor):
    """Active exit nodes A-Z ("None" without any), each with its tunnel status."""

    _attr_name = "Exit nodes"
    _attr_icon = "mdi:map-marker-path"

    def __init__(self, coordinator: PeplinkDataUpdateCoordinator) -> None:
        super().__init__(coordinator, "exit_nodes")

    def _summary(self) -> tuple[str, dict[str, Any]]:
        return sfc_util.active_summary(
            self.coordinator.sfc_exit_nodes, None,
            (self.coordinator.data or {}).get("speedfusion") or {},
        )

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.sfc_exit_nodes is not None

    @property
    def native_value(self) -> str:
        return self._summary()[0]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs = self._summary()[1]
        attrs.pop("relay", None)
        attrs.pop("relay_status", None)
        return attrs


class PeplinkSfcEntryNodeSensor(_PeplinkSfcSensor):
    """The entry node (relay mode): its location or "None", with access settings
    and the remote devices connected through it."""

    _attr_name = "Entry node"
    _attr_icon = "mdi:transit-connection-variant"
    _unrecorded_attributes = frozenset({"connected_devices", "allowed_devices"})

    def __init__(self, coordinator: PeplinkDataUpdateCoordinator) -> None:
        super().__init__(coordinator, "entry_node")

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.sfc_relay is not None

    @property
    def native_value(self) -> str:
        node = (self.coordinator.sfc_relay or {}).get("node")
        return node["label"] if node else sfc_util.NONE

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        node = (self.coordinator.sfc_relay or {}).get("node")
        if not node:
            return {}
        access = self.coordinator.sfc_relay_access or {}
        tunnel = ((self.coordinator.data or {}).get("speedfusion") or {}).get("sfc_relay") or {}
        return {
            "status": tunnel.get("status"),
            "network_access": access.get("network"),
            "device_access": access.get("device"),
            "allowed_devices": access.get("devices", []),
            "connected_count": len(self.coordinator.sfc_relay_incoming),
            "connected_devices": self.coordinator.sfc_relay_incoming,
        }


_ROUTED_NAMES = {"client": "Routed clients", "saas": "Routed apps", "accessPoint": "Routed Wi-Fi networks"}
_ROUTED_ICONS = {"client": "mdi:laptop", "saas": "mdi:apps", "accessPoint": "mdi:wifi-lock"}


class PeplinkSfcRoutedSensor(_PeplinkSfcSensor):
    """How many clients, apps or SFC Wi-Fi networks go through an exit node;
    the list, each with its exit node, in 'routed'."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"routed"})

    def __init__(self, coordinator: PeplinkDataUpdateCoordinator, kind: str) -> None:
        super().__init__(coordinator, f"routed_{kind.lower()}")
        self._kind = kind
        self._attr_name = _ROUTED_NAMES[kind]
        self._attr_icon = _ROUTED_ICONS[kind]

    def _names(self) -> dict[str, str]:
        routing = self.coordinator.sfc_routing or {}
        if self._kind == "client":
            return self.coordinator.sfc_client_labels()
        if self._kind == "saas":
            return routing.get("services", {})
        return {ssid: ssid for ssid in routing.get("accessPoint", {})}

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.sfc_routing is not None

    @property
    def native_value(self) -> int:
        return len((self.coordinator.sfc_routing or {}).get(self._kind) or {})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"routed": sfc_util.routed_list(
            self._kind, self.coordinator.sfc_routing or {}, self._names(), self._configured())}
