"""Bandwidth Allowance Monitor parsing and dates (issue #2)."""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components" / "peplink_router"))

import allowance  # noqa: E402

# A B One 5G, fw 8.6.1, from issue #2: Starlink on WAN 1, cellular SIMs on WAN 3.
B_ONE_5G = {
    "1": {"enable": True, "start": 25, "limit": 51200, "unit": "MB", "percent": 0, "usage": 3},
    "2": {"enable": False},
    "3": {
        "1": {"enable": True, "start": 1, "limit": 35840, "unit": "MB", "percent": 0, "usage": 1},
        "2": {"enable": True, "start": 1, "limit": 30720, "unit": "MB", "percent": 0, "usage": 0},
    },
    "4": {"enable": False},
    "order": [1, 2, 3, 4],
}

BR1_MINI = ROOT / "tests" / "fixtures" / "MAX-BR1-MINI-5GN-T-PRM_8.5.2s150-build-5332"


def test_parse_plain_wans_and_sims() -> None:
    parsed = allowance.parse(B_ONE_5G)
    assert set(parsed) == {"1", "2", "3", "4"}
    assert parsed["1"] == {"": B_ONE_5G["1"]}
    assert set(parsed["3"]) == {"1", "2"}
    assert parsed["3"]["2"]["limit"] == 30720


def test_parse_br1_mini_fixture_all_off() -> None:
    response = json.loads((BR1_MINI / "status.wan.connection.allowance.json").read_text())["response"]
    parsed = allowance.parse(response)
    assert set(parsed["2"]) == {"1", "2"}  # cellular, per SIM
    assert not any(m.get("enable") for sims in parsed.values() for m in sims.values())


@pytest.mark.parametrize("response", [None, [], "x", {"order": [1]}])
def test_parse_junk(response) -> None:
    assert allowance.parse(response) == {}


def test_sim_label() -> None:
    assert allowance.sim_label("") is None
    assert allowance.sim_label("1") == "SIM 1"
    assert allowance.sim_label("fusionSim") == "fusionSim"


@pytest.mark.parametrize(("raw", "unit"), [("MB", "MiB"), ("gb", "GiB"), ("KB", "KiB"), ("TB", "TiB"),
                                           ("PB", None), (None, None)])
def test_unit(raw, unit) -> None:
    assert allowance.unit({"unit": raw}) == unit


@pytest.mark.parametrize(("usage", "limit", "expected"), [
    (3, 51200, 0.0),
    (40960, 51200, 80.0),
    (52000, 51200, 101.6),  # over the limit
    (1, 0, None),
    (None, 51200, None),
])
def test_percent_used(usage, limit, expected) -> None:
    assert allowance.percent_used({"usage": usage, "limit": limit}) == expected


@pytest.mark.parametrize(("start", "today", "expected"), [
    (25, "2026-12-02", "2026-12-25"),  # later this month
    (25, "2026-12-25", "2027-01-25"),  # reset day itself: next month
    (25, "2026-12-30", "2027-01-25"),  # across the year end
    (1, "2026-12-02", "2027-01-01"),
    (31, "2026-04-10", "2026-04-30"),  # short month: its last day
    (31, "2026-04-30", "2026-05-31"),
    (30, "2026-01-31", "2026-02-28"),
    (29, "2028-02-01", "2028-02-29"),  # leap year
])
def test_next_reset(start, today, expected) -> None:
    got = allowance.next_reset(start, datetime.date.fromisoformat(today))
    assert got == datetime.date.fromisoformat(expected)


@pytest.mark.parametrize("start", [None, 0, 32, "25", True])
def test_next_reset_bad_start(start) -> None:
    assert allowance.next_reset(start, datetime.date(2026, 12, 2)) is None
