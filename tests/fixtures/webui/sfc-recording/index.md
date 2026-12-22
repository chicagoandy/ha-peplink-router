# Web admin recording: sfc-recording

| # | Page | Call | HTTP |
|---|---|---|---|
| 1 | mode=config&option=sfcloud | `GET info.noop → ok` | 200 |
| 2 | mode=config&option=sfcloud | `GET info.menu → ok` | 200 |
| 3 | mode=config&option=sfcloud | `GET status.system.info → ok` | 200 |
| 4 | mode=config&option=sfcloud | `GET status.system.info → ok` | 200 |
| 5 | mode=config&option=sfcloud | `GET config.speedfusionConnectProtect.trafficPriority → ok` | 200 |
| 6 | mode=config&option=sfcloud_location | `GET info.noop → ok` | 200 |
| 7 | mode=config&option=sfcloud_location | `GET info.menu → ok` | 200 |
| 8 | mode=config&option=sfcloud_location | `GET status.system.info → ok` | 200 |
| 9 | mode=config&option=sfcloud_location | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 10 | mode=config&option=sfcloud_location | `GET config.lan.profile → ok` | 200 |
| 11 | mode=config&option=sfcloud_location | `GET config.wan.connection → ok` | 200 |
| 12 | mode=config&option=sfcloud_location | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 13 | mode=config&option=sfcloud_location | `POST config.speedfusionConnectProtect.profile add → ok` | 200 |
| 14 | mode=config&option=sfcloud_location | `POST cmd.config.apply → ok` | 200 |
| 15 | mode=config&option=sfcloud_location | `GET info.noop → ok` | 200 |
| 16 | mode=config&option=sfcloud_location | `POST config.speedfusionConnectProtect.profile remove → ok` | 200 |
| 17 | mode=config&option=sfcloud_location | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 18 | mode=config&option=sfcloud_location | `POST cmd.config.apply → ok` | 200 |
| 19 | mode=config&option=sfcloud_location | `GET info.noop → ok` | 200 |
| 20 | mode=config&option=sfcloud | `GET info.noop → ok` | 200 |
| 21 | mode=config&option=sfcloud | `GET info.menu → ok` | 200 |
| 22 | mode=config&option=sfcloud | `GET status.system.info → ok` | 200 |
| 23 | mode=config&option=sfcloud | `GET status.system.info → ok` | 200 |
| 24 | mode=config&option=sfcloud | `GET config.speedfusionConnectProtect.trafficPriority → ok` | 200 |
| 25 | mode=config&option=sfcloud_saas | `GET info.noop → ok` | 200 |
| 26 | mode=config&option=sfcloud_saas | `GET info.menu → ok` | 200 |
| 27 | mode=config&option=sfcloud_saas | `GET status.system.info → ok` | 200 |
| 28 | mode=config&option=sfcloud_saas | `GET config.speedfusionConnectProtect → ok` | 200 |
| 29 | mode=config&option=sfcloud_saas | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 30 | mode=config&option=sfcloud_saas | `POST config.speedfusionConnectProtect replace → ok` | 200 |
| 31 | mode=config&option=sfcloud_saas | `GET config.speedfusionConnectProtect → ok` | 200 |
| 32 | mode=config&option=sfcloud_saas | `GET config.speedfusionConnectProtect.profile → notmodified` | 200 |
| 33 | mode=config&option=sfcloud_saas | `POST cmd.config.apply → ok` | 200 |
| 34 | mode=config&option=sfcloud_saas | `GET info.noop → ok` | 200 |
| 35 | mode=config&option=sfcloud_saas | `POST config.speedfusionConnectProtect replace → ok` | 200 |
| 36 | mode=config&option=sfcloud_saas | `GET config.speedfusionConnectProtect → ok` | 200 |
| 37 | mode=config&option=sfcloud_saas | `GET config.speedfusionConnectProtect.profile → notmodified` | 200 |
| 38 | mode=config&option=sfcloud_saas | `POST cmd.config.apply → ok` | 200 |
| 39 | mode=config&option=sfcloud_saas | `GET info.noop → ok` | 200 |
| 40 | mode=config&option=sfcloud | `GET info.noop → ok` | 200 |
| 41 | mode=config&option=sfcloud | `GET info.menu → ok` | 200 |
| 42 | mode=config&option=sfcloud | `GET status.system.info → ok` | 200 |
| 43 | mode=config&option=sfcloud | `GET status.system.info → ok` | 200 |
| 44 | mode=config&option=sfcloud | `GET config.speedfusionConnectProtect.trafficPriority → ok` | 200 |
| 45 | mode=config&option=sfcloud_ssid | `GET info.noop → ok` | 200 |
| 46 | mode=config&option=sfcloud_ssid | `GET info.menu → ok` | 200 |
| 47 | mode=config&option=sfcloud_ssid | `GET status.system.info → ok` | 200 |
| 48 | mode=config&option=sfcloud_ssid | `GET config.speedfusionConnectProtect → ok` | 200 |
| 49 | mode=config&option=sfcloud_ssid | `GET config.ap.profile → ok` | 200 |
| 50 | mode=config&option=sfcloud_ssid | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 51 | mode=config&option=sfcloud_ssid | `POST config.speedfusionConnectProtect replace → ok` | 200 |
| 52 | mode=config&option=sfcloud_ssid | `GET config.speedfusionConnectProtect → ok` | 200 |
| 53 | mode=config&option=sfcloud_ssid | `GET config.ap.profile → ok` | 200 |
| 54 | mode=config&option=sfcloud_ssid | `GET config.speedfusionConnectProtect.profile → notmodified` | 200 |
| 55 | mode=config&option=sfcloud_ssid | `POST cmd.config.apply → ok` | 200 |
| 56 | mode=config&option=sfcloud | `GET info.noop → ok` | 200 |
| 57 | mode=config&option=sfcloud | `GET info.menu → ok` | 200 |
| 58 | mode=config&option=sfcloud | `GET status.system.info → ok` | 200 |
| 59 | mode=config&option=sfcloud | `GET status.system.info → ok` | 200 |
| 60 | mode=config&option=sfcloud | `GET config.speedfusionConnectProtect.trafficPriority → ok` | 200 |
| 61 | mode=config&option=sfcloud_client | `GET info.noop → ok` | 200 |
| 62 | mode=config&option=sfcloud_client | `GET info.menu → ok` | 200 |
| 63 | mode=config&option=sfcloud_client | `GET status.system.info → ok` | 200 |
| 64 | mode=config&option=sfcloud_client | `GET config.speedfusionConnectProtect → ok` | 200 |
| 65 | mode=config&option=sfcloud_client | `GET config.speedfusionConnectProtect.profile → ok` | 200 |
| 66 | mode=config&option=sfcloud_client | `POST config.speedfusionConnectProtect replace → ok` | 200 |
| 67 | mode=config&option=sfcloud_client | `GET config.speedfusionConnectProtect → ok` | 200 |
| 68 | mode=config&option=sfcloud_client | `GET config.speedfusionConnectProtect.profile → notmodified` | 200 |
| 69 | mode=config&option=sfcloud_client | `POST cmd.config.apply → ok` | 200 |
| 70 | mode=config&option=sfcloud_client | `GET info.noop → ok` | 200 |
| 71 | mode=config&option=sfcloud_client | `GET info.noop → ok` | 200 |
| 72 | mode=config&option=sfcloud_client | `GET info.noop → ok` | 200 |
| 73 | mode=config&option=sfcloud_client | `POST config.speedfusionConnectProtect replace → ok` | 200 |
| 74 | mode=config&option=sfcloud_client | `GET config.speedfusionConnectProtect → ok` | 200 |
| 75 | mode=config&option=sfcloud_client | `GET config.speedfusionConnectProtect.profile → notmodified` | 200 |
| 76 | mode=config&option=sfcloud_client | `POST config.speedfusionConnectProtect replace → ok` | 200 |
| 77 | mode=config&option=sfcloud_client | `GET config.speedfusionConnectProtect → ok` | 200 |
| 78 | mode=config&option=sfcloud_client | `GET config.speedfusionConnectProtect.profile → notmodified` | 200 |
| 79 | mode=config&option=sfcloud_client | `GET info.noop → ok` | 200 |
| 80 | mode=config&option=sfcloud_client | `POST cmd.config.apply → ok` | 200 |
