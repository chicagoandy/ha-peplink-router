"""SIM priority of a cellular WAN, read from config.wan.connection (no Home Assistant imports).

cellular.scheme in the WAN config (BR1 Mini 5G, fw 8.5.2):
  {"type": "custom",
   "detail": {"order": ["1", "2", "remoteSim", ...],
              "1": {"enable": true, "priority": 2}, "fusionSim": {"enable": false}, ...}}
SIM sources with the same priority form a group used together; a lower
number is used first.

The web admin shows the sources in cellular.sim.order (SIM A, SIM B,
RemoteSIM, FusionSIM, Peplink eSIM on a BR1 Mini 5G); the scheme can also hold
eSim1/eSim2 (slots for your own eSIM profiles) that it does not show. Only
the shown sources are reported and set. A change is a documented
config.wan.connection update of cellular.scheme, as the web admin sends it
(tests/fixtures/webui/sim-priority): the router merges it, so the hidden
entries are kept. Not cmd.wan.cellular: it takes a strict order and turns off
every SIM it is not given, which would flatten groups.
"""
from __future__ import annotations

from typing import Any

# The web admin's names.
LABELS = {
    "1": "SIM A",
    "2": "SIM B",
    "remoteSim": "RemoteSIM",
    "fusionSim": "FusionSIM",
    "speedfusionConnect5gLte": "Peplink eSIM",
    "eSim1": "eSIM 1",
    "eSim2": "eSIM 2",
}


def label(source: str) -> str:
    return LABELS.get(source, source)


OFF = "Off"
PRIORITIES = ("1", "2", "3")


def _detail(wan_config: Any) -> dict[str, Any] | None:
    if not isinstance(wan_config, dict):
        return None
    scheme = (wan_config.get("cellular") or {}).get("scheme")
    if not isinstance(scheme, dict):
        return None
    detail = scheme.get("detail")
    return detail if isinstance(detail, dict) else {}


def sources(wan_config: Any) -> list[str]:
    """The SIM sources the web admin shows: cellular.sim.order, else the scheme's order."""
    detail = _detail(wan_config)
    if detail is None:
        return []
    order = ((wan_config.get("cellular") or {}).get("sim") or {}).get("order")
    if not isinstance(order, list):
        order = detail.get("order")
    if not isinstance(order, list):
        order = [k for k in detail if k != "order"]
    return [str(s) for s in order]


def _valid(priority: Any) -> bool:
    return isinstance(priority, int) and not isinstance(priority, bool) and priority > 0


def priority_option(wan_config: Any, source: str) -> str | None:
    """'Off' or the priority ('1'...) of one source; None if the scheme has no entry."""
    entry = (_detail(wan_config) or {}).get(source)
    if not isinstance(entry, dict):
        return None
    if entry.get("enable") is False or not _valid(entry.get("priority")):
        return OFF
    return str(entry["priority"])


def options(current: str | None) -> list[str]:
    """Off, 1-3, and the current priority if the router has a higher one."""
    out = [OFF, *PRIORITIES]
    if current and current not in out:
        out.append(current)
    return out


def scheme_update(wan_config: Any, source: str, option: str) -> dict[str, Any]:
    """cellular.scheme with one source set to option ('Off' or a priority),
    built like the web admin's: every shown source, disabled ones keep a priority."""
    detail = _detail(wan_config)
    shown = sources(wan_config)
    if detail is None or source not in shown:
        raise ValueError(f"{label(source)} is not a SIM of this WAN")
    if option != OFF and not (option.isdigit() and int(option) > 0):
        raise ValueError(f"Priority must be Off or a number, not {option!r}")
    out: dict[str, Any] = {"order": shown}
    for src in shown:
        entry = detail.get(src) if isinstance(detail.get(src), dict) else {}
        enable = entry.get("enable") is not False and _valid(entry.get("priority"))
        priority = entry.get("priority") if _valid(entry.get("priority")) else 1
        if src == source:
            enable = option != OFF
            priority = int(option) if enable else priority
        out[src] = {"enable": enable, "priority": priority}
    if not any(out[src]["enable"] for src in shown):
        raise ValueError("At least one SIM must stay on")
    return {"type": "custom", "detail": out}


def parse(wan_config: Any) -> dict[str, Any] | None:
    """{"scheme", "groups": [{"priority", "sims"}], "disabled": [...], "summary"}.

    None when the WAN has no cellular SIM scheme.
    """
    detail = _detail(wan_config)
    if detail is None:
        return None
    scheme = wan_config["cellular"]["scheme"]
    sources_ = sources(wan_config)

    groups: dict[int, list[str]] = {}
    disabled: list[str] = []
    for source in sources_:
        entry = detail.get(source)
        if not isinstance(entry, dict):
            continue  # listed in order but not configured on this model
        priority = entry.get("priority")
        if entry.get("enable") is False or not isinstance(priority, int) or isinstance(priority, bool):
            disabled.append(label(source))
            continue
        groups.setdefault(priority, []).append(label(source))

    ordered = [{"priority": p, "sims": groups[p]} for p in sorted(groups)]
    summary = " → ".join(" + ".join(g["sims"]) for g in ordered) or None
    return {
        "scheme": scheme.get("type"),
        "groups": ordered,
        "disabled": disabled,
        "summary": summary,
    }
