"""Exercise real Home Assistant 2026.11 services, states, storage and callbacks."""
from copy import deepcopy
from datetime import datetime, timezone
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, Context
from homeassistant.exceptions import ServiceValidationError, Unauthorized, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import device_registry as dr

from test_registry import SOURCE, packet, observation, resolution
from custom_components.nikas_notifications.protocol import source_key


@pytest.fixture
async def runtime(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    entries = {
        SOURCE["instance_id"]: SimpleNamespace(entry_id=SOURCE["instance_id"],
            domain=SOURCE["domain"], state=ConfigEntryState.LOADED),
        "centre": SimpleNamespace(entry_id="centre", domain="nikas_notifications",
            state=ConfigEntryState.LOADED),
    }
    hass.config_entries = SimpleNamespace(async_get_entry=entries.get,
        async_entries=lambda domain=None: [e for e in entries.values() if domain is None or e.domain == domain],
        async_wait_initialized=AsyncMock())
    dr.async_setup(hass)
    await dr.async_load(hass)
    await er.async_load(hass)
    module = importlib.import_module("custom_components.nikas_notifications.coordinator")
    coordinator = module.NotificationCoordinator(hass, "centre")
    hass.data.setdefault("nikas_notifications", {})["coordinator"] = coordinator
    await coordinator.async_start(background=False)
    yield hass, coordinator, entries
    await coordinator.async_stop()
    await hass.async_block_till_done()
    hass.import_executor.shutdown(wait=True)


async def test_committed_issue_ack_restart_preserves_count(runtime):
    hass, coordinator, _ = runtime
    await coordinator.async_register_source({"source": SOURCE, "source_session": "load-1"})
    assert (await coordinator.async_sync_source(packet([observation()])))["count"] == 1
    issue = coordinator.snapshot()["problems"][0]
    await coordinator.async_acknowledge(issue["episode_id"], issue["condition_revision"])
    assert coordinator.snapshot()["count"] == 1
    assert coordinator.snapshot()["problems"][0]["acknowledged"]
    await coordinator.async_stop()
    other = type(coordinator)(hass, "centre")
    await other.async_start(background=False)
    assert other.snapshot()["count"] == 1
    assert other.snapshot()["problems"][0]["acknowledged"]
    await other.async_stop()


async def test_failed_resolution_write_keeps_memory_and_blocks_false_zero(runtime, monkeypatch):
    _, c, _ = runtime
    await c.async_register_source({"source": SOURCE, "source_session": "load-1"})
    await c.async_sync_source(packet([observation()]))
    saved = deepcopy(c.data)
    monkeypatch.setattr(c.store, "async_save", AsyncMock(side_effect=OSError("test disk failure")))
    with pytest.raises(OSError):
        await c.async_sync_source(packet([observation("inactive", evidence=resolution())], 2))
    assert c.data == saved
    assert not c.snapshot()["ready"]
    assert c.snapshot()["count"] is None


async def test_settings_require_current_revision_and_registered_target(runtime):
    hass, c, _ = runtime
    async def noop(call):
        return None
    hass.services.async_register("notify", "mobile_app_test", noop)
    old_revision = c.snapshot()["revision"]
    await c.async_register_source({"source": SOURCE, "source_session": "load-1"})
    with pytest.raises(ValueError, match="revision"):
        await c.async_settings(old_revision, {"ha_notifications_enabled": True})
    with pytest.raises(ValueError, match="badge"):
        await c.async_settings(c.data["revision"], {"delivery_enabled": True,
            "notify_service": "notify.mobile_app_test"})
    with pytest.raises(ValueError, match="notify"):
        await c.async_settings(c.data["revision"], {"notify_service": "notify.mobile_app_missing"})
    assert c.snapshot()["settings"]["delivery_enabled"] is False


async def test_registered_real_ha_service_has_durable_response_and_admin_guard(runtime):
    hass, c, _ = runtime
    integration = importlib.import_module("custom_components.nikas_notifications")
    integration.async_register_api(hass)
    register = {"source": SOURCE, "source_session": "load-1"}
    result = await hass.services.async_call("nikas_notifications", "register_source", register,
                                           blocking=True, return_response=True)
    assert result["accepted"]
    result = await hass.services.async_call("nikas_notifications", "sync_source", packet([observation()]),
                                           blocking=True, return_response=True)
    assert result["count"] == 1
    assert (await c.store.async_load())["revision"] == c.data["revision"]
    hass.auth = SimpleNamespace(async_get_user=AsyncMock(return_value=SimpleNamespace(is_admin=False)))
    with pytest.raises((ServiceValidationError, Unauthorized)):
        await hass.services.async_call("nikas_notifications", "register_source", register,
            blocking=True, return_response=True, context=Context(user_id="regular-user"))


async def test_nonexistent_or_wrong_domain_source_cannot_register(runtime):
    _, c, _ = runtime
    with pytest.raises(ValueError, match="source"):
        await c.async_register_source({"source": {"domain": "other", "instance_id": "test-entry"},
                                       "source_session": "s"})


async def test_no_outbound_calls_when_delivery_disabled(runtime):
    hass, c, _ = runtime
    sent = []
    async def collect(call):
        sent.append(call.data)
    hass.services.async_register("notify", "mobile_app_test", collect)
    await c.async_register_source({"source": SOURCE, "source_session": "load-1"})
    await c.async_sync_source(packet([observation()]))
    await c.async_drain()
    assert not sent
    assert not c.data["outbox"]


async def test_ws_schema_read_and_mutation_are_executable_in_real_ha(runtime):
    hass, c, _ = runtime
    integration = importlib.import_module("custom_components.nikas_notifications")
    integration.async_register_api(hass)
    connection = SimpleNamespace(user=SimpleNamespace(is_admin=False),
        send_result=Mock(), send_error=Mock(), async_handle_exception=Mock())
    handler, _ = hass.data["websocket_api"]["nikas_notifications/get"]
    handler(hass, connection, {"id": 1, "type": "nikas_notifications/get"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert connection.send_result.call_args.args[1]["ready"]
    handler, schema = hass.data["websocket_api"]["nikas_notifications/settings"]
    message = schema({"id": 2, "type": "nikas_notifications/settings",
        "revision": c.data["revision"], "settings": {"ha_notifications_enabled": True}})
    handler(hass, connection, message)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert connection.send_error.call_args.args[1] == "unauthorized"
    assert not c.data["settings"]["ha_notifications_enabled"]


async def test_new_start_has_no_persisted_runtime_attestation_authority(runtime):
    hass, c, _ = runtime
    runtime_proof = {"domain": SOURCE["domain"], "instance_id": SOURCE["instance_id"],
        "process_session": c.process_session, "load_generation": "load-1", "version": "test",
        "fingerprint": "a" * 64, "verified": True,
        "loaded_at": datetime.now(timezone.utc).isoformat()}
    await c.async_register_source({"source": SOURCE, "source_session": "load-1", "runtime": runtime_proof})
    assert c.live_runtime
    await c.async_stop()
    other = type(c)(hass, "centre")
    await other.async_start(background=False)
    assert not other.live_runtime
    assert other.data["sources"][source_key(SOURCE)]["runtime"] == runtime_proof
    await other.async_stop()


async def test_dispatch_is_persisted_first_and_badge_is_current_absolute_count(runtime):
    hass, c, _ = runtime
    sent = []
    async def collect(call):
        persisted = await c.store.async_load()
        assert any(j["status"] == "submitting" for j in persisted["outbox"].values())
        sent.append(deepcopy(dict(call.data)))
    hass.services.async_register("notify", "mobile_app_test", collect)
    await c.async_register_source({"source": SOURCE, "source_session": "load-1"})
    observations = [observation(object_key=x) for x in ("main", "ferrostop", "softening")]
    await c.async_sync_source(packet(observations))
    await c.async_settings(c.data["revision"], {"delivery_enabled": True,
        "badge_owner_confirmed": True, "notify_service": "notify.mobile_app_test"})
    await c.async_drain()
    assert sent and all(p["data"]["push"]["badge"] == 3 for p in sent)
    issue = c.snapshot()["problems"][0]
    await c.async_acknowledge(issue["episode_id"], issue["condition_revision"])
    assert c.snapshot()["count"] == 3
    observations[0] = observation("inactive", evidence=resolution())
    await c.async_sync_source(packet(observations, 2))
    await c.async_drain()
    assert sent[-1] == {"message": "delete_alert", "data": {"push": {"badge": 2}}}
    assert {d["status"] for d in c.snapshot()["deliveries"]} == {"submitted"}


async def test_prepare_save_failure_prevents_any_notify_submission(runtime, monkeypatch):
    hass, c, _ = runtime
    sent = []
    async def collect(call):
        sent.append(call.data)
    hass.services.async_register("notify", "mobile_app_test", collect)
    await c.async_settings(c.data["revision"], {"delivery_enabled": True,
        "badge_owner_confirmed": True, "notify_service": "notify.mobile_app_test"})
    saved = deepcopy(c.data)
    monkeypatch.setattr(c.store, "async_save", AsyncMock(side_effect=OSError("test failure")))
    with pytest.raises(OSError):
        await c.async_drain()
    assert not sent
    assert c.data == saved


async def test_service_failure_is_not_recorded_as_submitted(runtime):
    hass, c, _ = runtime
    async def reject(call):
        raise HomeAssistantError("PRIVATE_TRANSPORT_DETAIL")
    hass.services.async_register("notify", "mobile_app_test", reject)
    await c.async_settings(c.data["revision"], {"delivery_enabled": True,
        "badge_owner_confirmed": True, "notify_service": "notify.mobile_app_test"})
    await c.async_drain()
    assert c.snapshot()["deliveries"][-1]["status"] == "failed"
    assert "PRIVATE" not in str(c.snapshot())


async def test_corrupt_start_keeps_panel_and_read_api_available(runtime, monkeypatch):
    from pathlib import Path
    hass, c, _ = runtime
    integration = importlib.import_module("custom_components.nikas_notifications")
    register_panel = AsyncMock()
    monkeypatch.setattr(integration, "async_register_panel", register_panel)
    Path(c.store.path).write_text("{broken")
    with pytest.raises(ConfigEntryNotReady):
        await integration.async_setup_entry(hass, SimpleNamespace(entry_id="centre"))
    register_panel.assert_awaited_once_with(hass)
    assert "nikas_notifications/get" in hass.data["websocket_api"]
    failed = hass.data["nikas_notifications"]["coordinator"]
    assert failed.snapshot()["count"] is None
    assert not failed.snapshot()["ready"]
    assert Path(c.store.path).read_text() == "{broken"


async def test_removed_centre_can_be_readded_without_losing_or_duplicating_update(runtime, monkeypatch):
    from test_updates import manifest, OFFERED_REF
    hass, c, entries = runtime
    integration = importlib.import_module("custom_components.nikas_notifications")
    monkeypatch.setattr(integration, "async_register_panel", AsyncMock())
    monkeypatch.setattr(integration, "async_unregister_panel", Mock())
    original_start = type(c).async_start

    async def start_without_background(manager):
        await original_start(manager, background=False)

    monkeypatch.setattr(type(c), "async_start", start_without_background)
    entity = er.async_get(hass).async_get_or_create("update", "marketplace", "readded-centre-update",
                                                   suggested_object_id="readded_centre_water")
    hass.states.async_set(entity.entity_id, "on", {"installed_version": "old0001",
        "latest_version": OFFERED_REF, "in_progress": False,
        "release_url": "https://github.com/NikaSir/ha-water-treatment"})
    c._resolver = SimpleNamespace(async_get=AsyncMock(return_value=manifest()))
    await c.async_settings(c.data["revision"], {"update_entity_id": entity.entity_id})
    await c.async_refresh_update()
    episode = c.snapshot()["problems"][0]["episode_id"]
    assert c.snapshot()["count"] == 1

    assert await integration.async_unload_entry(hass, entries.pop("centre"))
    entries["centre-readded"] = SimpleNamespace(entry_id="centre-readded", domain="nikas_notifications",
                                                 state=ConfigEntryState.LOADED)
    assert await integration.async_setup_entry(hass, entries["centre-readded"])
    replacement = hass.data["nikas_notifications"]["coordinator"]
    try:
        replacement._resolver = SimpleNamespace(async_get=AsyncMock(return_value=manifest()))
        await replacement.async_refresh_update()
        assert replacement.snapshot()["count"] == 1
        assert replacement.snapshot()["problems"][0]["episode_id"] == episode
        await replacement._tick(datetime.now(timezone.utc))
        assert replacement.snapshot()["problems"][0]["quality"] == "verified"
    finally:
        await replacement.async_stop()


async def test_update_requires_live_build_mapping_and_survives_entity_rename(runtime):
    from test_updates import manifest, runtime as runtime_proof, OFFERED_REF
    hass, c, _ = runtime
    entities = er.async_get(hass)
    registered_entity = entities.async_get_or_create("update", "marketplace", "synthetic-water-repo",
                                                     suggested_object_id="pilot_water")
    entity_id = registered_entity.entity_id
    attrs = {"installed_version": "old0001", "latest_version": OFFERED_REF,
             "in_progress": False, "release_url": "https://github.com/NikaSir/ha-water-treatment"}
    hass.states.async_set(entity_id, "on", attrs)
    c._resolver = SimpleNamespace(async_get=AsyncMock(return_value=manifest()))
    await c.async_settings(c.data["revision"], {"update_entity_id": entity_id})
    await c.async_refresh_update()
    issue = c.snapshot()["problems"][0]
    assert issue["facts"]["provider"] == "marketplace"
    assert c.snapshot()["count"] == 1
    assert issue["object_key"] == registered_entity.id

    attrs["installed_version"] = OFFERED_REF
    hass.states.async_set(entity_id, "off", attrs)
    await c.async_refresh_update()
    assert c.snapshot()["count"] == 1  # Downloaded/installed field is not running code.

    renamed = "update.pilot_water_renamed"
    entities.async_update_entity(entity_id, new_entity_id=renamed)
    hass.states.async_remove(entity_id)
    hass.states.async_set(renamed, "off", attrs)
    await c.async_refresh_update()
    assert c.snapshot()["problems"][0]["episode_id"] == issue["episode_id"]
    assert c.snapshot()["settings"]["update_entity_id"] == renamed

    proof = runtime_proof(instance_id=SOURCE["instance_id"], process_session=c.process_session,
                          load_generation="load-new", loaded_at=datetime.now(timezone.utc).isoformat())
    await c.async_register_source({"source": SOURCE, "source_session": "load-new", "runtime": proof})
    await c.async_refresh_update()
    assert c.snapshot()["count"] == 0
    assert c.snapshot()["history"][0]["resolution"]["kind"] == "update_applied"


async def test_wrong_repository_cannot_be_closed_using_water_runtime(runtime):
    from test_updates import manifest, runtime as runtime_proof, OFFERED_REF
    hass, c, _ = runtime
    entity = er.async_get(hass).async_get_or_create("update", "marketplace", "different-integration",
                                                   suggested_object_id="different_integration")
    attrs = {"installed_version": "old0001", "latest_version": OFFERED_REF,
             "in_progress": False, "release_url": "https://github.com/example/another-integration"}
    hass.states.async_set(entity.entity_id, "on", attrs)
    c._resolver = SimpleNamespace(async_get=AsyncMock(return_value=manifest()))
    await c.async_settings(c.data["revision"], {"update_entity_id": entity.entity_id})
    await c.async_refresh_update()
    proof = runtime_proof(instance_id=SOURCE["instance_id"], process_session=c.process_session,
                          load_generation="load-new", loaded_at=datetime.now(timezone.utc).isoformat())
    await c.async_register_source({"source": SOURCE, "source_session": "load-new", "runtime": proof})
    attrs["installed_version"] = OFFERED_REF
    hass.states.async_set(entity.entity_id, "off", attrs)
    await c.async_refresh_update()
    assert c.snapshot()["count"] == 1
    assert c.snapshot()["problems"][0]["facts"]["reason"] == "repository_mapping_unverified"


async def test_partial_replay_never_submits_intermediate_badge_zero(runtime):
    from custom_components.nikas_notifications.registry import count
    hass, c, _ = runtime
    sent = []
    async def collect(call):
        sent.append(dict(call.data))
    hass.services.async_register("notify", "mobile_app_test", collect)
    await c.async_register_source({"source": SOURCE, "source_session": "load-1"})
    await c.async_sync_source(packet([observation()]))
    await c.async_settings(c.data["revision"], {"delivery_enabled": True,
        "badge_owner_confirmed": True, "notify_service": "notify.mobile_app_test"})
    await c.async_drain()
    sent.clear()
    closed = {"transition_id": "closed", "lifecycle_seq": 1,
              "observation": observation("inactive", evidence=resolution())}
    await c.async_sync_source({**packet([], 2, [closed], complete=False), "replay": True})
    assert c.snapshot()["count"] is None
    assert c.snapshot()["error"] == "source_reconciling"
    assert count(c.data) == 1
    await c.async_drain()
    assert not sent
    active = {"transition_id": "new", "lifecycle_seq": 2, "observation": observation(revision=2)}
    await c.async_sync_source({**packet([observation(revision=2)], 3, [active]), "replay": True})
    assert c.snapshot()["ready"] and c.snapshot()["count"] == 1
    await c.async_drain()
    assert sent and all(p["data"]["push"]["badge"] == 1 for p in sent)
