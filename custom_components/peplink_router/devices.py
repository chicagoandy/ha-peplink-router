"""Device registry helpers shared by the entity platforms."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN
from .wan_data import type_label

# Home Assistant 2026.x replaced DeviceInfo["via_device"] (identifier tuple)
# with "via_device_id" (registry ID); via_device stops working in 2027.8.
# Older releases (this integration supports 2025.1+) only know via_device.
_HAS_VIA_DEVICE_ID = "via_device_id" in getattr(DeviceInfo, "__annotations__", {})


def wan_device_info(coordinator: Any, connection: dict[str, Any]) -> DeviceInfo:
    """One sub-device per WAN, e.g. 'MAX-BR1-3499 Starlink', under the router.

    Used by every platform so they all describe the WAN device identically
    (otherwise the last platform to register overwrites the name).
    """
    wan_id = str(connection.get("id"))
    entry_id = coordinator.config_entry.entry_id
    router_name = coordinator.device_name or f"Peplink {coordinator.host}"
    info = DeviceInfo(
        identifiers={(DOMAIN, f"{entry_id}_wan{wan_id}")},
        manufacturer="Peplink",
        model=f"WAN {wan_id} ({type_label(connection.get('type')) or 'WAN'})",
        name=f"{router_name} {connection.get('name') or f'WAN{wan_id}'}",
    )
    router_device_id = getattr(coordinator, "router_device_id", None)
    if _HAS_VIA_DEVICE_ID and router_device_id:
        info["via_device_id"] = router_device_id
    else:
        info["via_device"] = (DOMAIN, entry_id)
    return info





def _under_router(coordinator: Any, info: DeviceInfo) -> DeviceInfo:
    router_device_id = getattr(coordinator, "router_device_id", None)
    if _HAS_VIA_DEVICE_ID and router_device_id:
        info["via_device_id"] = router_device_id
    else:
        info["via_device"] = (DOMAIN, coordinator.config_entry.entry_id)
    return info


def sfc_exit_node_device_info(coordinator: Any, code: str) -> DeviceInfo:
    """A SpeedFusion Connect exit node, e.g. 'MAX-BR1-3499 Atlanta (ATL) exit node'."""
    router_name = coordinator.device_name or f"Peplink {coordinator.host}"
    configured = ((coordinator.sfc_exit_nodes or {}).get("configured") or {})
    label = (configured.get(code) or {}).get("label") or code
    return _under_router(coordinator, DeviceInfo(
        identifiers={(DOMAIN, f"{coordinator.config_entry.entry_id}_sfcnode_{code}")},
        manufacturer="Peplink",
        model="SpeedFusion Connect exit node",
        name=f"{router_name} {label} exit node",
    ))


def sfc_entry_node_device_info(coordinator: Any) -> DeviceInfo:
    """The SpeedFusion Connect entry node (relay mode)."""
    router_name = coordinator.device_name or f"Peplink {coordinator.host}"
    return _under_router(coordinator, DeviceInfo(
        identifiers={(DOMAIN, f"{coordinator.config_entry.entry_id}_sfcentry")},
        manufacturer="Peplink",
        model="SpeedFusion Connect entry node",
        name=f"{router_name} entry node",
    ))
