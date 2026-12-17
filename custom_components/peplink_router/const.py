"""Constants for the Peplink Router integration."""

DOMAIN = "peplink_router"

# Configuration
CONF_HOST = "host"
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_VERIFY_SSL = "verify_ssl"
CONF_POLL_FREQUENCY = "poll_frequency"
CONF_CLIENT_ID = "client_id"
CONF_CLIENT_SECRET = "client_secret"
API_CLIENT_NAME = "Home Assistant"  # name of the API client created on the router
CONF_CLIENT_NAME = "client_name"  # API client to reuse or create (config flow, Advanced)
SECTION_ADVANCED = "advanced"  # collapsed config-flow section: client name or ID/secret
CONF_MAC = "mac"  # router LAN MAC, learned from DHCP discovery (device connection)

# Defaults
DEFAULT_PORT = 443
DEFAULT_VERIFY_SSL = False
DEFAULT_POLL_FREQUENCY = 5  # seconds
SCAN_INTERVAL = 30  # seconds

# Attributes
ATTR_WAN_ID = "wan_id"
ATTR_CLIENT_NAME = "client_name"
ATTR_CLIENT_MAC = "mac_address"
ATTR_CLIENT_IP = "ip_address"

# Options
CONF_TRACKED_CLIENTS = "tracked_clients"  # MAC addresses with a device tracker
# SpeedFusion Connect exit nodes and routing controls (web admin API, opt-in)
CONF_SFC_CONTROL = "sfc_control"

# Events
EVENT_NEW_CLIENT = f"{DOMAIN}_new_client"  # a MAC never seen before connected
