"""SIM priority read from config.wan.connection (BR1 Mini 5G, fw 8.5.2)."""

from __future__ import annotations

import test_api  # noqa: F401  (puts the integration folder on sys.path)
from test_api import BR1_MINI, load
from sims import label, parse


def br1_cellular() -> dict:
    return load(BR1_MINI, "config.wan.connection")["response"]["2"]


def test_br1_groups() -> None:
    result = parse(br1_cellular())
    assert result["scheme"] == "custom"
    assert result["groups"] == [
        {"priority": 1, "sims": ["SpeedFusion Connect 5G"]},
        {"priority": 2, "sims": ["SIM 1", "SIM 2"]},
        {"priority": 3, "sims": ["eSIM 1", "eSIM 2"]},
    ]
    assert result["disabled"] == ["RemoteSIM", "FusionSIM"]
    assert result["summary"] == "SpeedFusion Connect 5G → SIM 1 + SIM 2 → eSIM 1 + eSIM 2"


def test_only_cellular_wans_have_one() -> None:
    config = load(BR1_MINI, "config.wan.connection")["response"]
    found = {str(w) for w in config["order"] if parse(config[str(w)]) is not None}
    assert found == {"2"}


def test_everything_disabled() -> None:
    wan = {"cellular": {"scheme": {"type": "custom", "detail": {
        "order": ["1", "2"], "1": {"enable": False}, "2": {"enable": False, "priority": 1}}}}}
    result = parse(wan)
    assert result["groups"] == [] and result["summary"] is None
    assert result["disabled"] == ["SIM 1", "SIM 2"]


def test_malformed() -> None:
    assert parse(None) is None
    assert parse({"cellular": {}}) is None
    assert parse({"cellular": {"scheme": {"type": "auto"}}})["groups"] == []


def test_labels() -> None:
    assert label("1") == "SIM 1"
    assert label("speedfusionConnect5gLte") == "SpeedFusion Connect 5G"
    assert label("newThing") == "newThing"
