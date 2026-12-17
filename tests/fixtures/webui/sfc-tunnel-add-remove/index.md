# Web admin recording: sfc-tunnel-add-remove

| # | Page | Call | HTTP |
|---|---|---|---|
| 1 | mode=config&option=sfcloud_location | `GET config.lan.profile → ok` | 200 |
| 2 | mode=config&option=sfcloud_location | `GET config.wan.connection → ok` | 200 |
| 3 | mode=config&option=sfcloud_location | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 4 | mode=config&option=sfcloud_location | `POST config.speedfusionConnectProtect.profile add → ok` | 200 |
| 5 | mode=config&option=sfcloud_location | `GET config.lan.profile → ok` | 200 |
| 6 | mode=config&option=sfcloud_location | `GET config.wan.connection → ok` | 200 |
| 7 | mode=config&option=sfcloud_location | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 8 | mode=config&option=sfcloud_location | `POST config.speedfusionConnectProtect.profile replace → ok` | 200 |
| 9 | mode=config&option=sfcloud_location | `GET config.lan.profile → ok` | 200 |
| 10 | mode=config&option=sfcloud_location | `GET config.wan.connection → ok` | 200 |
| 11 | mode=config&option=sfcloud_location | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 12 | mode=config&option=sfcloud_location | `POST config.speedfusionConnectProtect.profile replace → ok` | 200 |
| 13 | mode=config&option=sfcloud_location | `GET config.lan.profile → ok` | 200 |
| 14 | mode=config&option=sfcloud_location | `GET config.wan.connection → ok` | 200 |
| 15 | mode=config&option=sfcloud_location | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 16 | mode=config&option=sfcloud_location | `GET info.noop → ok` | 200 |
| 17 | mode=config&option=sfcloud_location | `POST config.speedfusionConnectProtect.profile replace → ok` | 200 |
| 18 | mode=config&option=sfcloud_location | `POST config.speedfusionConnectProtect.profile remove → ok` | 200 |
| 19 | mode=config&option=sfcloud_location | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 20 | mode=config&option=sfcloud_location | `GET info.noop → ok` | 200 |
| 21 | mode=config&option=sfcloud_location | `GET info.menu → ok` | 200 |
| 22 | mode=config&option=sfcloud_location | `GET status.system.info → ok` | 200 |
| 23 | mode=config&option=sfcloud_location | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 24 | mode=config&option=sfcloud_location | `POST cmd.config.apply → ok` | 200 |

Recorded 2026-12-17 with a throwaway Miami node:
- call 4: add MIA (the usual add, ID 60003).
- call 8: add a second tunnel: `replace` with tunnel 1 and a new entry
  `{id: 0, masterId: 60003, tunnel: {name, id: 3}}`; the router gives it ID
  60004 and numbers it tunnel 2 (`chain [60003, 60004]`).
- call 12: remove that tunnel: `replace` with tunnel 1 only.
- call 17: add a tunnel again ("test2").
- call 18: remove the whole node (`remove`, id 60003, name SFC-MIA): both
  tunnels go (calls 19 and 23 list only ATL, its tunnel 2 and NYC).
- call 24: Apply Changes.

Not converted (not an api.cgi call): just before call 18 the page posted
`admin.cgi` `section=MVPN_test_delete&ruleid=60003&vpn_name=SFC-MIA`
(answered "Success"), probably clearing a SpeedFusion speed test. The
integration does not send it.
