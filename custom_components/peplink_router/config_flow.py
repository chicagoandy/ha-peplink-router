"""Config flow for Peplink Router integration."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_USERNAME, CONF_PASSWORD, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    DOMAIN,
    API_CLIENT_NAME,
    CONF_CLIENT_ID,
    CONF_CLIENT_NAME,
    CONF_CLIENT_SECRET,
    CONF_MAC,
    CONF_POLL_FREQUENCY,
    CONF_SFC_CONTROL,
    CONF_TRACKED_CLIENTS,
    DEFAULT_POLL_FREQUENCY,
    SECTION_ADVANCED,
)
from . import clients as client_util
from . import discovery
from . import sfc
from .peplink_api import (
    PeplinkAPI,
    PeplinkAuthFailed,
    PeplinkCommandError,
    PeplinkSSLError,
    api_client_choice,
    normalize_host,
    router_unique_id,
)

_LOGGER = logging.getLogger(__name__)

def _advanced_schema(defaults: dict[str, Any]) -> vol.Schema:
    """Advanced: which API client to use (name to reuse/create, or ID and secret)."""
    return vol.Schema({
        vol.Optional(
            CONF_CLIENT_NAME, default=defaults.get(CONF_CLIENT_NAME) or API_CLIENT_NAME
        ): str,
        vol.Optional(
            CONF_CLIENT_ID, description={"suggested_value": defaults.get(CONF_CLIENT_ID)}
        ): str,
        vol.Optional(CONF_CLIENT_SECRET): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    })


def _advanced_section(defaults: dict[str, Any]) -> section:
    """Collapsed unless something other than the default name was entered."""
    changed = defaults.get(CONF_CLIENT_ID) or defaults.get(CONF_CLIENT_SECRET) or (
        (defaults.get(CONF_CLIENT_NAME) or API_CLIENT_NAME) != API_CLIENT_NAME
    )
    return section(_advanced_schema(defaults), {"collapsed": not changed})


async def validate_input(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """Get the API client Home Assistant will use, and check it works.

    By default the admin login is used once to reuse or create the API client
    named in Advanced ("Home Assistant"). With a client ID and secret under
    Advanced, those are used as they are and no admin login is needed.
    Home Assistant stores only the client's ID and secret, never the admin
    password. Returns the entry title and the data to store.
    """
    try:
        host = normalize_host(data[CONF_HOST])
    except ValueError as err:
        raise InvalidHost from err
    advanced = data.get(SECTION_ADVANCED) or {}
    try:
        client_name, client_id, client_secret = api_client_choice(
            advanced.get(CONF_CLIENT_NAME), advanced.get(CONF_CLIENT_ID),
            advanced.get(CONF_CLIENT_SECRET), API_CLIENT_NAME,
        )
    except ValueError as err:
        raise ClientCredentialsIncomplete from err
    manual = client_id is not None
    verify_ssl = data.get(CONF_VERIFY_SSL, True)
    session = async_get_clientsession(hass, verify_ssl=verify_ssl)

    if not manual:
        if not data.get(CONF_USERNAME) or not data.get(CONF_PASSWORD):
            raise AdminLoginRequired
        admin = PeplinkAPI(
            host=host,
            username=data[CONF_USERNAME],
            password=data[CONF_PASSWORD],
            session=session,
            verify_ssl=verify_ssl,
        )
        # A rejected login raises PeplinkAuthFailed; False means the router could
        # not be reached or is busy, which is not the user's credentials' fault.
        if not await admin.connect():
            raise CannotConnect
        try:
            client_id, client_secret = await admin.get_or_create_api_client(client_name)
        except PeplinkCommandError as err:
            # Signed in, but the router refused the API client: log its answer,
            # the form can only show a fixed message.
            _LOGGER.warning("Peplink %s would not give an API client: %s", host, err)
            raise ApiClientError from err
        finally:
            await admin.logout()

    # Check the client works, and read the router's name with it.
    api = PeplinkAPI(
        host=host, session=session, verify_ssl=verify_ssl,
        client_id=client_id, client_secret=client_secret,
    )
    try:
        connected = await api.connect()
    except PeplinkAuthFailed as err:
        if manual:
            raise InvalidClient from err
        raise
    if not connected:
        raise CannotConnect
    # Name and serial come from the optional web-UI call: setup works without them.
    device: dict[str, Any] = {}
    try:
        device = ((await api.get_device_info()) or {}).get("device_info") or {}
    except Exception as err:  # noqa: BLE001 - the name and serial are only niceties
        _LOGGER.debug("Could not read the router name and serial: %s", err)
    device_name = device.get("name")

    stored = {
        k: v for k, v in data.items()
        if k not in (CONF_USERNAME, CONF_PASSWORD, SECTION_ADVANCED)
    }
    stored[CONF_HOST] = host
    stored.update({CONF_CLIENT_ID: client_id, CONF_CLIENT_SECRET: client_secret})
    if not manual:
        # Reauth reuses or recreates the client under the same name.
        stored[CONF_CLIENT_NAME] = client_name
    return {
        "title": device_name or f"Peplink Router ({host})",
        "data": stored,
        # The config entry's unique ID, so one router can't be added twice.
        "serial": router_unique_id(device.get("serial_number")),
    }


class ApiClientError(Exception):
    """The router would not create an API client (e.g. not an admin account)."""


class InvalidHost(Exception):
    """The host field is not a host name or IP address (optionally with a port)."""


class CannotConnect(Exception):
    """The router could not be reached, or answered with a temporary error."""


class AdminLoginRequired(Exception):
    """No admin login, and no client ID and secret under Advanced."""


class ClientCredentialsIncomplete(Exception):
    """Only one of client ID and client secret was given."""


class InvalidClient(Exception):
    """The router rejected the client ID and secret entered under Advanced."""


async def _async_validate(hass: HomeAssistant, data: dict[str, Any], errors: dict[str, str]):
    """validate_input, with failures turned into form errors (None on failure)."""
    try:
        return await validate_input(hass, data)
    except PeplinkAuthFailed:
        errors["base"] = "invalid_auth"
    except InvalidHost:
        errors["base"] = "invalid_host"
    except AdminLoginRequired:
        errors["base"] = "admin_login_required"
    except ClientCredentialsIncomplete:
        errors["base"] = "client_credentials_incomplete"
    except InvalidClient:
        errors["base"] = "invalid_client"
    except CannotConnect:
        errors["base"] = "cannot_connect"
    except ApiClientError:
        errors["base"] = "api_client_failed"
    except PeplinkSSLError:
        errors["base"] = "ssl_error"
    except Exception:  # pylint: disable=broad-except
        _LOGGER.exception("Unexpected exception")
        errors["base"] = "unknown"
    return None


class PeplinkLocalConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Peplink Router."""

    VERSION = 1

    # Set when the flow started from DHCP discovery.
    _discovered_host: str | None = None
    _discovered_mac: str | None = None

    async def async_step_dhcp(self, discovery_info: Any) -> ConfigFlowResult:
        """A Peplink router, or a device this integration registered, was seen.

        Matched by MAC prefix (manifest.json) or, with registered_devices, by
        a MAC on one of this integration's devices, which includes tracked
        clients: only the router's own MAC is acted on.
        """
        mac = dr.format_mac(discovery_info.macaddress)
        ip = discovery_info.ip
        entries = self._async_current_entries(include_ignore=False)

        # A configured router at a new address: follow it.
        for entry in entries:
            if entry.data.get(CONF_MAC) == mac:
                host = discovery.with_address(entry.data[CONF_HOST], ip)
                if host != entry.data[CONF_HOST]:
                    _LOGGER.info("Peplink router %s moved to %s", entry.title, host)
                    # The entry's update listener reloads it at the new address.
                    self.hass.config_entries.async_update_entry(
                        entry, data={**entry.data, CONF_HOST: host}
                    )
                return self.async_abort(reason="already_configured")

        if not discovery.is_peplink_mac(mac):
            # A tracked client (registered_devices), not a router.
            return self.async_abort(reason="not_peplink_router")

        # Already set up by this address (before discovery existed): remember the MAC.
        for entry in entries:
            if discovery.split_host(entry.data.get(CONF_HOST, ""))[0] == ip:
                if entry.data.get(CONF_MAC) != mac:
                    self.hass.config_entries.async_update_entry(
                        entry, data={**entry.data, CONF_MAC: mac}
                    )
                return self.async_abort(reason="already_configured")

        # The MAC stands in as unique ID until signing in gives the serial, so
        # "Ignore" sticks and the router is offered only once at a time.
        await self.async_set_unique_id(mac)
        self._abort_if_unique_id_configured()

        self._discovered_host = ip
        self._discovered_mac = mac
        self.context["title_placeholders"] = {"name": discovery_info.hostname or ip}
        return await self.async_step_user()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            info = await _async_validate(self.hass, user_input, errors)
            if info is not None:
                data = dict(info["data"])
                updates = {CONF_HOST: data[CONF_HOST]}
                if self._discovered_mac:
                    data[CONF_MAC] = self._discovered_mac
                    updates[CONF_MAC] = self._discovered_mac
                if info["serial"]:
                    await self.async_set_unique_id(info["serial"], raise_on_progress=False)
                    # Same router again (maybe at a new address): keep the
                    # existing entry, just follow the address.
                    self._abort_if_unique_id_configured(updates=updates)
                return self.async_create_entry(title=info["title"], data=data)

        # Show the form again with what was entered (never the passwords).
        defaults = user_input or {}
        schema = vol.Schema({
            vol.Required(
                CONF_HOST, default=defaults.get(CONF_HOST, self._discovered_host or "")
            ): str,
            vol.Optional(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "admin")): str,
            vol.Optional(CONF_PASSWORD): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
            vol.Optional(CONF_VERIFY_SSL, default=defaults.get(CONF_VERIFY_SSL, False)): bool,
            vol.Optional(CONF_POLL_FREQUENCY, default=defaults.get(CONF_POLL_FREQUENCY, DEFAULT_POLL_FREQUENCY)): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=300)
            ),
            vol.Required(SECTION_ADVANCED): _advanced_section(defaults.get(SECTION_ADVANCED) or {}),
        })
        return self.async_show_form(
            step_id="user", data_schema=schema, errors=errors
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """The router rejected the API client (removed, or secret changed)."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the admin login (or a client ID and secret) to get a working client."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            info = await _async_validate(
                self.hass,
                {
                    CONF_HOST: entry.data[CONF_HOST],
                    CONF_VERIFY_SSL: {**entry.data, **entry.options}.get(CONF_VERIFY_SSL, True),
                    **user_input,
                },
                errors,
            )
            if info is not None:
                if info["serial"] and entry.unique_id:
                    # The address now answers as another router: don't hand
                    # this entry a client for the wrong device.
                    await self.async_set_unique_id(info["serial"])
                    self._abort_if_unique_id_mismatch(reason="wrong_device")
                data = {
                    k: v for k, v in entry.data.items()
                    if k not in (CONF_USERNAME, CONF_PASSWORD, CONF_CLIENT_NAME)
                }
                for key in (CONF_CLIENT_ID, CONF_CLIENT_SECRET, CONF_CLIENT_NAME):
                    if key in info["data"]:
                        data[key] = info["data"][key]
                return self.async_update_reload_and_abort(entry, data=data)

        defaults = user_input or {}
        advanced = defaults.get(SECTION_ADVANCED) or {
            CONF_CLIENT_NAME: entry.data.get(CONF_CLIENT_NAME, API_CLIENT_NAME)
        }
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "admin")): str,
                    vol.Optional(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                    vol.Required(SECTION_ADVANCED): _advanced_section(advanced),
                }
            ),
            description_placeholders={"host": entry.data[CONF_HOST]},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        return PeplinkLocalOptionsFlowHandler(config_entry)


class PeplinkLocalOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle Peplink Router options."""

    def __init__(self, config_entry):
        """Initialize options flow."""
        # Don't directly set self.config_entry as it's deprecated
        self.entry = config_entry
        # SpeedFusion Connect pages: router data, chosen exit nodes, selections.
        self._sfc: dict[str, Any] | None = None
        self._clients: dict[str, str] = {}
        self._chosen: list[str] = []
        self._node_index = 0
        self._selection: dict[str, dict] = {}

    async def async_step_init(self, user_input=None):
        """Configure: the settings form, or a menu when SFC controls are on."""
        current = {**self.entry.data, **self.entry.options}
        if current.get(CONF_SFC_CONTROL):
            return self.async_show_menu(step_id="init", menu_options=["settings", "sfc"])
        return await self.async_step_settings(user_input)

    # ---- SpeedFusion Connect ---------------------------------------------
    #
    # One list of exit nodes, then a page per exit node (apps, clients, Wi-Fi
    # networks), then relay mode; saving applies it all to the router.

    def _coordinator(self):
        return self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {}).get("coordinator")

    @staticmethod
    def _choices(labels: dict[str, str]) -> list[SelectOptionDict]:
        order = sfc.sorted_labels(labels.values())
        by_label = {v: k for k, v in labels.items()}
        return [SelectOptionDict(value=by_label[lbl], label=lbl) for lbl in order]

    @staticmethod
    def _picker(options: list[SelectOptionDict], multiple: bool = True) -> SelectSelector:
        return SelectSelector(SelectSelectorConfig(
            options=options, multiple=multiple, mode=SelectSelectorMode.DROPDOWN))

    async def _async_load_sfc(self) -> bool:
        coordinator = self._coordinator()
        if coordinator is None:
            return False
        api = coordinator.api
        try:
            self._sfc = {
                "nodes": sfc.parse_exit_nodes(await api.get_sfc_exit_nodes()) or {},
                "routing": await api.get_sfc_routing(),
                "relay": sfc.parse_relay(await api.get_sfc_relay()) or {},
                "access": sfc.parse_relay_access(await api.get_sfc_relay_access()) or {},
                "ssids": await api.get_ssid_names(),
            }
        except Exception as err:  # router unreachable or refusing
            _LOGGER.warning("Could not read SpeedFusion Connect settings: %s", err)
            return False
        clients = ((coordinator.data or {}).get("clients") or {}).get("client", [])
        self._clients = {
            client_util.norm_mac(c["mac"]): client_util.label(c)
            for c in clients if client_util.is_mac(c.get("mac"))
        }
        return True

    async def async_step_sfc(self, user_input=None):
        """Exit nodes: tick up to three locations."""
        if user_input is None or self._sfc is None:
            if not await self._async_load_sfc():
                return self.async_abort(reason="sfc_unavailable")
        nodes = self._sfc["nodes"]
        errors: dict[str, str] = {}
        if user_input is not None and "exit_nodes" in user_input:
            chosen = [c for c in user_input["exit_nodes"] if c in nodes.get("available", {})]
            if len(chosen) > sfc.MAX_EXIT_NODES:
                errors["exit_nodes"] = "too_many_exit_nodes"
            else:
                labels = nodes["available"]
                self._chosen = sorted(chosen, key=lambda c: (labels[c] != "Automatic", labels[c].casefold()))
                self._node_index = 0
                self._selection = {}
                return await self.async_step_sfc_node()
        return self.async_show_form(
            step_id="sfc",
            data_schema=vol.Schema({
                vol.Optional("exit_nodes", default=list(nodes.get("configured", {}))):
                    self._picker(self._choices(nodes.get("available", {}))),
            }),
            errors=errors,
        )

    async def async_step_sfc_node(self, user_input=None):
        """What goes out through one exit node."""
        if self._node_index >= len(self._chosen):
            return await self.async_step_sfc_relay()
        code = self._chosen[self._node_index]
        label = self._sfc["nodes"]["available"].get(code, code)
        routing = self._sfc["routing"]
        wifi_here = {s: v for s, v in routing.get("accessPoint", {}).items() if v.get("code") == code}
        errors: dict[str, str] = {}
        if user_input is not None:
            wifi = {s: wifi_here[s]["reference"] for s in user_input.get("wifi", []) if s in wifi_here}
            base = user_input.get("new_wifi_base") or ""
            name = (user_input.get("new_wifi_name") or "").strip()
            if base or name:
                taken = set(routing.get("accessPoint", {})) | set(self._sfc["ssids"])
                if not (base and name):
                    errors["new_wifi_name"] = "new_wifi_incomplete"
                elif name in taken:
                    errors["new_wifi_name"] = "wifi_name_taken"
                else:
                    wifi[name] = base
            if not errors:
                self._selection[code] = {
                    "apps": user_input.get("apps", []),
                    "clients": user_input.get("clients", []),
                    "wifi": wifi,
                }
                self._node_index += 1
                return await self.async_step_sfc_node()

        services = routing.get("services", {})
        apps = [SelectOptionDict(value=k, label=v)
                for k, v in sorted(services.items(), key=lambda kv: kv[1].casefold())]
        routed_clients = routing.get("client", {})
        client_labels = dict(self._clients)
        for mac in routed_clients:
            client_labels.setdefault(mac, f"{mac} (not connected)")
        clients = [SelectOptionDict(value=k, label=v)
                   for k, v in sorted(client_labels.items(), key=lambda kv: kv[1].casefold())]
        schema: dict[Any, Any] = {
            vol.Optional("apps", default=[s for s, c in routing.get("saas", {}).items()
                                          if c == code and s in services]): self._picker(apps),
            vol.Optional("clients", default=[m for m, c in routed_clients.items() if c == code]):
                self._picker(clients),
        }
        if wifi_here:
            schema[vol.Optional("wifi", default=list(wifi_here))] = self._picker([
                SelectOptionDict(value=s, label=f"{s} (copy of {v['reference']})")
                for s, v in sorted(wifi_here.items())])
        if self._sfc["ssids"]:
            schema[vol.Optional("new_wifi_base")] = self._picker(
                [SelectOptionDict(value=n, label=n) for n in self._sfc["ssids"]], multiple=False)
            schema[vol.Optional("new_wifi_name")] = str
        return self.async_show_form(
            step_id="sfc_node",
            data_schema=vol.Schema(schema),
            description_placeholders={"node": label},
            errors=errors,
        )

    async def async_step_sfc_relay(self, user_input=None):
        """Relay mode, then save everything to the router."""
        relay = self._sfc["relay"]
        access = self._sfc["access"]
        errors: dict[str, str] = {}
        placeholders = {"error": ""}
        if user_input is not None:
            try:
                devices = sfc.parse_serial_lines(user_input.get("allowed_devices"))
            except ValueError:
                errors["allowed_devices"] = "invalid_serial"
            if not errors:
                lists, conflicts = sfc.routing_from_selection(self._selection)
                if conflicts:
                    errors["base"] = "routing_conflict"
                    placeholders["error"] = "; ".join(conflicts)
            if not errors:
                location = user_input.get("relay_location") or sfc.OFF
                plan = {
                    "exit_nodes": list(self._chosen),
                    "routing": lists,
                    "relay": None if location == sfc.OFF else location,
                    "access": {
                        "network": user_input.get("relay_network", access.get("network", sfc.NETWORK_ALL)),
                        "device": user_input.get("relay_device", access.get("device", sfc.DEVICE_ALL)),
                        "devices": devices,
                    },
                }
                try:
                    await self._coordinator().async_sfc_apply(plan)
                except Exception as err:  # the router's answer, shown on the form
                    errors["base"] = "sfc_failed"
                    placeholders["error"] = str(err)
                else:
                    return self.async_create_entry(title="", data=dict(self.entry.options))

        node = relay.get("node")
        locations = [SelectOptionDict(value=sfc.OFF, label=sfc.OFF)] + self._choices(relay.get("available", {}))
        return self.async_show_form(
            step_id="sfc_relay",
            data_schema=vol.Schema({
                vol.Optional("relay_location", default=node["code"] if node else sfc.OFF):
                    self._picker(locations, multiple=False),
                vol.Optional("relay_network", default=access.get("network", sfc.NETWORK_ALL)):
                    self._picker([SelectOptionDict(value=o, label=o) for o in sfc.NETWORK_OPTIONS], multiple=False),
                vol.Optional("relay_device", default=access.get("device", sfc.DEVICE_ALL)):
                    self._picker([SelectOptionDict(value=o, label=o) for o in sfc.DEVICE_OPTIONS], multiple=False),
                vol.Optional("allowed_devices", default=sfc.format_serial_lines(access.get("devices", []))):
                    TextSelector(TextSelectorConfig(multiline=True)),
            }),
            description_placeholders=placeholders,
            errors=errors,
        )

    # ---- Settings ---------------------------------------------------------

    async def async_step_settings(self, user_input=None):
        """Polling, SSL and which clients to track."""
        if user_input is not None:
            # Update the options
            return self.async_create_entry(title="", data=user_input)

        # Fill the form with current values (options override setup data)
        current = {**self.entry.data, **self.entry.options}
        tracked = [client_util.norm_mac(m) for m in current.get(CONF_TRACKED_CLIENTS, [])]

        # Clients the router knows now, plus any tracked ones that are offline.
        choices: dict[str, str] = {}
        coordinator = (
            self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id, {}).get("coordinator")
        )
        router_clients = ((coordinator.data or {}).get("clients") or {}).get("client", []) if coordinator else []
        for client in sorted(router_clients, key=lambda c: (client_util.client_name(c) or "~").lower()):
            if client_util.is_mac(client.get("mac")):
                choices[client_util.norm_mac(client["mac"])] = client_util.label(client)
        for mac in tracked:
            choices.setdefault(mac, f"{mac} (not connected)")

        return self.async_show_form(
            step_id="settings",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_VERIFY_SSL,
                        default=current.get(CONF_VERIFY_SSL, True),
                    ): bool,
                    vol.Optional(
                        CONF_POLL_FREQUENCY,
                        default=current.get(CONF_POLL_FREQUENCY, DEFAULT_POLL_FREQUENCY),
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=300)),
                    vol.Optional(
                        CONF_TRACKED_CLIENTS,
                        default=tracked,
                    ): cv.multi_select(choices),
                    vol.Optional(
                        CONF_SFC_CONTROL,
                        default=current.get(CONF_SFC_CONTROL, False),
                    ): bool,
                }
            ),
        )
