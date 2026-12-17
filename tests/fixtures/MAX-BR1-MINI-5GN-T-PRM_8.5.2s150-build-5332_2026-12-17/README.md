# Peplink MAX BR1 Mini 5G, firmware 8.5.2s150 build 5332 (2026-12-17)

Two files from a capture with `tests/capture_fixtures.py`, taken after a second
tunnel ("tester") was added to the Atlanta exit node. Only these two are kept:
the rest of that capture adds nothing new.

- `cgi.config.speedfusionConnectProtect.profile.json`: exit nodes ATL (tunnel 1,
  ID 60000, `tunnel.chain [60000, 60002]`), NYC (one tunnel, no `tunnel` key)
  and ATL tunnel 2 (ID 60002, `tunnel {id: 2, name: "tester"}`, same `cityCode`
  and `name` as tunnel 1, `enable: false`, its own WAN priorities).
- `status.pepvpn.json`: with two tunnels the profiles are named
  `SFC-ATL (1)` and `SFC-ATL (2 - tester)`; NYC stays `SFC-NYC`.

See also `../webui/sfc-tunnel-edit/` and `../webui/sfc-tunnel-add-remove/`.
