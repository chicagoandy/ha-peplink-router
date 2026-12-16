# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

This is a Home Assistant custom integration (`peplink_router`) for monitoring Peplink routers via their local API. It is distributed through the Home Assistant Marketplace (catalog listing) and requires Home Assistant 2025.1.0+.

## Dependencies

All `homeassistant.*` imports can be assumed to exist at runtime — do not attempt to install or verify them locally. The integration runs inside Home Assistant which provides these packages.

## Development Commands

**Run the standalone API test against a real router:**
```bash
# Copy and configure .env first
cp .env.example .env  # or let standalone_test.py generate it
# Then run:
bash tests/run_api_test.sh
# Or directly:
python3 tests/standalone_test.py
```

The test script requires a `.env` file in the project root with:
```
PEPLINK_ROUTER_IP=192.168.1.1
PEPLINK_USERNAME=admin
PEPLINK_PASSWORD=your_password
PEPLINK_VERIFY_SSL=false
```

Test output (raw JSON responses from each API endpoint) is saved to `tests/output/`.

## Releasing

Publish a GitHub release with a version tag (e.g. `v1.0.0`). `.github/workflows/release.yaml` writes the tag (without the `v`) into `manifest.json`, zips `custom_components/peplink_router` and attaches `peplink_router.zip` to the release; `hacs.json` (`zip_release`) makes the Marketplace install that zip. So the `version` in `manifest.json` on `main` is not what users see, and doesn't need bumping by hand.

## Architecture

### Data Flow

`PeplinkAPI` (peplink_api.py) → `PeplinkDataUpdateCoordinator` (__init__.py) → platform entities (sensor.py, binary_sensor.py, device_tracker.py)

The coordinator calls seven API methods in parallel via `asyncio.gather`:
1. `get_wan_status()` → WAN connection info
2. `get_clients()` → connected client devices: `status.client?infoType=signalStrength` (`CLIENT_DETAIL_QUERY`), which on a BR1 Mini 5G (fw 8.5.2) adds `signal`, `speed` (kbps) and `lease` to the default fields, inactive clients included; if the router refuses it, the plain call
3. `get_system_info()` → web-UI call returning device info (model, serial, name) and system time (hourly; cached between reads, retried after 5 min on failure)
4. `get_traffic_stats()` → per-WAN bandwidth rates
5. `get_location()` → GPS data from documented `/api/info.location` (returns `gps: false` if the router has no GPS)
6. `get_bandwidth_allowance()` → Bandwidth Allowance Monitor from documented `/api/status.wan.connection.allowance` (every 5 min, `ALLOWANCE_INTERVAL`; optional), parsed by `allowance.parse` into `{wan_id: {sim_id or "": monitor}}`; `PeplinkAllowanceSensor` (usage, limit, % used, next reset date) per enabled monitor

7. `get_speedfusion_status()` → documented `status.pepvpn?infoType=profile%20peer` (beta), parsed by `speedfusion.parse` into `{profile_id: {name, status, connected, type, peer_count, connected_peers, peers}}` (peer serials, IDs and routes are left out); optional, a refusal is only logged at debug (many routers have no SpeedFusion). One status sensor and one connectivity binary sensor per profile, on the router device. There is no on/off control, and none is built on `config.pepvpn.profile`: Peplink marks that endpoint for deprecation, and deprecated endpoints are not used here. Control waits for a documented, non-deprecated way to enable or disable a profile. `tests/capture_fixtures.py` records `status.pepvpn` for the status tests.

SIM priority comes from `config.wan.connection` `cellular.scheme` (read with the saved Wi-Fi networks every 10 minutes, `async_refresh_wifi_saved`), parsed by `sims.parse` into priority groups; `PeplinkSimPrioritySensor` per cellular WAN. Read only on purpose: `cmd.wan.cellular` takes a strict order and disables every SIM not listed, which would flatten groups such as SpeedFusion Connect 5G → SIM 1 + SIM 2 → eSIMs.

All coordinator data is stored under `hass.data[DOMAIN][entry_id]["coordinator"].data` as a flat dict with keys: `wan_status`, `clients`, `traffic_stats`, `device_info`, `system_time`, `location_info`, `allowance`, `speedfusion`.

### API Layer (peplink_api.py)

Two API bases are used. Prefer the documented one wherever it has the data:
- **Documented API**: `https://{host}/api/` — authentication (`/api/login`, `/api/auth.client`, `/api/auth.token.grant`), WAN status, clients, GPS (`/api/info.location`), firmware version (`/api/info.firmware`). Where a documented endpoint exists, the web-UI API is not used for that data, not even as a fallback, Wi-Fi WAN and configuration commands. WAN status and clients are required: if they fail, the update fails.
- **Undocumented web-UI API**: `https://{host}/cgi-bin/MANGA/api.cgi?func=<function>&_=<timestamp>` — only for data with no documented endpoint: traffic rates (`status.traffic`) and model/serial/name (`status.system.info`). Peplink's API docs (through firmware 8.6.0) have no equivalent. These calls are optional: a failure empties only their sensors and logs one warning (`PeplinkDataUpdateCoordinator._optional`).

Authentication uses an **API client** (client ID + secret, `scope: api`), never a stored admin password. The config flow (and the reauth flow) signs in once with the admin login (`/api/login`, `bauth` cookie), reuses the router's read-write client named "Home Assistant" if one exists (`GET /api/auth.client`, which returns secrets) or creates it with `POST /api/auth.client` (`action: add`) — `get_or_create_api_client`, so retries never pile up clients (the router's web UI can't show or remove them) — logs out, and stores only `client_id`/`client_secret`. The setup and reauth forms have a collapsed **Advanced** section (`SECTION_ADVANCED`, parsed by `api_client_choice`): an API client name to reuse or create instead of "Home Assistant" (stored as `client_name` for reauth; some routers, e.g. a B One 5G on 8.6.1, answer 401 to adding a second client), or a client ID and secret used as-is, in which case no admin login is needed. At runtime `PeplinkAPI` gets tokens from `/api/auth.token.grant`, keeps them in memory, renews them 10 minutes before `expiresIn` (or on any 401, retrying the request once) and sends them as the `accessToken` query parameter on every request, documented and web-UI (`cgi-bin`) alike, GET and POST (verified on a BR1 Mini, fw 8.5.2). A rejected client raises `PeplinkAuthFailed` → `ConfigEntryAuthFailed` (reauth); an unreachable router, or a temporary error from it (`"Internal Error"`, HTTP/code 5xx, busy — `_is_temporary_failure`), is not an auth failure: setup is retried (`ConfigEntryNotReady`). Seen after an HA upgrade: the grant answered "Internal Error" and the same client worked moments later. Entries that still hold `username`/`password` are converted in `async_setup_entry` (`_async_replace_admin_login`). The admin login (`connect()` without a client) follows the same split: a rejected login raises `PeplinkAuthFailed` (config flow: `invalid_auth`; migration: reauth), while an unreachable or busy router returns `False` (config flow: `cannot_connect`; migration: `ConfigEntryNotReady`). A 401 that persists after signing in again raises `PeplinkUnauthorized` (a `PeplinkCommandError`, carrying the router's message): the sign-in worked but the account may not make that request — in the config flow that is `api_client_failed`, with the router's answer logged. The config flow stores the host via `normalize_host` (drops a pasted `https://` and trailing `/`, keeps a port). Tokens are redacted from logged errors. The `_` parameter in CGI requests is the current Unix timestamp in milliseconds.

### Config entries and translations

- DHCP discovery (`manifest.json` `dhcp`, `async_step_dhcp`): Home Assistant's DHCP discovery also scans the LAN hourly (ARP table plus reverse DNS), so the gateway router is found by its Peplink/Pepwave MAC prefix (`discovery.PEPLINK_OUIS`; keep it in step with the manifest) as long as its DNS answers a PTR for its own IP (verified on a BR1 Mini: `max-br1-3499`). The flow pre-fills the host on the normal setup form and stores the MAC as `mac`, which becomes a `CONNECTION_NETWORK_MAC` on the router device; with `registered_devices` a later discovery of that MAC updates the host (keeping a custom port). `registered_devices` also routes tracked clients' MACs here: anything that is neither a known router MAC nor a Peplink prefix aborts (`not_peplink_router`). An entry already set up at the discovered IP just learns the MAC. Until sign-in gives the serial, the MAC is the flow's unique ID (so "Ignore" sticks); `_async_set_unique_id` replaces it with the serial later if setup could not read one.
- The config entry's unique ID is the router's serial number (`router_unique_id`), so a router can't be added twice; adding it again at a new address updates the host. Reauth aborts with `wrong_device` if the address now answers as another router. Entries made before unique IDs get one at setup (`_async_set_unique_id`). The serial comes from the optional web-UI call, so an entry may have none.
- `translations/en.json` must be an exact copy of `strings.json`: custom integrations read only `translations/<lang>.json` at runtime (`tests/test_translations.py` fails otherwise). Edit `strings.json`, then copy it over `en.json`.

### Entity Model

Each WAN connection creates a sub-device (via `via_device`) linked to the main router device. WAN entities use `identifiers={(DOMAIN, f"{entry_id}_wan{wan_id}")}`.

- **sensor.py**: Defines `SENSOR_TYPES` tuple of `PeplinkSensorEntityDescription` (with `value_fn` lambdas). Static sensors (device info, GPS, system traffic) use `PeplinkSensor`. Per-WAN sensors use `PeplinkWANSensor`, which routes traffic data from `traffic_stats` and connection data from `wan_status`.
- **binary_sensor.py**: One `connection_status` binary sensor per enabled WAN, checking if `message.startswith("Connected")`.
- **device_tracker.py**: `PeplinkClientTracker` (one per client MAC) + optional `PeplinkGPSTracker` if GPS is available.

### Key Data Structure Notes

- `wan_status["connection"]` is a list of dicts, each with `"id"` field (integer)
- `traffic_stats["stats"]` is a list with `"wan_id"` field — matched to WAN connections by string comparison
- `system_info` from `get_system_info()` is one CGI call (`infoType=device systemTime`)
- GPS sensors/tracker are only created if `location_info["gps"] == True` and valid lat/lon exist
- Router temperature and fan sensors were dropped (uncommon on RV/mobile models); cellular WANs have a documented Modem Temperature sensor instead
