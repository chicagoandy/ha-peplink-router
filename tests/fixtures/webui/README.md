# Web admin recordings

Browser recordings (Chrome DevTools, "Save all as HAR (sanitized)") of the
router's web admin, converted with `tests/har_to_fixtures.py`: one JSON per
router call (method, query, body, the page it came from, response), and
`index.md` per recording with the calls in order. Anonymised like the API
captures.

The web admin talks to `/cgi-bin/MANGA/api.cgi` with `func=<name>`,
`webui=yes` and often `reference=yes` (adds option lists). These calls are
undocumented unless the function also exists in Peplink's API docs.

## sfc-recording (BR1 Mini 5G, fw 8.5.2, 2026-12-16)

All SpeedFusion Connect (SFC) pages: Choose SFC Location, Optimize Cloud
Application, Link Wi-Fi to SFC, Connect Clients to SFC.

**Exit nodes**: `config.speedfusionConnectProtect.profile` (undocumented)
- GET with `reference=yes&hash=true` (#9): configured locations keyed by
  profile ID (`cityCode`, `name` `SFC-<code>`, `enable`, WANs...), `order`,
  `reference.location` (all 42 choices: `auto`, `sfh` = [Relay Sharing], and
  each city with `cityCode`, `city`, `country`, `name`), and a top-level
  `hash`. Sent back with a GET, the hash makes an unchanged config answer
  `stat: notmodified`.
- POST `action: add` (#13): a full profile with `cityCode` (SFO here); the
  router names it `SFC-SFO`. POST `action: remove` (#16): `id` and `name`.
  Both carry the last `hash` (a config version check).
- Profile IDs are reassigned: this morning's capture had `SFC-ATL` as 60000,
  here 60000 is `SFC-MIA` and `SFC-ATL` is 60001. Key by `cityCode`, not ID.

**Routing**: `config.speedfusionConnectProtect` (documented as an `/api/`
endpoint; the web admin calls it on cgi-bin) with `infoType` `saas`,
`accessPoint` or `client`, and POST `action: replace` of a whole list:
- apps (#30, #35): `saas: [{cityCode, service, tunnelId}]`; `service` codes
  come from `reference.saas` (e.g. `ZOOM`, `SHPT`), not in Peplink's docs.
- Wi-Fi (#51): `accessPoint: [{cityCode, referenceSsid, ssid, tunnelId}]`.
- clients (#66, #73, #76): `client: [{cityCode, mac, tunnelId}]`.
- Responses add `sfh` (relay) per entry. `tunnelId` is 1 throughout.

**Every change is followed by `cmd.config.apply`** (documented).

`config.speedfusionConnectProtect.trafficPriority` (#5) answers
`["saas", "wlan", "client"]`: the order in which app, Wi-Fi and client rules
win.

## sfc-relay (BR1 Mini 5G, fw 8.5.2, 2026-12-16)

SFC > Setup Relay Mode: one access-control save, relay on (Dallas), relay off.
Relay has its own functions (all undocumented, web-UI API):

- `config.speedfusionConnectRelay`: GET with `reference=yes` (and `hash`)
  lists the relay (`order`, profile keyed by ID) and `reference.location`:
  only 18 cities offer relay (#5). POST `action: add` (#15) is the exit-node
  profile plus `speedfusionConnectRelay: {shareCode: ""}`; the router names
  it `SFC-RELAY-SERVER-<code>` and generates the share code (scrubbed: it
  lets other devices use this router's connection). POST `action: remove`
  (#18): `id`, `name`. Both carry the `hash`; then `cmd.config.apply`.
- `config.speedfusionConnectRelay.accessControl`: GET (#4) returned
  `deviceAccess: ""`, `deviceList: []` and no `networkAccess` (All
  networks). POST `action: replace` (#7) with `networkAccess: {block:
  "private"}`, `deviceAccess: null`, `deviceList: []`, plus the hash; then
  apply. Other Network/Device Access values not recorded yet.
- `status.speedfusionConnectRelay.incomingDevice` (#6): `{"stat": "ok"}`
  with no devices connected.

## sfc-relay-access (2026-12-16)

Relay access control, two saves (relay off):
- #3: Device Access "Block all except the allowed list" is `deviceAccess:
  "white"` with `deviceList: [{serialNumber, note, allow: true}]` (a test
  serial, scrubbed); Network Access "Protect private networks" is
  `networkAccess: {block: "private"}`.
- #7: the device removed: `deviceList: []`.
"Allow all remote devices" was read as `deviceAccess: ""` and sent as `null`
(sfc-relay #4, #7). "All networks" was read as no `networkAccess` at all
(sfc-relay #4); a save with it was not recorded.
