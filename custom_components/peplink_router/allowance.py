"""Bandwidth Allowance Monitor: parsing and date maths (no Home Assistant imports).

The documented `status.wan.connection.allowance` answers per WAN ID. Most
WANs carry one monitor; cellular WANs carry one per SIM, keyed by SIM ID:

    {"1": {"enable": true, "start": 25, "limit": 51200, "unit": "MB",
           "percent": 0, "usage": 3},
     "3": {"1": {"enable": true, ...}, "2": {...}},
     "order": [1, 2, 3]}
"""

from __future__ import annotations

import calendar
import datetime
from typing import Any

# Router unit -> Home Assistant data-size unit (UnitOfInformation values).
# Peplink counts in powers of 1024: a 200 GB limit is stored as 204800 MB.
UNITS = {"KB": "KiB", "MB": "MiB", "GB": "GiB", "TB": "TiB"}


def parse(response: Any) -> dict[str, dict[str, dict[str, Any]]]:
    """Monitors by WAN ID, then by SIM ID ("" for a WAN without SIMs).

    Each monitor is the router's dict as is (enable, start, limit, unit,
    usage, percent). Anything that isn't a dict is skipped.
    """
    if not isinstance(response, dict):
        return {}
    result: dict[str, dict[str, dict[str, Any]]] = {}
    for wan_id, value in response.items():
        if wan_id == "order" or not isinstance(value, dict):
            continue
        if "enable" in value:
            result[str(wan_id)] = {"": value}
        else:
            result[str(wan_id)] = {
                str(sim_id): sim for sim_id, sim in value.items()
                if sim_id != "order" and isinstance(sim, dict)
            }
    return result


def sim_label(sim_id: str) -> str | None:
    """Name prefix for a cellular SIM's monitor ("SIM 1"), None for a plain WAN."""
    if not sim_id:
        return None
    return f"SIM {sim_id}" if sim_id.isdigit() else sim_id


def unit(monitor: dict[str, Any]) -> str | None:
    """The monitor's unit as a Home Assistant data-size unit, None if unknown."""
    return UNITS.get(str(monitor.get("unit") or "").upper())


def percent_used(monitor: dict[str, Any]) -> float | None:
    """Usage as a percentage of the limit, to one decimal.

    Worked out here because the router's own `percent` is a whole number
    (0 at 3 of 51200 MB).
    """
    usage, limit = monitor.get("usage"), monitor.get("limit")
    if not isinstance(usage, (int, float)) or not isinstance(limit, (int, float)) or limit <= 0:
        return None
    return round(usage / limit * 100, 1)


def _cycle_day(year: int, month: int, start: int) -> datetime.date:
    """The start day in this month; the last day when the month is shorter."""
    return datetime.date(year, month, min(start, calendar.monthrange(year, month)[1]))


def next_reset(start: Any, today: datetime.date) -> datetime.date | None:
    """The next day the monthly cycle restarts, from the start day (1-31).

    A start day past the end of a month (31 in April) is taken as that
    month's last day. On the start day itself the cycle has just restarted,
    so the next reset is a month later. None for a missing or bad start day.
    """
    if isinstance(start, bool) or not isinstance(start, int) or not 1 <= start <= 31:
        return None
    this_month = _cycle_day(today.year, today.month, start)
    if today < this_month:
        return this_month
    year, month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return _cycle_day(year, month, start)
