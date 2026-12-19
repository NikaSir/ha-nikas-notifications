"""A missing new store is allowed; damaged or unwritten state is not empty."""
from copy import deepcopy
from datetime import timedelta
import importlib
import json
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant

from custom_components.nikas_notifications.registry import empty_state


@pytest.fixture
def storage_module():
    return importlib.import_module("custom_components.nikas_notifications.storage")


@pytest.fixture
async def hass(tmp_path):
    value = HomeAssistant(str(tmp_path))
    yield value
    await value.async_block_till_done()
    value.import_executor.shutdown(wait=True)


async def test_verified_round_trip_and_private_ha_wrapper(storage_module, hass):
    store = storage_module.RegistryStore(hass)
    assert await store.async_load() is None
    data = empty_state("persistent-instance")
    await store.async_save(data)
    assert await storage_module.RegistryStore(hass).async_load() == data
    wrapper = json.loads(Path(store.path).read_text())
    assert wrapper["key"] == "nikas_notifications.registry"
    assert wrapper["version"] == 1


@pytest.mark.parametrize("content", ["{broken", "{}", "null", '{"version":2,"data":{}}'])
async def test_corruption_is_not_recovered_as_zero(storage_module, hass, content):
    store = storage_module.RegistryStore(hass)
    path = Path(store.path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    with pytest.raises((ValueError, OSError)):
        await store.async_load()
    with pytest.raises((ValueError, OSError)):
        await store.async_save(empty_state())
    assert path.read_text() == content


async def test_previously_renamed_corruption_blocks_empty_start(storage_module, hass):
    store = storage_module.RegistryStore(hass)
    path = Path(store.path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.with_name(path.name + ".corrupt.earlier").write_text("broken")
    with pytest.raises(ValueError, match="corrupt"):
        await store.async_load()


async def test_suppressed_ha_write_error_cannot_look_committed(storage_module, hass, monkeypatch):
    store = storage_module.RegistryStore(hass)
    data = empty_state()
    await store.async_save(data)
    next_data = deepcopy(data)
    next_data["revision"] += 1

    async def silently_skip(*args, **kwargs):
        pass

    monkeypatch.setattr(storage_module.Store, "async_save", silently_skip)
    with pytest.raises(OSError, match="verified"):
        await store.async_save(next_data)
    assert await store.async_load() == data


async def test_invalid_registry_never_overwrites_valid_file(storage_module, hass):
    store = storage_module.RegistryStore(hass)
    data = empty_state()
    await store.async_save(data)
    invalid = deepcopy(data)
    invalid["problems"] = None
    with pytest.raises(ValueError):
        await store.async_save(invalid)
    assert await store.async_load() == data


async def test_missing_previously_saved_registry_is_not_a_new_store(storage_module, hass):
    store = storage_module.RegistryStore(hass)
    await store.async_save(empty_state("persistent-instance"))
    Path(store.path).unlink()

    with pytest.raises(ValueError, match="missing"):
        await storage_module.RegistryStore(hass).async_load()
    assert not Path(store.path).exists()


async def test_missing_registry_cannot_be_replaced_by_a_fresh_save(storage_module, hass):
    store = storage_module.RegistryStore(hass)
    await store.async_save(empty_state("persistent-instance"))
    Path(store.path).unlink()

    with pytest.raises(ValueError, match="missing"):
        await storage_module.RegistryStore(hass).async_save(empty_state("new-instance"))
    assert not Path(store.path).exists()


async def test_existing_valid_registry_is_adopted_with_private_identity(storage_module, hass):
    store = storage_module.RegistryStore(hass)
    data = empty_state("persistent-instance")
    await store.async_save(data)
    identity = Path(store.path + ".identity")
    identity.unlink()

    assert await storage_module.RegistryStore(hass).async_load() == data
    assert identity.stat().st_mode & 0o777 == 0o600
    wrapper = json.loads(identity.read_text())
    assert wrapper["key"] == "nikas_notifications.registry.identity"
    assert wrapper["data"] == {"instance_id": "persistent-instance"}


@pytest.mark.parametrize("content", ["{broken", "{}", "null", '{"version":2,"data":{}}'])
async def test_corrupt_identity_never_allows_overwriting_registry(storage_module, hass, content):
    store = storage_module.RegistryStore(hass)
    data = empty_state("persistent-instance")
    await store.async_save(data)
    path = Path(store.path)
    saved = path.read_text()
    identity = Path(store.path + ".identity")
    identity.write_text(content)

    other = storage_module.RegistryStore(hass)
    with pytest.raises(ValueError, match="identity"):
        await other.async_load()
    with pytest.raises(ValueError, match="identity"):
        await other.async_save(data)
    assert path.read_text() == saved
    assert identity.read_text() == content


async def test_renamed_corrupt_identity_is_not_silently_recreated(storage_module, hass):
    store = storage_module.RegistryStore(hass)
    await store.async_save(empty_state("persistent-instance"))
    identity = Path(store.path + ".identity")
    corrupt = identity.with_name(identity.name + ".corrupt.earlier")
    identity.rename(corrupt)

    with pytest.raises(ValueError, match="corrupt registry identity"):
        await storage_module.RegistryStore(hass).async_load()
    assert not identity.exists()
    assert corrupt.exists()


async def test_registry_from_another_instance_is_not_adopted_or_overwritten(storage_module, hass):
    store = storage_module.RegistryStore(hass)
    original = empty_state("persistent-instance")
    await store.async_save(original)
    path = Path(store.path)
    wrapper = json.loads(path.read_text())
    wrapper["data"] = empty_state("other-instance")
    path.write_text(json.dumps(wrapper))
    foreign = path.read_text()

    other = storage_module.RegistryStore(hass)
    with pytest.raises(ValueError, match="identity"):
        await other.async_load()
    with pytest.raises(ValueError, match="identity"):
        await other.async_save(original)
    assert path.read_text() == foreign


async def test_save_cannot_change_existing_identity(storage_module, hass):
    store = storage_module.RegistryStore(hass)
    original = empty_state("persistent-instance")
    await store.async_save(original)
    saved = Path(store.path).read_text()

    with pytest.raises(ValueError, match="identity"):
        await storage_module.RegistryStore(hass).async_save(empty_state("other-instance"))
    assert Path(store.path).read_text() == saved


@pytest.mark.parametrize("failure", ["raise", "skip"])
async def test_failed_identity_write_is_not_successful_save(storage_module, hass, monkeypatch, failure):
    store = storage_module.RegistryStore(hass)
    data = empty_state("persistent-instance")

    def fail_identity_write(*args, **kwargs):
        if failure == "raise":
            raise OSError("test identity write failure")

    with monkeypatch.context() as patch:
        patch.setattr(storage_module, "write_utf8_file_atomic", fail_identity_write)
        with pytest.raises(OSError):
            await store.async_save(data)
    # The successfully written main file is retained and can be safely adopted.
    assert json.loads(Path(store.path).read_text())["data"] == data
    assert await storage_module.RegistryStore(hass).async_load() == data
    Path(store.path).unlink()
    with pytest.raises(ValueError, match="missing"):
        await storage_module.RegistryStore(hass).async_load()


async def test_null_outbox_entry_stops_startup_as_storage_failure(storage_module, hass):
    store = storage_module.RegistryStore(hass)
    await store.async_save(empty_state("persistent-instance"))
    path = Path(store.path)
    wrapper = json.loads(path.read_text())
    wrapper["data"]["outbox"] = {"x": None}
    path.write_text(json.dumps(wrapper))
    damaged = path.read_text()
    module = importlib.import_module("custom_components.nikas_notifications.coordinator")
    coordinator = module.NotificationCoordinator(hass, "centre")

    with pytest.raises(ValueError):
        await coordinator.async_start(background=False)
    assert coordinator.ready is False
    assert coordinator.error == "storage_unavailable"
    assert coordinator.snapshot()["count"] is None
    assert path.read_text() == damaged


@pytest.mark.parametrize("container, changes", [
    ("outbox", None),
    ("outbox", {}),
    ("outbox", {"status": []}),
    ("outbox", {"attempt": "one"}),
    ("outbox", {"status": "pending", "next_attempt_at": None}),
    ("outbox", {"next_attempt_at": "tomorrow"}),
    ("outbox", {"receiver": None}),
    ("outbox", {"id": "different-job"}),
    ("action_tokens", None),
    ("action_tokens", {}),
    ("action_tokens", {"operation": []}),
    ("action_tokens", {"expires_at": "tomorrow"}),
    ("action_tokens", {"used_at": []}),
    ("action_tokens", {"condition_revision": True}),
    ("deliveries", None),
    ("deliveries", {}),
    ("deliveries", {"status": []}),
    ("deliveries", {"created_at": 0}),
    ("deliveries", {"attempt": True}),
])
async def test_malformed_delivery_records_are_rejected_before_recovery(
        storage_module, hass, container, changes):
    from custom_components.nikas_notifications import delivery
    from test_delivery import prepared_alert

    state, job_id, _ = prepared_alert(delivery)
    store = storage_module.RegistryStore(hass)
    await store.async_save(state)
    path = Path(store.path)
    wrapper = json.loads(path.read_text())
    records = wrapper["data"][container]
    key = job_id if container == "outbox" else next(iter(records)) if isinstance(records, dict) else 0
    if changes:
        records[key].update(changes)
    else:
        records[key] = changes
    path.write_text(json.dumps(wrapper))
    damaged = path.read_text()

    with pytest.raises(ValueError):
        await storage_module.RegistryStore(hass).async_load()
    with pytest.raises(ValueError):
        await storage_module.RegistryStore(hass).async_save(state)
    assert path.read_text() == damaged


@pytest.mark.parametrize("stage", [
    "pending", "submitting", "submitted", "failed", "unknown", "used_action", "recovered", "cancelled",
])
async def test_actual_delivery_states_round_trip(storage_module, hass, stage):
    from custom_components.nikas_notifications import delivery
    from test_delivery import NOW, action, opened, prepared_alert

    state, job_id, payload = prepared_alert(delivery)
    if stage == "pending":
        state = opened(delivery)
    elif stage in {"submitted", "failed", "unknown"}:
        state = delivery.finish_job(state, job_id, stage, NOW)
    elif stage == "used_action":
        state, _ = delivery.consume_action(state, action(payload, "ack"), NOW)
    elif stage == "recovered":
        state = delivery.recover_outbox(state, NOW + timedelta(seconds=1))
    elif stage == "cancelled":
        state = opened(delivery)
        candidate = deepcopy(state)
        candidate["settings"]["delivery_enabled"] = False
        state = delivery.plan_outbox(state, candidate, NOW)

    store = storage_module.RegistryStore(hass)
    await store.async_save(state)
    assert await storage_module.RegistryStore(hass).async_load() == state
