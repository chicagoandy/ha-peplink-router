# Web admin recording: sfc-tunnel-edit

| # | Page | Call | HTTP |
|---|---|---|---|
| 1 | mode=config&option=sfcloud_location | `GET config.lan.profile → ok` | 200 |
| 2 | mode=config&option=sfcloud_location | `GET config.wan.connection → ok` | 200 |
| 3 | mode=config&option=sfcloud_location | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 4 | mode=config&option=sfcloud_location | `GET info.noop → ok` | 200 |
| 5 | mode=config&option=sfcloud_location | `POST config.speedfusionConnectProtect.profile replace → ok` | 200 |

Recorded 2026-12-17. Opened the Atlanta exit node (call 3: the same read with
`id=60000`, returning that node's tunnels: tunnel 1 and tunnel 2 "tester"),
then on tunnel 2 set VLAN WAN 1 to OFF and Starlink and Google Fi back to 1,
Save (call 5). The save is `action: replace` with every tunnel of the node
(`masterId` = tunnel 1's ID); OFF is sent as priority `"0"` and read back as
`null`. Apply Changes was not clicked in this recording.
