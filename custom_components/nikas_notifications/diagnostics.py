"""Shareable aggregate diagnostics with no tokens, receiver IDs or messages."""
from collections import Counter

from .const import DOMAIN, INTEGRATION_VERSION, UI_VERSION


async def async_get_config_entry_diagnostics(hass, entry):
    manager = hass.data.get(DOMAIN, {}).get("coordinator")
    result = {"integration_version": INTEGRATION_VERSION, "ui_version": UI_VERSION,
              "ready": bool(manager and manager.ready)}
    if manager is None:
        return {**result, "error": "not_loaded", "open_problem_count": None}
    data = manager.data
    open_problems = [p for p in data["problems"].values() if p["status"] == "open"]
    return {
        **result, "error": manager.error,
        "open_problem_count": len(open_problems) if manager.ready else None,
        "source_count": len(data["sources"]), "history_count": len(data["history"]),
        "problem_severity": dict(Counter(p["severity"] for p in open_problems)),
        "problem_quality": dict(Counter(p["quality"] for p in open_problems)),
        "delivery_status": dict(Counter(d["status"] for d in data["deliveries"])),
        "delivery_enabled": data["settings"]["delivery_enabled"],
        "ha_notifications_enabled": data["settings"]["ha_notifications_enabled"],
        "badge_owner_confirmed": data["settings"]["badge_owner_confirmed"],
    }
