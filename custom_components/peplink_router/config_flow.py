"""Config flow for Peplink Router integration."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_USERNAME, CONF_PASSWORD, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    DOMAIN,
    API_CLIENT_NAME,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_POLL_FREQUENCY,
    CONF_TRACKED_CLIENTS,
    DEFAULT_POLL_FREQUENCY,
)
from . import clients as client_util
from .peplink_api import (
    PeplinkAPI,
    PeplinkAuthFailed,
    PeplinkCommandError,
    PeplinkSSLError,
    normalize_host,
)

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Optional(CONF_VERIFY_SSL, default=True): bool,
        vol.Optional(CONF_POLL_FREQUENCY, default=DEFAULT_POLL_FREQUENCY): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=300)
        ),
    }
)


async def validate_input(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """Sign in with the admin login once and create an API client.

    The admin login is only used here: Home Assistant stores the new API
    client's ID and secret, never the admin password. Returns the entry
    title and the data to store.
    """
    try:
        host = normalize_host(data[CONF_HOST])
    except ValueError as err:
        raise InvalidHost from err
    verify_ssl = data.get(CONF_VERIFY_SSL, True)
    session = async_get_clientsession(hass, verify_ssl=verify_ssl)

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
        client_id, client_secret = await admin.get_or_create_api_client(API_CLIENT_NAME)
    except PeplinkCommandError as err:
        # Signed in, but the router refused the API client: log its answer,
        # the form can only show a fixed message.
        _LOGGER.warning("Peplink %s would not give an API client: %s", host, err)
        raise ApiClientError from err
    finally:
        await admin.logout()

    # Check the new client works, and read the router's name with it.
    api = PeplinkAPI(
        host=host, session=session, verify_ssl=verify_ssl,
        client_id=client_id, client_secret=client_secret,
    )
    if not await api.connect():
        raise CannotConnect
    device_name = None
    try:
        device_name = ((await api.get_device_info()) or {}).get("device_info", {}).get("name")
    except Exception as err:  # noqa: BLE001 - the name is only a nicety
        _LOGGER.debug("Could not read the router name: %s", err)

    stored = {k: v for k, v in data.items() if k not in (CONF_USERNAME, CONF_PASSWORD)}
    stored[CONF_HOST] = host
    stored.update({CONF_CLIENT_ID: client_id, CONF_CLIENT_SECRET: client_secret})
    return {
        "title": device_name or f"Peplink Router ({host})",
        "data": stored,
    }


class ApiClientError(Exception):
    """The router would not create an API client (e.g. not an admin account)."""


class InvalidHost(Exception):
    """The host field is not a host name or IP address (optionally with a port)."""


class CannotConnect(Exception):
    """The router could not be reached, or answered with a temporary error."""


class PeplinkLocalConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Peplink Router."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        # Use user_input as defaults if provided, otherwise empty dict
        defaults = user_input or {}
        
        # Create a dynamic schema that uses the previous input as defaults
        schema = vol.Schema({
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")): str,
            vol.Required(CONF_PASSWORD): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
            vol.Optional(CONF_VERIFY_SSL, default=defaults.get(CONF_VERIFY_SSL, False)): bool,
            vol.Optional(CONF_POLL_FREQUENCY, default=defaults.get(CONF_POLL_FREQUENCY, DEFAULT_POLL_FREQUENCY)): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=300)
            ),
        })

        if user_input is not None:
            try:
                info = await validate_input(self.hass, user_input)
            except PeplinkAuthFailed:
                errors["base"] = "invalid_auth"
            except InvalidHost:
                errors["base"] = "invalid_host"
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except ApiClientError:
                errors["base"] = "api_client_failed"
            except PeplinkSSLError:
                errors["base"] = "ssl_error"
            except Exception:  # pylint: disable=broad-except
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                return self.async_create_entry(title=info["title"], data=info["data"])

        return self.async_show_form(
            step_id="user", data_schema=schema, errors=errors
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> FlowResult:
        """The router rejected the API client (removed, or secret changed)."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Ask for the admin login once to create a new API client."""
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                info = await validate_input(
                    self.hass,
                    {
                        CONF_HOST: entry.data[CONF_HOST],
                        CONF_VERIFY_SSL: {**entry.data, **entry.options}.get(CONF_VERIFY_SSL, True),
                        **user_input,
                    },
                )
            except PeplinkAuthFailed:
                errors["base"] = "invalid_auth"
            except InvalidHost:
                errors["base"] = "invalid_host"
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except ApiClientError:
                errors["base"] = "api_client_failed"
            except PeplinkSSLError:
                errors["base"] = "ssl_error"
            except Exception:  # pylint: disable=broad-except
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                data = {
                    k: v for k, v in entry.data.items() if k not in (CONF_USERNAME, CONF_PASSWORD)
                }
                data[CONF_CLIENT_ID] = info["data"][CONF_CLIENT_ID]
                data[CONF_CLIENT_SECRET] = info["data"][CONF_CLIENT_SECRET]
                self.hass.config_entries.async_update_entry(entry, data=data)
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME, default="admin"): str,
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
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

    async def async_step_init(self, user_input=None):
        """Configure opens the settings form."""
        return await self.async_step_settings(user_input)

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
                }
            ),
        )
