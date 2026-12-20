"""NikaS shared notification centre for evidence-backed unresolved problems."""
from __future__ import annotations

import probatio as vol

from homeassistant.components import websocket_api
from homeassistant.core import SupportsResponse, callback
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError, ServiceValidationError

from .const import DOMAIN, INTEGRATION_VERSION, UI_VERSION
from .coordinator import NotificationCoordinator
from .panel import async_register_panel, async_unregister_panel


def _coordinator(hass):
    manager = hass.data.get(DOMAIN, {}).get("coordinator")
    if manager is None:
        raise ServiceValidationError("Центр уведомлений не загружен")
    return manager


async def _require_service_admin(hass, call):
    if call.context.user_id is not None:
        user = await hass.auth.async_get_user(call.context.user_id)
        if user is None or not user.is_admin:
            raise ServiceValidationError("Изменять центр уведомлений может администратор HA")


async def _dispatch(manager, action, data):
    if action == "register_source":
        return await manager.async_register_source(data)
    if action == "sync_source":
        return await manager.async_sync_source(data)
    if action == "report":
        return await manager.async_report(data)
    if action == "acknowledge":
        return await manager.async_acknowledge(data.get("episode_id"), data.get("condition_revision"),
                                               data.get("profile_id", "owner"))
    if action == "snooze":
        return await manager.async_snooze(data.get("episode_id"), data.get("condition_revision"),
                                          data.get("minutes"), data.get("profile_id", "owner"))
    if action == "power_shadow_get":
        return manager.power_shadow.snapshot()
    if action == "power_shadow_configure":
        return await manager.power_shadow.async_configure(
            revision=data.get("revision"), enabled=data.get("enabled"), mapping=data.get("mapping"),
            duration_minutes=data.get("duration_minutes"))
    if action == "network_shadow_get":
        return manager.network_shadow.snapshot()
    if action == "network_shadow_configure":
        return await manager.network_shadow.async_configure(
            revision=data.get("revision"), enabled=data.get("enabled"), mapping=data.get("mapping"),
            duration_minutes=data.get("duration_minutes"))
    if action == "settings":
        return await manager.async_settings(data.get("revision"), data.get("settings"))
    raise ServiceValidationError("Неизвестное действие")


async def _ws_handle(hass, connection, msg):
    action = msg["type"].split("/", 1)[1]
    if action != "get" and (connection.user is None or not connection.user.is_admin):
        connection.send_error(msg["id"], "unauthorized", "Требуются права администратора HA")
        return
    manager = hass.data.get(DOMAIN, {}).get("coordinator")
    if action == "get":
        connection.send_result(msg["id"], manager.snapshot() if manager is not None else {
            "ready": False, "error": "not_loaded", "revision": None, "count": None,
            "problems": [], "history": [], "deliveries": [], "sources": [], "settings": {},
            "notify_services": [], "update_entities": [], "integration_version": INTEGRATION_VERSION,
            "ui_version": UI_VERSION})
        return
    try:
        result = await _dispatch(_coordinator(hass), action, msg)
    except (ValueError, TypeError, OSError, HomeAssistantError):
        connection.send_error(msg["id"], "rejected", "Действие не сохранено: проверьте состояние и версию данных")
        return
    connection.send_result(msg["id"], result)


@callback
def async_register_api(hass):
    """API survives a storage startup failure so the panel can display it."""
    data = hass.data.setdefault(DOMAIN, {})
    if data.get("api_registered"):
        return
    for action in ("register_source", "sync_source", "report", "acknowledge", "snooze"):
        async def handler(call, action=action):
            await _require_service_admin(hass, call)
            try:
                return await _dispatch(_coordinator(hass), action, dict(call.data))
            except (ValueError, TypeError, OSError) as err:
                raise ServiceValidationError("Действие уведомлений не сохранено") from err
        hass.services.async_register(DOMAIN, action, handler, supports_response=SupportsResponse.OPTIONAL)
    schemas = {
        "get": {},
        "acknowledge": {vol.Required("episode_id"): str, vol.Required("condition_revision"): int},
        "snooze": {vol.Required("episode_id"): str, vol.Required("condition_revision"): int,
                   vol.Required("minutes"): int},
        "settings": {vol.Required("revision"): int, vol.Required("settings"): dict},
        "network_shadow_get": {},
        "network_shadow_configure": {vol.Required("revision"): int, vol.Required("enabled"): bool,
                                     vol.Optional("mapping"): dict, vol.Optional("duration_minutes"): int},
        "power_shadow_get": {},
        "power_shadow_configure": {vol.Required("revision"): int, vol.Required("enabled"): bool,
                                   vol.Optional("mapping"): dict, vol.Optional("duration_minutes"): int},
    }
    for action, fields in schemas.items():
        async def handle(hass, connection, msg):
            await _ws_handle(hass, connection, msg)
        handler = websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/{action}", **fields})(
            websocket_api.async_response(handle))
        websocket_api.async_register_command(hass, handler)
    data["api_registered"] = True


async def async_setup_entry(hass, entry):
    data = hass.data.setdefault(DOMAIN, {})
    previous = data.get("coordinator")
    if previous is not None and previous.entry_id != entry.entry_id:
        raise ConfigEntryNotReady("Допускается только один центр уведомлений")
    await async_register_panel(hass)
    async_register_api(hass)
    if previous is not None:
        if getattr(previous, "power_shadow", None) is not None:
            await previous.power_shadow.async_stop()
        if getattr(previous, "network_shadow", None) is not None:
            await previous.network_shadow.async_stop()
        await previous.async_stop()
    manager = NotificationCoordinator(hass, entry.entry_id)
    from .power_shadow_runtime import PowerShadowRuntime

    from .network_shadow_runtime import NetworkShadowRuntime

    manager.network_shadow = NetworkShadowRuntime(hass)
    manager.power_shadow = PowerShadowRuntime(hass)
    data["coordinator"] = manager
    try:
        await manager.async_start()
    except (OSError, ValueError, HomeAssistantError) as err:
        raise ConfigEntryNotReady("Хранилище уведомлений недоступно; исходные данные сохранены") from err
    await manager.power_shadow.async_start()
    await manager.network_shadow.async_start()
    return True


async def async_unload_entry(hass, entry):
    manager = hass.data.get(DOMAIN, {}).get("coordinator")
    if manager is not None and manager.entry_id == entry.entry_id:
        if getattr(manager, "power_shadow", None) is not None:
            await manager.power_shadow.async_stop()
        if getattr(manager, "network_shadow", None) is not None:
            await manager.network_shadow.async_stop()
        await manager.async_stop()
        async_unregister_panel(hass)
        if hass.data[DOMAIN].get("coordinator") is manager:
            hass.data[DOMAIN].pop("coordinator")
    return True

