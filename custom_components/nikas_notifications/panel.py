"""Integration-owned notifications panel lifecycle."""
from pathlib import Path
from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from .const import DOMAIN, UI_VERSION, UI_STANDARD_VERSION

PANEL_URL_PATH = "dashboard-nikas-notifications"
PANEL_STATIC_URL = "/nikas_notifications_panel"
PANEL_STATIC_REGISTERED = "panel_static_registered"
PANEL_OWNED = "panel_owned"
PANEL_METADATA = {
    "id": "nikas-notifications", "title": "Уведомления",
    "path": "/dashboard-nikas-notifications", "entry_route": "/dashboard-nikas-notifications",
    "parent_route": "/home/overview", "safe_return_route": "/home/overview",
    "icon": "mdi:bell-outline", "owner": DOMAIN, "preferred_view": "attention",
    "ui_version": UI_VERSION, "template_version": UI_STANDARD_VERSION,
    "frontend_bundle": "notifications-panel.js", "read_only": False,
    "tabs": [["attention", "mdi:bell-alert-outline", "Внимание"],
             ["history", "mdi:history", "История"],
             ["delivery", "mdi:send-outline", "Доставка"],
             ["settings", "mdi:cog-outline", "Настройки"]],
}

async def async_register_panel(hass: HomeAssistant) -> None:
    """Expose static files before registering the panel, independently of storage."""
    data = hass.data.setdefault(DOMAIN, {})
    if not data.get(PANEL_STATIC_REGISTERED):
        await hass.http.async_register_static_paths([StaticPathConfig(
            PANEL_STATIC_URL, str(Path(__file__).parent / "frontend"), cache_headers=False)])
        data[PANEL_STATIC_REGISTERED] = True
    if frontend.async_panel_exists(hass, PANEL_URL_PATH):
        data.setdefault(PANEL_OWNED, False)
        return
    await panel_custom.async_register_panel(
        hass=hass, frontend_url_path=PANEL_URL_PATH,
        webcomponent_name="nikas-notifications-panel", sidebar_title="Уведомления",
        sidebar_icon="mdi:bell-outline", module_url=f"{PANEL_STATIC_URL}/notifications-panel.js?v={UI_VERSION}",
        embed_iframe=False, require_admin=False, handle_safe_area=True, config=PANEL_METADATA)
    data[PANEL_OWNED] = True

def async_unregister_panel(hass: HomeAssistant) -> None:
    """Remove only a panel registered by this integration."""
    data = hass.data.get(DOMAIN, {})
    if data.get(PANEL_OWNED):
        frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)
        data[PANEL_OWNED] = False
