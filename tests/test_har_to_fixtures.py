"""har_to_fixtures: web-admin recordings become anonymised fixtures."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from har_to_fixtures import anonymise, calls_from_har  # noqa: E402

COOKIE = "bauth=FAKECOOKIEVALUE123"
REFERER = "https://192.168.50.1/cgi-bin/MANGA/index.cgi?mode=config&option=sfcloud_location"


def entry(method: str, url: str, body: dict | None, response: dict, referer: str = REFERER) -> dict:
    request = {"method": method, "url": url,
               "headers": [{"name": "Cookie", "value": COOKIE}, {"name": "Referer", "value": referer}]}
    if body is not None:
        request["postData"] = {"mimeType": "application/json", "text": json.dumps(body)}
    return {"request": request,
            "response": {"status": 200, "content": {"mimeType": "application/json",
                                                    "text": json.dumps(response)}}}


HAR = {"log": {"entries": [
    entry("GET", "https://192.168.50.1/cgi-bin/MANGA/index.cgi?mode=config", None, {}),
    entry("GET", "https://192.168.50.1/cgi-bin/MANGA/api.cgi?reference=yes&webui=yes"
          "&func=config.speedfusionConnectProtect.profile&hash=true&_=1797447741911", None,
          {"stat": "ok", "response": {"hash": "be238e27c0a0", "client": [
              {"mac": "AC:F2:3C:74:C1:F3", "label": "AndyDell (AC:F2:3C:74:C1:F3)"}]}}),
    entry("POST", "https://192.168.50.1/cgi-bin/MANGA/api.cgi",
          {"reference": "yes", "webui": "yes", "action": "add", "func":
           "config.speedfusionConnectProtect.profile", "hash": "be238e27c0a0",
           "list": [{"id": 0, "cityCode": "MIA", "enable": True, "encryption": "aes256"}]},
          {"stat": "ok"}),
    entry("GET", "https://192.168.50.1/api/status.client?accessToken=secrettoken", None,
          {"stat": "ok", "response": {"list": [{"name": "AndyDell", "mac": "AC:F2:3C:74:C1:F3"}]}}),
]}}


def test_only_api_calls_in_order() -> None:
    calls = calls_from_har(HAR)
    assert [c["func"] for c in calls] == [
        "config.speedfusionConnectProtect.profile",
        "config.speedfusionConnectProtect.profile",
        "status.client",
    ]
    assert calls[1]["method"] == "POST" and calls[1]["body"]["list"][0]["cityCode"] == "MIA"
    assert calls[0]["page"] == "mode=config&option=sfcloud_location"
    assert "_" not in calls[0]["query"] and "accessToken" not in calls[2]["query"]


def test_nothing_secret_or_identifying_left() -> None:
    calls, _ = anonymise(calls_from_har(HAR))
    text = json.dumps(calls)
    for secret in ("FAKECOOKIEVALUE123", "bauth", "secrettoken", "be238e27c0a0",
                   "AC:F2:3C:74:C1:F3", "AndyDell"):
        assert secret not in text
    # What matters for learning the protocol survives.
    assert '"MIA"' in text and '"add"' in text and "aes256" in text
    # The MAC inside the label maps to the same placeholder as the mac field.
    label = calls[0]["response"]["response"]["client"][0]
    assert label["mac"] in label["label"]


def test_command_line(tmp_path: Path) -> None:
    har = tmp_path / "rec.har"
    har.write_text(json.dumps(HAR))
    script = Path(__file__).parent / "har_to_fixtures.py"
    out = tmp_path / "out"
    result = subprocess.run([sys.executable, str(script), str(har), "--name", "sfc add/MIA",
                             "--out", str(out)], capture_output=True, text=True, check=True)
    folder = out / "sfc-add-MIA"
    files = sorted(p.name for p in folder.iterdir())
    assert files == ["01_get_config.speedfusionConnectProtect.profile.json",
                     "02_post_config.speedfusionConnectProtect.profile.json",
                     "03_get_status.client.json", "index.md"]
    index = (folder / "index.md").read_text()
    assert "POST config.speedfusionConnectProtect.profile add → ok" in index
    assert "Wrote 3 calls" in result.stdout


def test_reference_ssid_and_dhcp_reservation_names_are_scrubbed() -> None:
    """Both leaked in the first real recording (SFC Link Wi-Fi page, config.lan.profile)."""
    har = {"log": {"entries": [
        entry("POST", "https://192.168.50.1/cgi-bin/MANGA/api.cgi",
              {"func": "config.speedfusionConnectProtect", "action": "replace",
               "accessPoint": [{"cityCode": "ATL", "referenceSsid": "MyHomeNet", "ssid": "MyHomeNet-ATL"}]},
              {"stat": "ok"}),
        entry("GET", "https://192.168.50.1/cgi-bin/MANGA/api.cgi?func=config.lan.profile", None,
              {"stat": "ok", "response": [{"dhcp": {"server": {"reservation": [
                  {"name": "proxmox", "mac": "A8:B8:E0:0A:0B:F6", "ip": "192.168.50.5"}]}}}]}),
    ]}}
    calls, _ = anonymise(calls_from_har(har))
    text = json.dumps(calls)
    for value in ("MyHomeNet", "proxmox", "A8:B8:E0:0A:0B:F6"):
        assert value not in text


def test_relay_share_code_is_scrubbed() -> None:
    """Leaked in the first relay recording (config.speedfusionConnectRelay)."""
    har = {"log": {"entries": [entry(
        "POST", "https://192.168.50.1/cgi-bin/MANGA/api.cgi",
        {"func": "config.speedfusionConnectRelay", "action": "add",
         "list": [{"cityCode": "DFW", "speedfusionConnectRelay": {"shareCode": ""}}]},
        {"stat": "ok", "response": {"60000": {"name": "SFC-RELAY-SERVER-DFW",
         "speedfusionConnectRelay": {"shareCode": "1111-2222-3333-4444"}}}})]}}
    calls, _ = anonymise(calls_from_har(har))
    assert "1111-2222-3333-4444" not in json.dumps(calls)
