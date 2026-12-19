"""Diagnostics can be shared without exposing receiver or action credentials."""
import importlib
import json
from types import SimpleNamespace

import pytest


async def test_diagnostics_omit_tokens_messages_private_ids_and_receivers():
    module = importlib.import_module("custom_components.nikas_notifications.diagnostics")
    data = {"problems": {"private": {"status": "open", "severity": "warning", "quality": "verified",
              "message": "PRIVATE_MESSAGE"}}, "sources": {}, "history": [], "deliveries": [],
            "settings": {"delivery_enabled": False, "ha_notifications_enabled": False,
                         "badge_owner_confirmed": False, "notify_service": "notify.mobile_app_PRIVATE_DEVICE"},
            "action_tokens": {"PRIVATE_TOKEN": {"receiver": "PRIVATE_DEVICE"}}, "outbox": {}}
    manager = SimpleNamespace(data=data, ready=True, error=None)
    hass = SimpleNamespace(data={"nikas_notifications": {"coordinator": manager}})
    result = await module.async_get_config_entry_diagnostics(hass, SimpleNamespace(entry_id="PRIVATE_ENTRY"))
    serialized = json.dumps(result)
    assert "PRIVATE" not in serialized
    assert result["open_problem_count"] == 1
    assert result["delivery_enabled"] is False
