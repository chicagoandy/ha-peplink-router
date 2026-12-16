# Web admin recording: sfc-relay-access

| # | Page | Call | HTTP |
|---|---|---|---|
| 1 | mode=config&option=sfcloud_home_server | `GET info.noop → ok` | 200 |
| 2 | mode=config&option=sfcloud_home_server | `GET info.noop → ok` | 200 |
| 3 | mode=config&option=sfcloud_home_server | `POST config.speedfusionConnectRelay.accessControl replace → ok` | 200 |
| 4 | mode=config&option=sfcloud_home_server | `GET status.speedfusionConnectRelay.incomingDevice → ok` | 200 |
| 5 | mode=config&option=sfcloud_home_server | `POST cmd.config.apply → ok` | 200 |
| 6 | mode=config&option=sfcloud_home_server | `GET info.noop → ok` | 200 |
| 7 | mode=config&option=sfcloud_home_server | `POST config.speedfusionConnectRelay.accessControl replace → ok` | 200 |
| 8 | mode=config&option=sfcloud_home_server | `GET status.speedfusionConnectRelay.incomingDevice → ok` | 200 |
| 9 | mode=config&option=sfcloud_home_server | `POST cmd.config.apply → ok` | 200 |
| 10 | mode=config&option=sfcloud_home_server | `GET info.noop → ok` | 200 |
| 11 | mode=config&option=sfcloud_home_server | `GET info.noop → ok` | 200 |
