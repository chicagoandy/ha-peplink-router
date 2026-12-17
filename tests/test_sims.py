"""SIM priority read from config.wan.connection (BR1 Mini 5G, fw 8.5.2)."""

from __future__ import annotations

import test_api  # noqa: F401  (puts the integration folder on sys.path)
from test_api import BR1_MINI, load
import json
from pathlib import Path

import pytest
from sims import OFF, label, options, parse, priority_option, scheme_update, sources

RECORDING = Path(__file__).parent / "fixtures" / "webui" / "sim-priority" / "post_config.wan.connection.json"


def br1_cellular() -> dict:
    return load(BR1_MINI, "config.wan.connection")["response"]["2"]


def test_br1_groups() -> None:
    result = parse(br1_cellular())
    assert result["scheme"] == "custom"
    assert result["groups"] == [
        {"priority": 1, "sims": ["Peplink eSIM"]},
        {"priority": 2, "sims": ["SIM A", "SIM B"]},
    ]
    assert result["disabled"] == ["RemoteSIM", "FusionSIM"]
    # eSim1/eSim2 are in the scheme but not shown by the web admin (cellular.sim.order).
    assert result["summary"] == "Peplink eSIM → SIM A + SIM B"


def test_only_cellular_wans_have_one() -> None:
    config = load(BR1_MINI, "config.wan.connection")["response"]
    found = {str(w) for w in config["order"] if parse(config[str(w)]) is not None}
    assert found == {"2"}


def test_everything_disabled() -> None:
    wan = {"cellular": {"scheme": {"type": "custom", "detail": {
        "order": ["1", "2"], "1": {"enable": False}, "2": {"enable": False, "priority": 1}}}}}
    result = parse(wan)
    assert result["groups"] == [] and result["summary"] is None
    assert result["disabled"] == ["SIM A", "SIM B"]


def test_malformed() -> None:
    assert parse(None) is None
    assert parse({"cellular": {}}) is None
    assert parse({"cellular": {"scheme": {"type": "auto"}}})["groups"] == []


def test_labels() -> None:
    assert label("1") == "SIM A"
    assert label("speedfusionConnect5gLte") == "Peplink eSIM"
    assert label("newThing") == "newThing"


def test_sources_and_current() -> None:
    wan = br1_cellular()
    assert sources(wan) == ["1", "2", "remoteSim", "fusionSim", "speedfusionConnect5gLte"]
    assert [priority_option(wan, s) for s in sources(wan)] == ["2", "2", OFF, OFF, "1"]
    assert priority_option(wan, "nothing") is None
    assert options("2") == ["Off", "1", "2", "3"]
    assert options("5") == ["Off", "1", "2", "3", "5"]


def test_scheme_update_matches_the_web_admin() -> None:
    recorded = json.loads(RECORDING.read_text(encoding="utf-8"))
    sent = recorded["request_body_excerpt"]["list"][0]["cellular"]["scheme"]
    assert scheme_update(br1_cellular(), "2", "3") == sent
    # the router kept the eSIM profile slots it was not sent
    assert recorded["saved_scheme"]["detail"]["eSim1"] == {"enable": True, "priority": 3}


def test_scheme_update_off_and_errors() -> None:
    wan = br1_cellular()
    detail = scheme_update(wan, "speedfusionConnect5gLte", OFF)["detail"]
    assert detail["speedfusionConnect5gLte"] == {"enable": False, "priority": 1}
    assert detail["remoteSim"] == {"enable": False, "priority": 1}
    detail = scheme_update(wan, "remoteSim", "1")["detail"]
    assert detail["remoteSim"] == {"enable": True, "priority": 1}
    with pytest.raises(ValueError):
        scheme_update(wan, "eSim1", "1")  # not shown by the web admin
    with pytest.raises(ValueError):
        scheme_update(wan, "1", "first")
    lone = {"cellular": {"scheme": {"type": "custom", "detail": {
        "order": ["1", "2"], "1": {"enable": True, "priority": 1}, "2": {"enable": False}}}}}
    with pytest.raises(ValueError):
        scheme_update(lone, "1", OFF)  # no SIM left on
