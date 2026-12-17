# SIM priority change (web admin, BR1 Mini 5G, fw 8.5.2)

Recorded 2026-12-17: WAN 2 (cellular) → Cellular Settings → SIM Card →
Custom Selection, SIM B changed from priority 2 to 3, Save.

The page sent one `POST /cgi-bin/MANGA/api.cgi` with
`func: config.wan.connection`, `action: update` and the whole WAN's settings.
Only the `cellular.scheme` part is kept here (`request_body_excerpt`), with the
scheme the router answered with (`saved_scheme`).

- The page sends the five sources it shows (`cellular.sim.order`); disabled
  ones carry `priority: 1`.
- It does not send `eSim1` / `eSim2` (slots for your own eSIM profiles), and
  the router keeps them: the update is merged.

The raw HAR is not committed.
