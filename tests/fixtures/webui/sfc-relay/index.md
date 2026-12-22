# Web admin recording: sfc-relay

| # | Page | Call | HTTP |
|---|---|---|---|
| 1 | mode=config&option=sfcloud_home_server | `GET info.noop → ok` | 200 |
| 2 | mode=config&option=sfcloud_home_server | `GET info.menu → ok` | 200 |
| 3 | mode=config&option=sfcloud_home_server | `GET status.system.info → ok` | 200 |
| 4 | mode=config&option=sfcloud_home_server | `GET config.speedfusionConnectRelay.accessControl → ok` | 200 |
| 5 | mode=config&option=sfcloud_home_server | `GET config.speedfusionConnectRelay → ok` | 200 |
| 6 | mode=config&option=sfcloud_home_server | `GET status.speedfusionConnectRelay.incomingDevice → ok` | 200 |
| 7 | mode=config&option=sfcloud_home_server | `POST config.speedfusionConnectRelay.accessControl replace → ok` | 200 |
| 8 | mode=config&option=sfcloud_home_server | `GET status.speedfusionConnectRelay.incomingDevice → ok` | 200 |
| 9 | mode=config&option=sfcloud_home_server | `POST cmd.config.apply → ok` | 200 |
| 10 | mode=config&option=sfcloud_home_server | `GET info.noop → ok` | 200 |
| 11 | mode=config&option=sfcloud_home_server | `GET info.noop → ok` | 200 |
| 12 | mode=config&option=sfcloud_home_server | `GET config.lan.profile → ok` | 200 |
| 13 | mode=config&option=sfcloud_home_server | `GET config.wan.connection → ok` | 200 |
| 14 | mode=config&option=sfcloud_home_server | `GET config.speedfusionConnectRelay → ok` | 200 |
| 15 | mode=config&option=sfcloud_home_server | `POST config.speedfusionConnectRelay add → ok` | 200 |
| 16 | mode=config&option=sfcloud_home_server | `POST cmd.config.apply → ok` | 200 |
| 17 | mode=config&option=sfcloud_home_server | `GET info.noop → ok` | 200 |
| 18 | mode=config&option=sfcloud_home_server | `POST config.speedfusionConnectRelay remove → ok` | 200 |
| 19 | mode=config&option=sfcloud_home_server | `GET config.speedfusionConnectRelay → notmodified` | 200 |
| 20 | mode=config&option=sfcloud_home_server | `POST cmd.config.apply → ok` | 200 |
| 21 | mode=config&option=sfcloud_home_server | `GET info.noop → ok` | 200 |
