"""SIM priority of a cellular WAN, read from config.wan.connection (no Home Assistant imports).

cellular.scheme in the WAN config (BR1 Mini 5G, fw 8.5.2):
  {"type": "custom",
   "detail": {"order": ["1", "2", "remoteSim", ...],
              "1": {"enable": true, "priority": 2}, "fusionSim": {"enable": false}, ...}}
SIM sources with the same priority form a group used together; a lower
number is used first. Read only: cmd.wan.cellular can only set a strict order
and turns off every SIM it is not given, which would flatten these groups.
"""
from __future__ import annotations

from typing import Any

LABELS = {
    "1": "SIM 1",
    "2": "SIM 2",
    "remoteSim": "RemoteSIM",
    "fusionSim": "FusionSIM",
    "speedfusionConnect5gLte": "SpeedFusion Connect 5G",
    "eSim1": "eSIM 1",
    "eSim2": "eSIM 2",
}


def label(source: str) -> str:
    return LABELS.get(source, source)


def parse(wan_config: Any) -> dict[str, Any] | None:
    """{"scheme", "groups": [{"priority", "sims"}], "disabled": [...], "summary"}.

    None when the WAN has no cellular SIM scheme.
    """
    if not isinstance(wan_config, dict):
        return None
    scheme = (wan_config.get("cellular") or {}).get("scheme")
    if not isinstance(scheme, dict):
        return None
    detail = scheme.get("detail") if isinstance(scheme.get("detail"), dict) else {}
    order = detail.get("order")
    sources = [str(s) for s in order] if isinstance(order, list) else [
        k for k in detail if k != "order"
    ]

    groups: dict[int, list[str]] = {}
    disabled: list[str] = []
    for source in sources:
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
