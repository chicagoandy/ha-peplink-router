"""The Peplink Router integration."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import timedelta
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    Platform,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import allowance as allowance_util
from . import speedfusion as speedfusion_util
from . import sims as sim_util
from . import sfc as sfc_util
from . import sfc_entities
from . import clients as client_util
from . import wan_data
from . import wifi as wifi_util
from .const import (
    DOMAIN,
    EVENT_NEW_CLIENT,
    CONF_POLL_FREQUENCY,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_SFC_CONTROL,
    CONF_MAC,
    API_CLIENT_NAME,
    DEFAULT_POLL_FREQUENCY,
    SCAN_INTERVAL,
)
from .peplink_api import PeplinkAPI, PeplinkAuthFailed, PeplinkCommandError, router_unique_id

_LOGGER = logging.getLogger(__name__)

# Seconds between Bandwidth Allowance Monitor reads.
ALLOWANCE_INTERVAL = 300

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.DEVICE_TRACKER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@callback
def _async_remove_old_sfc_entities(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove SpeedFusion Connect entities and devices of 1.7.0b1-b4.

    b1/b2 had per-item selects and buttons (unique IDs "<entry>_sfc_..."),
    b3 a device per exit node ("<entry>_sfc_<code>") and per-node status
    entities ("<entry>_speedfusion_sfc_..."), b4 one SpeedFusion Connect device
    ("<entry>_sfc", entities "<entry>_sfcui_..."). Now exit and entry nodes
    are devices "<entry>_sfcnode_<code>" and "<entry>_sfcentry".
    """
    entity_registry = er.async_get(hass)
    # b5-b7 treated the tunnels of an exit node with several ("SFC-ATL (1)",
    # "SFC-ATL (2 - tester)") as site-to-site profiles: "<entry>_speedfusion_<id>_..."
    # with an SFC profile ID (60000 and up).
    stray = re.compile(rf"^{re.escape(entry.entry_id)}_speedfusion_6\d{{4}}_(status|connected)$")
    for entity in er.async_entries_for_config_entry(entity_registry, entry.entry_id):
        uid = entity.unique_id or ""
        if uid.startswith(tuple(f"{entry.entry_id}_{p}" for p in ("sfc_", "speedfusion_sfc_", "sfcui_"))) \
                or stray.match(uid):
            entity_registry.async_remove(entity.entity_id)
    device_registry = dr.async_get(hass)
    old_single, old_prefix = f"{entry.entry_id}_sfc", f"{entry.entry_id}_sfc_"
    for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id):
        if any(d == DOMAIN and (i == old_single or i.startswith(old_prefix)) for d, i in device.identifiers):
            device_registry.async_remove_device(device.id)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Peplink Router component."""
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Peplink Router from a config entry."""
    host = entry.data[CONF_HOST]
    # Options (set via the options flow) override the values entered at setup.
    settings = {**entry.data, **entry.options}
    verify_ssl = settings.get(CONF_VERIFY_SSL, True)
    poll_frequency = settings.get(CONF_POLL_FREQUENCY, DEFAULT_POLL_FREQUENCY)

    session = async_get_clientsession(hass, verify_ssl=verify_ssl)

    try:
        # Entries made before 1.0.0-beta7 stored the admin login: swap it for
        # an API client on the router, then delete the stored password.
        if not entry.data.get(CONF_CLIENT_ID) and entry.data.get(CONF_PASSWORD):
            await _async_replace_admin_login(hass, entry, session, verify_ssl)

        api = PeplinkAPI(
            host=host,
            session=session,
            verify_ssl=verify_ssl,
            client_id=entry.data.get(CONF_CLIENT_ID),
            client_secret=entry.data.get(CONF_CLIENT_SECRET),
        )
        if not api.uses_token:
            raise ConfigEntryAuthFailed("No API client stored; sign in again")

        if not await api.connect():
            raise ConfigEntryNotReady(f"Router at {host} is not reachable")

        coordinator = PeplinkDataUpdateCoordinator(
            hass=hass,
            logger=_LOGGER,
            name=f"Peplink {host}",
            update_interval=timedelta(seconds=poll_frequency),
            api=api,
            config_entry=entry,
        )

        await coordinator.async_load_known_clients()
        await coordinator.async_config_entry_first_refresh()
        _async_set_unique_id(hass, entry, coordinator.serial_number)

        hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
            "coordinator": coordinator,
            "api": api,
        }

        # Get device name from device info if available, otherwise use a generic name
        device_name = coordinator.device_name or f"Peplink Router ({host})"
        
        # Create model string with available info
        model_string = coordinator.model or "Router"
        if coordinator.product_code and coordinator.hardware_revision:
            model_string = f"{model_string} ({coordinator.product_code} HW {coordinator.hardware_revision})"
        elif coordinator.product_code:
            model_string = f"{model_string} ({coordinator.product_code})"
        elif coordinator.hardware_revision:
            model_string = f"{model_string} (HW {coordinator.hardware_revision})"
        
        device_registry = dr.async_get(hass)
        router_device = device_registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, entry.entry_id)},
            # The LAN MAC lets DHCP discovery follow the router to a new address.
            connections=(
                {(dr.CONNECTION_NETWORK_MAC, entry.data[CONF_MAC])}
                if entry.data.get(CONF_MAC) else set()
            ),
            name=device_name,
            manufacturer="Peplink",
            model=model_string,
            serial_number=coordinator.serial_number,
            sw_version=coordinator.firmware,
        )

        # WAN sub-devices link to the router through its registry ID.
        coordinator.router_device_id = router_device.id

        _async_remove_old_sfc_entities(hass, entry)
        # Exit/entry node devices go when the node goes (sfc_entities).
        sfc_entities.async_prune_devices(hass, entry, coordinator)
        entry.async_on_unload(coordinator.async_add_listener(
            lambda: sfc_entities.async_prune_devices(hass, entry, coordinator)))

        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

        # Reload when options change so a new poll frequency / SSL setting applies.
        entry.async_on_unload(entry.add_update_listener(_async_update_listener))

        return True

    except (PeplinkAuthFailed, ConfigEntryAuthFailed) as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except ConfigEntryNotReady:
        raise
    except Exception as err:
        _LOGGER.exception("Error setting up Peplink integration")
        raise ConfigEntryNotReady(f"Failed to connect: {err}") from err


@callback
def _async_set_unique_id(hass: HomeAssistant, entry: ConfigEntry, serial: Any) -> None:
    """Give entries added before unique IDs existed the router's serial number.

    Also replaces the MAC that DHCP discovery uses as a stand-in when the
    serial could not be read during setup. Skipped when the serial is unknown,
    or when another entry already has it (the same router added twice): that
    one is left for the user to remove.
    """
    unique_id = router_unique_id(serial)
    stand_in = entry.unique_id is not None and entry.unique_id == entry.data.get(CONF_MAC)
    if (entry.unique_id and not stand_in) or not unique_id:
        return
    if any(
        other.unique_id == unique_id
        for other in hass.config_entries.async_entries(DOMAIN)
        if other.entry_id != entry.entry_id
    ):
        _LOGGER.warning("Router %s is set up more than once; remove the extra entry", unique_id)
        return
    hass.config_entries.async_update_entry(entry, unique_id=unique_id)


async def _async_replace_admin_login(
    hass: HomeAssistant, entry: ConfigEntry, session, verify_ssl: bool
) -> None:
    """Create an API client with the stored admin login, then forget the login."""
    admin = PeplinkAPI(
        host=entry.data[CONF_HOST],
        username=entry.data.get(CONF_USERNAME),
        password=entry.data.get(CONF_PASSWORD),
        session=session,
        verify_ssl=verify_ssl,
    )
    try:
        connected = await admin.connect()
    except PeplinkAuthFailed as err:
        # The stored admin login was rejected: ask the user (reauth creates the client).
        raise ConfigEntryAuthFailed(f"The stored admin login was rejected: {err}") from err
    if not connected:
        raise ConfigEntryNotReady("Router not reachable to create its API client")
    try:
        client_id, client_secret = await admin.get_or_create_api_client(API_CLIENT_NAME)
    except PeplinkCommandError as err:
        raise ConfigEntryAuthFailed(f"Could not create an API client: {err}") from err
    finally:
        await admin.logout()
    data = {
        k: v for k, v in entry.data.items() if k not in (CONF_USERNAME, CONF_PASSWORD)
    }
    data.update({CONF_CLIENT_ID: client_id, CONF_CLIENT_SECRET: client_secret})
    hass.config_entries.async_update_entry(entry, data=data)
    _LOGGER.info(
        "Peplink %s: created API client '%s'; the admin password is no longer stored",
        entry.data[CONF_HOST], API_CLIENT_NAME,
    )


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        data = hass.data[DOMAIN].pop(entry.entry_id)
        api = data["api"]
        await api.close()

    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the stored list of known clients when the integration is removed."""
    await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.known_clients").async_remove()


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the config entry after its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


class PeplinkDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Class to manage fetching data from the API."""

    def __init__(
        self,
        hass: HomeAssistant,
        logger: logging.Logger,
        name: str,
        update_interval: timedelta,
        api: PeplinkAPI,
        config_entry: ConfigEntry,
    ) -> None:
        """Initialize."""
        super().__init__(
            hass,
            logger,
            name=name,
            update_interval=update_interval,
        )
        self.api = api
        self.config_entry = config_entry
        self.host = config_entry.data[CONF_HOST]
        self.model = "Router"  # Can be updated later if the API provides model info
        self.firmware = "Unknown"  # Can be updated later if the API provides firmware info
        self.device_name = None  # Can be updated later if the API provides device name
        self.serial_number = None  # Can be updated later if the API provides serial number
        self.product_code = None  # Can be updated later if the API provides product code
        self.hardware_revision = None  # Can be updated later if the API provides hardware revision
        self.router_device_id: str | None = None
        self._optional_failing: set[str] = set()
        self._firmware_at: float | None = None
        self._documented_firmware: str | None = None
        self._modem_temps: dict[str, float] = {}
        self._modem_temps_at: float | None = None
        self._system_info: dict[str, Any] = {}
        self._system_info_at: float | None = None
        # Bandwidth Allowance Monitor, parsed (allowance.parse); read every 5 min.
        self._allowance: dict[str, Any] = {}
        self._allowance_at: float | None = None
        # MACs seen before, persisted so restarts don't re-announce them.
        self._client_store: Store = Store(
            hass, 1, f"{DOMAIN}.{config_entry.entry_id}.known_clients"
        )
        self._known_macs: set[str] | None = None
        # Wi-Fi WAN scanning/joining (button, select and sensor platforms)
        self.wifi_networks: dict[str, list[dict[str, Any]]] = {}  # wan_id -> scan
        self.wifi_scanned_at: dict[str, Any] = {}
        self.wifi_selected: dict[str, str] = {}  # wan_id -> chosen SSID
        # wan_id -> (password, monotonic time); memory only, never state
        self.wifi_pending_password: dict[str, tuple[str, float]] = {}
        self.wifi_results: dict[str, dict[str, Any]] = {}  # wan_id -> last result
        self._wifi_watch: dict[str, float] = {}  # wan_id -> monotonic deadline
        self.wifi_saved: dict[str, list[dict[str, Any]]] = {}  # wan_id -> profiles
        self.sim_priority: dict[str, dict[str, Any]] = {}  # cellular wan_id -> sims.parse
        self.wan_config: dict[str, dict[str, Any]] = {}  # wan_id -> config.wan.connection entry
        # SpeedFusion Connect controls (option sfc_control): exit nodes
        # (sfc.parse_exit_nodes) and routing (sfc.parse_routing), None until read.
        self.sfc_exit_nodes: dict[str, Any] | None = None
        self.sfc_routing: dict[str, Any] | None = None
        self.sfc_relay: dict[str, Any] | None = None  # sfc.parse_relay
        self.sfc_relay_access: dict[str, Any] | None = None  # sfc.parse_relay_access
        self.sfc_relay_incoming: list[dict[str, Any]] = []
        self.sfc_ssids: list[str] = []  # Wi-Fi networks an SFC network can copy
        self.sfc_new_wifi_names: dict[str, str] = {}  # exit node -> name for its next SFC Wi-Fi
        self._sfc_at: float | None = None
        self._wifi_saved_at: float | None = None

    @property
    def sfc_control(self) -> bool:
        return bool(self.config_entry.options.get(CONF_SFC_CONTROL, False))

    async def async_refresh_sfc(self) -> None:
        """Re-read SFC exit nodes and routing (every 10 min, and after a change)."""
        self._sfc_at = time.monotonic()
        try:
            self.sfc_exit_nodes = sfc_util.parse_exit_nodes(await self.api.get_sfc_exit_nodes())
        except Exception as err:  # keep the last known list
            _LOGGER.debug("SFC exit nodes unavailable: %s", err)
        try:
            self.sfc_routing = await self.api.get_sfc_routing()
        except Exception as err:
            _LOGGER.debug("SFC routing unavailable: %s", err)
        try:
            self.sfc_ssids = await self.api.get_ssid_names()
        except Exception as err:
            _LOGGER.debug("Wi-Fi networks unavailable: %s", err)
        try:
            self.sfc_relay = sfc_util.parse_relay(await self.api.get_sfc_relay())
            self.sfc_relay_access = sfc_util.parse_relay_access(await self.api.get_sfc_relay_access())
        except Exception as err:
            _LOGGER.debug("SFC relay unavailable: %s", err)
        await self._async_refresh_relay_incoming()

    async def _async_refresh_relay_incoming(self) -> None:
        """Who is connected through the relay (every poll while relay is on)."""
        if not (self.sfc_relay or {}).get("node"):
            self.sfc_relay_incoming = []
            return
        try:
            self.sfc_relay_incoming = sfc_util.parse_incoming(await self.api.get_sfc_relay_incoming())
        except Exception as err:
            _LOGGER.debug("SFC relay devices unavailable: %s", err)

    def _wan_ids(self) -> list[int]:
        ids = []
        for conn in ((self.data or {}).get("wan_status") or {}).get("connection", []):
            try:
                ids.append(int(conn.get("id")))
            except (TypeError, ValueError):
                continue
        return ids

    async def _async_sfc_change(self, action) -> None:
        """Run an SFC change, then re-read SFC data and refresh the entities."""
        try:
            await action()
        finally:
            await self.async_refresh_sfc()
            self.async_update_listeners()
        await self.async_request_refresh()

    def _sfc_label(self, code: str) -> str:
        return ((self.sfc_exit_nodes or {}).get("available") or {}).get(code, code)

    def _notify_sfc(self, code: str, text: str) -> None:
        """A notification for an exit node added or removed: the device page
        that was used does not change by itself (HA keeps showing a removed device)."""
        persistent_notification.async_create(
            self.hass, text, title="Peplink SpeedFusion Connect",
            notification_id=f"{DOMAIN}_{self.config_entry.entry_id}_sfc_{code}",
        )

    async def async_sfc_add_exit_node(self, code: str) -> None:
        await self._async_sfc_change(lambda: self.api.add_sfc_exit_node(code, self._wan_ids()))
        self._notify_sfc(code, f"{self._sfc_label(code)} exit node added. It is listed under "
                               "the router's Connected devices.")

    async def async_sfc_remove_exit_node(self, code: str) -> None:
        label = self._sfc_label(code)
        await self._async_sfc_change(lambda: self.api.remove_sfc_exit_node(code))
        self._notify_sfc(code, f"{label} exit node removed. Anything routed through it "
                               "now uses the normal WAN connections.")

    async def async_sfc_apply(self, plan: dict[str, Any]) -> None:
        """Apply Configure > SpeedFusion Connect (see PeplinkAPI.apply_sfc_plan)."""
        await self._async_sfc_change(lambda: self.api.apply_sfc_plan(plan, self._wan_ids()))

    async def async_sfc_set_relay(self, code: str | None) -> None:
        await self._async_sfc_change(lambda: self.api.set_sfc_relay(code, self._wan_ids()))

    async def async_sfc_set_relay_access(self, **changes: Any) -> None:
        await self._async_sfc_change(lambda: self.api.set_sfc_relay_access(**changes))

    async def async_sfc_route(
        self, kind: str, key: str, code: str | None, reference: str | None = None
    ) -> None:
        await self._async_sfc_change(lambda: self.api.set_sfc_route(kind, key, code, reference))

    async def async_refresh_wifi_saved(self) -> None:
        """Re-read the WAN config: saved Wi-Fi networks and cellular SIM priority."""
        try:
            config = await self.api.get_wan_config()
        except Exception as err:
            _LOGGER.debug("Could not read saved Wi-Fi networks: %s", err)
            return
        self.wifi_saved = {
            str(wan_id): wifi_util.saved_networks(config.get(str(wan_id)))
            for wan_id in config.get("order", [])
            if (config.get(str(wan_id)) or {}).get("wifi") is not None
        }
        self.wan_config = {
            str(wan_id): config[str(wan_id)]
            for wan_id in config.get("order", [])
            if isinstance(config.get(str(wan_id)), dict)
        }
        self.sim_priority = {
            str(wan_id): parsed
            for wan_id in config.get("order", [])
            if (parsed := sim_util.parse(config.get(str(wan_id)))) is not None
        }
        self._wifi_saved_at = time.monotonic()

    async def async_set_sim_priority(self, wan_id: str, source: str, option: str) -> None:
        """Set one SIM's priority ('Off' or a number) from a fresh read of the WAN config."""
        config = await self.api.get_wan_config()
        scheme = sim_util.scheme_update(config.get(str(wan_id)), source, option)
        await self.api.set_sim_scheme(wan_id, scheme)
        await self.async_refresh_wifi_saved()

    def watch_wifi_result(self, wan_id: str, seconds: float = 90) -> None:
        """Poll cmd.wifi.result for a while after a join (it takes 20-60 s)."""
        self._wifi_watch[wan_id] = time.monotonic() + seconds

    async def _async_poll_wifi_results(self) -> None:
        now = time.monotonic()
        for wan_id, deadline in list(self._wifi_watch.items()):
            if now > deadline:
                del self._wifi_watch[wan_id]
                continue
            try:
                self.wifi_results[wan_id] = await self.api.wifi_result(wan_id)
            except Exception as err:  # never fail the whole update for this
                _LOGGER.debug("Wi-Fi result for WAN %s unavailable: %s", wan_id, err)

    async def async_load_known_clients(self) -> None:
        """Load the MACs seen in earlier runs (None until the first save)."""
        data = await self._client_store.async_load()
        if data and isinstance(data.get("macs"), list):
            self._known_macs = set(data["macs"])

    def _announce_new_clients(self, client_list: list[dict[str, Any]]) -> None:
        """Fire peplink_router_new_client for each MAC never seen before.

        The very first poll after the integration is added only records the
        clients already on the network; nothing is announced for them.
        """
        current = client_util.macs(client_list)
        if self._known_macs is None:
            self._known_macs = current
        else:
            new = current - self._known_macs
            if not new:
                return
            for client in client_list:
                mac = client.get("mac")
                if client_util.is_mac(mac) and client_util.norm_mac(mac) in new:
                    self.hass.bus.async_fire(
                        EVENT_NEW_CLIENT,
                        {
                            "config_entry_id": self.config_entry.entry_id,
                            "mac": client_util.norm_mac(mac),
                            "name": client_util.client_name(client),
                            "ip": client.get("ip"),
                            "connection_type": client.get("connectionType"),
                            "ssid": client.get("essid"),
                        },
                    )
            self._known_macs |= new
        self._client_store.async_delay_save(
            lambda: {"macs": sorted(self._known_macs or [])}, 10
        )

    def _optional(self, name: str, result: Any, empty: Any) -> Any:
        """Result of an optional call, or `empty` if it failed.

        Logs a warning the first time a source fails and a note when it
        recovers, instead of failing the whole update.
        """
        failed = isinstance(result, Exception) or not result
        if failed:
            if name not in self._optional_failing:
                self._optional_failing.add(name)
                _LOGGER.warning(
                    "Peplink %s unavailable (%s); only its sensors are affected",
                    name, result if isinstance(result, Exception) else "empty response",
                )
            return empty
        if name in self._optional_failing:
            self._optional_failing.discard(name)
            _LOGGER.info("Peplink %s available again", name)
        return result

    async def _async_add_modem_temperatures(self, wan_status: dict[str, Any]) -> dict[str, Any]:
        """Add each cellular WAN's modem temperature (documented, fw 8.4.1+).

        Read once a minute; temperature changes slowly. A WAN whose read fails
        (modem off, older firmware) just has no value.
        """
        connections = wan_status.get("connection", [])
        if self._modem_temps_at is None or time.monotonic() - self._modem_temps_at > 60:
            self._modem_temps_at = time.monotonic()
            temps: dict[str, float] = {}
            for conn in connections:
                if not wan_data.is_cellular(conn) or not conn.get("enable", True):
                    continue
                try:
                    value = await self.api.get_cellular_module_temperature(conn["id"])
                except Exception as err:
                    _LOGGER.debug("Modem temperature for WAN %s unavailable: %s", conn.get("id"), err)
                    continue
                if value is not None:
                    temps[str(conn["id"])] = value
            self._modem_temps = temps
        return {
            **wan_status,
            "connection": [
                {**conn, "modemTemperature": self._modem_temps[str(conn.get("id"))]}
                if str(conn.get("id")) in self._modem_temps else conn
                for conn in connections
            ],
        }

    async def _async_update_data(self) -> dict[str, Any]:
        """Update data via API."""
        try:
            # Ensure we're connected
            if not await self.api.ensure_connected():
                raise UpdateFailed("Failed to connect to Peplink router")

            # Documented API (required): WAN status and clients. If either
            # fails, the update fails.
            # Optional: GPS (documented info.location; some models have no GPS)
            # and the undocumented web-UI calls for system info and traffic,
            # which have no documented equivalent. A failed optional call only
            # empties its own sensors.
            # System info (model, serial, name) changes
            # rarely: read it hourly, retry after 5 min if it fails.
            now = time.monotonic()
            system_info_due = (
                self._system_info_at is None or now - self._system_info_at > 3600
            )

            # Allowance usage moves slowly: every 5 minutes is plenty.
            allowance_due = (
                self._allowance_at is None or now - self._allowance_at > ALLOWANCE_INTERVAL
            )

            async def _cached_system_info() -> dict[str, Any]:
                return self._system_info

            async def _allowance() -> dict[str, Any]:
                if not allowance_due:
                    return self._allowance
                return allowance_util.parse(await self.api.get_bandwidth_allowance())

            results = await asyncio.gather(
                self.api.get_wan_status(),
                self.api.get_clients(),
                self.api.get_system_info() if system_info_due else _cached_system_info(),
                self.api.get_traffic_stats(),
                self.api.get_location(),
                _allowance(),
                self.api.get_speedfusion_status(),
                return_exceptions=True,
            )
            (wan_status, clients, system_info, traffic_stats, location_info,
             allowance, speedfusion) = results

            for name, result in (("WAN status", wan_status), ("client information", clients)):
                if isinstance(result, PeplinkAuthFailed):
                    raise result
                if isinstance(result, Exception):
                    raise UpdateFailed(f"Failed to get {name}: {result}") from result
            if not wan_status:
                raise UpdateFailed("Failed to get WAN status")
            if not isinstance(clients, dict):
                clients = {"client": []}

            system_info = self._optional("system information", system_info, {})
            if system_info_due:
                if system_info:
                    self._system_info = system_info
                    self._system_info_at = now
                else:
                    self._system_info_at = now - 3600 + 300
            traffic_stats = self._optional("traffic statistics", traffic_stats, {"stats": []})
            location_info = self._optional(
                "location", location_info, {"gps": False, "type": "Unknown", "location": {}}
            )
            # Older firmware may lack the endpoint: only its sensors go empty
            # (until the next try, 5 minutes later). An empty answer is fine.
            if isinstance(allowance, Exception):
                allowance = self._optional("bandwidth allowance", allowance, {})
            else:
                self._optional("bandwidth allowance", True, None)  # notes a recovery
            if allowance_due:
                self._allowance = allowance
                self._allowance_at = now
            # Optional and common to lack (no SpeedFusion license or profiles),
            # so a refusal is only a debug note, not a warning.
            if isinstance(speedfusion, Exception):
                _LOGGER.debug("SpeedFusion status unavailable: %s", speedfusion)
                speedfusion = {}
            speedfusion = speedfusion_util.parse(speedfusion)

            device_info = {"device_info": system_info.get("device_info", {})}
            system_time = system_info.get("system_time", {})

            # Firmware version: documented info.firmware only (hourly).
            if self._firmware_at is None or time.monotonic() - self._firmware_at > 3600:
                try:
                    version = await self.api.get_firmware_version()
                except Exception as err:
                    _LOGGER.debug("info.firmware unavailable: %s", err)
                    version = None
                self._firmware_at = time.monotonic()
                if version:
                    self._documented_firmware = version

            self._announce_new_clients(clients.get("client", []))
            if self._wifi_watch:
                await self._async_poll_wifi_results()
            # Saved networks change rarely: at start, every 10 min, and after
            # a join/forget (the platforms call async_refresh_wifi_saved).
            if self.sfc_control:
                if self._sfc_at is None or time.monotonic() - self._sfc_at > 600:
                    await self.async_refresh_sfc()
                else:
                    await self._async_refresh_relay_incoming()
            if self._wifi_saved_at is None or time.monotonic() - self._wifi_saved_at > 600:
                await self.async_refresh_wifi_saved()

            # Update model and firmware information if available
            device_info_data = device_info.get("device_info", {})
            for key, attr in (
                ("model", "model"),
                ("name", "device_name"),
                ("serial_number", "serial_number"),
                ("product_code", "product_code"),
                ("hardware_revision", "hardware_revision"),
            ):
                if device_info_data.get(key):
                    setattr(self, attr, device_info_data[key])
            if self._documented_firmware:
                self.firmware = self._documented_firmware
                device_info_data = {**device_info_data, "firmware_version": self._documented_firmware}

            wan_status = await self._async_add_modem_temperatures(wan_status)

            # Combine all data into a single data structure
            return {
                "wan_status": wan_status,
                "clients": clients,
                "traffic_stats": traffic_stats,
                "device_info": device_info_data,
                "system_time": system_time,
                "location_info": location_info,
                "allowance": allowance,
                "speedfusion": speedfusion,
            }
                
        except PeplinkAuthFailed as err:
            # API client removed on the router (or its secret changed): ask
            # the user to sign in again (reauth flow).
            raise ConfigEntryAuthFailed(str(err)) from err
        except UpdateFailed:
            raise
        except Exception as e:
            _LOGGER.exception("Failed to update data: %s", e)
            raise UpdateFailed(f"Failed to update data: {e}") from e
