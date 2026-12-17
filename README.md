# Peplink Router for Home Assistant

[![Marketplace](https://img.shields.io/badge/Marketplace-Catalog-41BDF5.svg?style=for-the-badge)](https://www.home-assistant.io/integrations/marketplace/)
[![GitHub Release][releases-shield]][releases]
[![License][license-shield]](LICENSE)

Monitor and control a Peplink / Pepwave router from Home Assistant over its local API: WAN status and cellular signal, traffic, connected clients, GPS, WAN and routing-mode controls, and Wi-Fi WAN scanning and joining.

> **Origin:** Peplink Router began as a fork of [Peplink Local](https://github.com/weirded/ha-peplink-local) by Stefan Zier (Apache 2.0, see [NOTICE](NOTICE)) and is now developed separately. It uses its own integration domain (`peplink_router`), so it can be installed alongside or instead of Peplink Local without clashing.

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=chicagoandy&repository=ha-peplink-router&category=integration)

## Features

- **Local Communication**: Communicates directly with your Peplink router over your local network
- **WAN Status Sensors**: 
  - Connection Status (connectivity sensor)
  - Download Rate (data rate sensor)
  - Upload Rate (data rate sensor)
  - WAN Type (text sensor)
  - WAN Name (text sensor)
  - WAN IP Address (text sensor)
  - WAN Up Since (timestamp sensor)
  - Cellular WANs: signal (level, RSRP, RSRQ, SINR, RSSI), carrier, technology, band, active SIM, roaming, and **Modem Temperature** (°C, firmware 8.4.1+)
  - **Bandwidth Allowance Monitor** (for each WAN, and each cellular SIM, with the monitor switched on in the router): **Allowance Usage** and **Allowance Limit** (shown in GiB by default: the router counts 1 GB as 1024 MB, so a 200 GB limit reads 200 GiB), **Allowance Used** (% of the limit) and **Allowance Reset** (the next reset date, from the router's start day). Read every 5 minutes; monitors switched on later appear after reloading the integration
- **Router Sensors**:
  - Serial Number (diagnostic sensor)
  - Device Name (diagnostic sensor)
  - Firmware Version (diagnostic sensor)
- **GPS Tracking** (for GPS-enabled Peplink routers):
  - Device Tracker Entity (for mapping and zone detection)
  - Speed Sensor (meters per second)
  - Altitude Sensor (meters)
  - Heading Sensor (degrees)
- **Connected Clients**: one sensor with the number of active clients and the full list as its `clients` attribute: name, IP, MAC, connection type, SSID, VLAN, Wi-Fi signal (`signal_dbm`, `signal_level` 1–5), live speed (`download_kbps`, `upload_kbps`) and DHCP lease (`lease_expires_in` seconds, `lease_type`). Tracked clients carry the same data as attributes
- **SpeedFusion Connect (beta)**: turn on **Configure → SpeedFusion Connect controls (beta)**. Then, on the router's page:
  - **Add exit node**: pick a location (A–Z, up to 3). It appears under the router's **Connected devices** as e.g. **Atlanta (ATL) exit node**, like a WAN. On that page: **Connected** and **Tunnel status**; **Tunnels** (how many, with each tunnel's name, status and WAN priorities as attributes; tunnels are edited in the web admin); **Clients**, **Apps** and **Wi-Fi networks** going through it (by name); **Apps – add / remove** (Zoom, Teams, Office 365...), **Clients – add / remove** (any device on the router), **Wi-Fi networks – add / remove** (type **Wi-Fi networks – new name**, then pick the network to copy under add); and **Remove exit node** (under Controls). The selects act as soon as you pick, then go blank again. The router decides by app first, then Wi-Fi network, then client.
  - **Remove exit node**: pick a configured exit node to remove it (the same as the button on its page). Adding or removing an exit node posts a notification, since the page you used does not change by itself.
  - **Entry node** (relay mode: lets other Peplink devices on your account come in through this router): pick a relay city to turn it on (None turns it off). It appears as an **entry node** device with **Connected**, **Connected devices**, **Network access**, **Device access**, **Allowed devices – add** (type a serial number, optionally a note, and press Enter) and **Allowed devices – remove**.

  Beta: built from recordings of the web admin on a BR1 Mini 5G (firmware 8.5.2); exit nodes and the entry node use the router's undocumented web admin API, so a firmware update could break them. The relay's sharing code is never shown in Home Assistant.
- **SIM Priority** (each cellular WAN, diagnostic): the router's SIM order with the web admin's names, e.g. `Peplink eSIM → SIM A + SIM B` (`+` means the same priority group, used together), with `groups` and `disabled` attributes. Re-read every 10 minutes and after a change.
- **SIM Priority – <SIM>** selects (each cellular WAN, one per SIM the web admin shows: SIM A, SIM B, RemoteSIM, FusionSIM, Peplink eSIM): `Off` or `1`–`3`, like the web admin's Custom Selection. SIMs with the same number are used together, `1` first. A physical slot's select has a `card_detected` attribute. Turning off the last SIM is refused.
- **SpeedFusion VPN** (each SpeedFusion profile on the router): a **SpeedFusion *profile*** connectivity sensor (on while connected) and a **SpeedFusion *profile* Status** sensor (`start`, `authen`, `tunnel`, `route`, `conflict`, `connected`) with its peers' names and status as attributes. Profiles added later appear after reloading the integration; routers without SpeedFusion simply get none
- **Client Tracking (opt-in)**: pick clients under **Configure → Clients to track** to get a device tracker for each, e.g. phones for presence or devices with no integration of their own
- **New Client Event**: `peplink_router_new_client` fires when a device that has never been seen before joins the network (event data: `mac`, `name`, `ip`, `connection_type`, `ssid`), handy for "unknown device" alerts
- **Traffic Statistics**:
  - WAN Download (data rate sensor)
  - WAN Upload (data rate sensor)
  - Total Download (data rate sensor)
  - Total Upload (data rate sensor)
- **Controls** (they change the router's configuration):
  - **Enabled** switch per WAN (`config.wan.connection`, then apply)
  - **WAN Routing Mode** select per WAN: NAT or IP Forwarding (then apply)
  - **WAN Priority** select per enabled WAN (and a WAN Priority sensor): priority group 1-4, 1 = highest (then apply). WANs in a lower group are used only when every WAN above is down; swap two WANs' groups to change which one is preferred
  - **Reset Cellular Module** and **Rescan Cellular Network** buttons for cellular WANs
  - **Reboot** button for the router
  - **Reboot / Stow / Unstow Starlink** buttons for a WAN named "Starlink" (firmware 8.5.0+, needs a Care Plan)
- **Wi-Fi WAN networks** (for each Wi-Fi WAN; the controls are unavailable while that WAN is disabled):
  - **Scan Networks** button, **Nearby Networks** sensor (count; list with signal, channel, security, saved)
  - **Saved Networks** sensor (count; list with security, auto-connect and priority; passwords are never shown)
  - **Network** select: networks in range and saved networks. Choosing one does not join it
  - **Password** box and **Join** button: choose a network, type its password if it needs one (Enter joins right away), or just press Join for open and saved networks. The box is write-only: it always reads empty and the password is kept in memory only
  - **Forget** and **Disconnect Wi-Fi** buttons
  - **Last Join Result** sensor: Connected / Wrong password / Network not found / Timed out
  - Actions `peplink_router.join_wifi` (with password, for new networks) and `peplink_router.forget_wifi`, targeting the Network select
- **WAN health check**: action `peplink_router.set_health_check`, targeting a WAN's Enabled switch, changes retries, timeout, interval and recovery retries (the check method is kept). Useful for Starlink in motion, whose 1-second satellite gaps otherwise trip a strict check and fail over to cellular
- **Configurable Polling**: Adjust how frequently the integration polls your router (default: 5 seconds)

## Requirements

- The router must be accessible on your local network
- An admin login for your Peplink router (used once during setup, see below)
- Peplink firmware version 8.1.1 or higher

## Installation

### Marketplace Installation (Recommended)

The Marketplace is built into Home Assistant 2026.11 and later, so there is nothing to install first. The first time you use it, accept its warning under **Settings** > **Marketplace**.

Peplink Router is listed in the Marketplace catalog.

1. Go to **Settings** > **Marketplace** and search for **Peplink Router**, or select the **Open your Home Assistant instance** button above
2. On the Peplink Router page, select **Install**, check the version, then select **Install** again
3. If Home Assistant asks for a restart, use the repair under **Settings** > **System** > **Repairs**
4. Add the integration as described under [Configuration](#configuration)

### Manual Installation

1. Download the latest release from the [GitHub repository](https://github.com/chicagoandy/ha-peplink-router)
2. Extract the `custom_components/peplink_router` directory into your Home Assistant's `custom_components` directory
3. Restart Home Assistant

## Configuration

Once the integration is installed, Home Assistant usually finds the router by itself (the Marketplace does not suggest the integration before it is installed): a **Peplink Router** card appears under **Settings** > **Devices & Services** > **Discovered** with the address filled in. Select **Add** and continue from step 3. If no card appears, add it by hand:

1. Go to **Settings** > **Devices & Services** > **Add Integration**
2. Search for "Peplink Router"
3. Enter the following information:
   - **IP Address**: The IP address of your Peplink router
   - **Username** and **Password**: an admin login for your Peplink router (used once, not stored)
   - **Verify SSL** (optional): Disable this if your router uses a self-signed certificate
   - **Polling Frequency** (optional): How often to poll the router for updates (in seconds, default: 5)
   - **Advanced** (collapsed, optional):
     - **API client name**: the client to reuse or create (default "Home Assistant"). Some routers refuse to add a second API client; if yours already has one (for example "HA", used by a REST sensor), enter its name to reuse it
     - **Client ID** and **Client secret**: use an existing client directly. The admin login is then not needed. A read-only client shows data but can't run the controls
4. Click "Submit"

### How Home Assistant signs in

Setup uses your admin login once to create an **API client** named "Home Assistant" on the router (or reuse the one already there), then signs out. Home Assistant stores only that client's ID and secret, never your admin password. It uses them to get short-lived access tokens (48 hours on current firmware), held in memory and renewed automatically.

- **One client, reused:** setup, signing in again and retries all reuse the router's existing read-write "Home Assistant" client (or the name set under Advanced), so clients don't pile up. This matters because the router's web UI doesn't show API clients; only the API can list or remove them (`GET /api/auth.client`, and `POST /api/auth.client` with `{"action": "remove", "clientId": "..."}`, both with an admin login).
- **To revoke access**, remove the "Home Assistant" API client with the API call above. Home Assistant then asks you to sign in again (Settings → Devices & services → Peplink Router), which creates a new client.
- **Entries set up before 1.0.0-beta7** stored the admin login. The first time a newer version starts, it creates the API client with that login and deletes the stored password.
- **Removing the integration** leaves the API client on the router (removing one needs the admin login). Adding the integration again reuses it.

## WAN Routing Mode: NAT vs IP Forwarding

Each WAN has a **WAN Routing Mode** select (under **Configuration** on the WAN's device page) with two options. Changing it saves the setting on the router and applies the configuration, so that WAN, and possibly others, may drop briefly while the router applies it.

### NAT (default, and the right choice almost always)

The router replaces the addresses of your LAN devices with the WAN's own IP address on the way out, so every device shares that one address. The WAN needs only one IP address, and your LAN devices are hidden behind the router: nothing on the internet can reach them unless you set up port forwarding.

Use NAT for cellular, Starlink, Wi-Fi WAN and practically every home or campground connection.

### IP Forwarding

The router routes traffic without translating it, so LAN devices keep their own addresses on that WAN. It only affects traffic leaving through that WAN; traffic through other WANs is still translated.

Use it only when:

- Your ISP has assigned you a block of public IP addresses, routes it to this router, and your LAN devices use those public addresses, or
- An upstream router already does NAT and you want to avoid double NAT. That router then needs a static route back to your LAN subnet through the Peplink.

If neither is true, switching a WAN to IP Forwarding cuts LAN devices off from the internet over that WAN, because the other end does not know how to send replies back to your private addresses. With public addresses, your LAN devices are also directly reachable from the internet, so check the router's firewall rules.

To switch from an automation or script:

```yaml
action: select.select_option
target:
  entity_id: select.wan_1_routing_mode   # your WAN's WAN Routing Mode select
data:
  option: NAT   # or "IP Forwarding"
```

## Wi-Fi WAN Networks

Each Wi-Fi WAN (Wi-Fi as WAN, e.g. campground or marina Wi-Fi) gets its own device with the controls below. They work only while that WAN is enabled; while it is disabled they show as unavailable.

### Scanning for networks

1. Open the Wi-Fi WAN's device under **Settings** > **Devices & services** > **Peplink Router**
2. Press **Scan Networks**
3. **Nearby Networks** shows how many networks were found. Its `networks` attribute lists each one with signal, channel, security and whether it is saved, strongest first, and `last_scan` says when the scan ran

Scan results are kept until the next scan, or until Home Assistant restarts or the integration reloads. Hidden networks (no name) are not listed; join them with the action below.

### Joining a network

1. Pick the network in the **Network** select. It lists the networks from the last scan, then saved networks that are out of range. Choosing a network does not join it
2. Then either:
   - **Open or saved network:** press **Join**
   - **New secured network:** type the password in **Password** and press Enter (or press **Join**). The router saves the password, so next time **Join** is enough
3. Watch **Last Join Result**: *Connected*, *Wrong password*, *Network not found*, *Timed out* or *Failed*. A join usually takes 20–60 seconds

The Network select's attributes show whether the chosen network is in range, needs a password, is saved, and its security and signal.

The **Password** box is write-only: it always reads empty, and the password is kept only in memory until it is sent to the router. Enterprise networks (WPA-EAP / 802.1X) cannot be joined from Home Assistant; set them up on the router's web page.

### Removing a saved network

1. Pick the saved network in the **Network** select
2. Press **Forget**. The router deletes the network and its password, and disconnects if it is in use. Consider adding a confirmation to this button on dashboards

**Saved Networks** lists the networks the router has saved, with security, auto-connect and priority (passwords are never shown). To drop the current connection without deleting anything, press **Disconnect Wi-Fi**.

### Actions for automations and scripts

Both actions target the Wi-Fi WAN's **Network** select. Without `ssid` they use the network chosen in it.

```yaml
# Join a network (password only needed for a new secured network)
action: peplink_router.join_wifi
target:
  entity_id: select.wi_fi_wan_network   # your WAN's Network select
data:
  ssid: CampgroundWiFi
  password: !secret campground_wifi_password

# Delete a saved network
action: peplink_router.forget_wifi
target:
  entity_id: select.wi_fi_wan_network
data:
  ssid: CampgroundWiFi
```

Scanning and disconnecting are buttons, so use `button.press` on **Scan Networks** or **Disconnect Wi-Fi**.

## GPS Features

The GPS tracking features are automatically enabled when your Peplink router has GPS capabilities. This is particularly useful for mobile routers like MAX Transit or MAX BR1 series with cellular connectivity.

- **Device Tracker**: The router's GPS location will appear on your Home Assistant map and can be used with zones
- **Sensors**: Speed, altitude and heading sensors provide additional data about the router's movement and orientation
- **Accuracy**: GPS accuracy is calculated based on horizontal dilution of precision (HDOP) when available

## Contributing

Contributions to improve the integration are welcome! Please feel free to submit a pull request or open an issue on the [GitHub repository](https://github.com/chicagoandy/ha-peplink-router).

## License

This project is licensed under the Apache License 2.0 - see the LICENSE file for details.

[releases-shield]: https://img.shields.io/github/v/release/chicagoandy/ha-peplink-router?include_prereleases&style=for-the-badge&cacheSeconds=3600
[releases]: https://github.com/chicagoandy/ha-peplink-router/releases
[license-shield]: https://img.shields.io/github/license/chicagoandy/ha-peplink-router?style=for-the-badge&cacheSeconds=3600
