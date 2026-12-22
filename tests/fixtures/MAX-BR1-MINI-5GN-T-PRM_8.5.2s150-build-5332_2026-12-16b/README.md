# Peplink MAX BR1 Mini 5G, firmware 8.5.2s150 build 5332 (third capture)

Captured 2026-12-16 after the web-admin recording, with the test SFC exit
nodes and routing rules removed again. Anonymised like the others.

| File | Notes |
|---|---|
| `config.speedfusionConnectProtect*.json` | Documented `/api/` path works: the plain read returns `accessPoint`, `client`, `saas` and `server` lists (all empty here); `?infoType=client`, `accessPoint`, `saas` return one list each, as the integration reads them |
| `cgi.config.speedfusionConnectProtect.profile.json` | No exit nodes (`order: []`), the 42 locations and a `hash` |
| `status.pepvpn*.json` | `response: {}`: with no exit nodes there are no SpeedFusion profiles |
| `config.ssid.profile.json` | One Wi-Fi network; key scrubbed |
| `status.client.full.json` | `outputWeight=full`: same fields as `status.client.detail.json` (`infoType=signalStrength`), so no per-client routing in the client list |
| `config.gpio.json` | As in the second capture |
