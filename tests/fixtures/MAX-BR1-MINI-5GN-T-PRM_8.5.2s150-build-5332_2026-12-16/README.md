# Peplink MAX BR1 Mini 5G, firmware 8.5.2s150 build 5332 (second capture)

Captured 2026-12-16 with `tests/capture_fixtures.py`, same router as
`../MAX-BR1-MINI-5GN-T-PRM_8.5.2s150-build-5332/` (kept separate so the tests on
the first capture stay as they are). Anonymised the same way.

New in this capture:

| File | Notes |
|---|---|
| `status.client.detail.json` | `status.client?infoType=signalStrength`, the integration's client call: signal, speed (kbps) and lease for every client, inactive ones included |
| `status.pepvpn.json` | SpeedFusion Connect turned on: one profile `SFC-ATL` (type `SFC Client`, not in Peplink's documented type list), connected to Peplink's `SFC-ATL-023` |
| `status.pepvpn.lite.json` | `lite=yes`: unlike the docs say, status is still returned; peers carry only serial and status |
| `config.gpio.json` | Read-only POST (empty list, `reference: true`): no GPIO configured; pin 1 `IGN I/P` digital input (input or ignition sensing), pin 2 `I/O` digital input or output (`wan_status`, `toggle_high`, `toggle_low`). No analog input. Settings only, no live pin state |

Starlink was unplugged ("No Cable Detected").
