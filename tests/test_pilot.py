"""Optional cross-repository tests using the actual water journal and publisher.

Set NIKAS_WATER_SOURCE to the water repository root. No live HA is contacted.
"""
from copy import deepcopy
from datetime import timedelta
import importlib.util
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from homeassistant.util import dt as dt_util

from custom_components.nikas_notifications import async_register_api
from custom_components.nikas_notifications.registry import count
from test_ha_runtime import runtime
from test_registry import SOURCE


@pytest.fixture(scope="module")
def water():
    root = os.environ.get("NIKAS_WATER_SOURCE")
    if root is None:
        pytest.skip("Set NIKAS_WATER_SOURCE for cross-repository pilot verification")
    directory = Path(root) / "custom_components" / "water_treatment"
    assert (directory / "notifications.py").is_file(), "Water producer source missing"
    name = "_nikas_pilot_water"
    spec = importlib.util.spec_from_file_location(name, directory / "__init__.py",
                                                 submodule_search_locations=[str(directory)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


async def test_real_water_journal_service_delivery_and_restart_three_three_two(runtime, water):
    hass, centre, _ = runtime
    async_register_api(hass)
    manager = water.filters.FilterStore(hass)
    await manager.load()
    today = dt_util.now().date()
    data = deepcopy(manager.data)
    data["main"].update(mode="time", date=today.isoformat())
    data["softening_auto"] = False
    for item in data["cartridges"].values():
        item.update(date=(today - timedelta(days=800)).isoformat(), months=6)
    data["salt"] = water.filters.salt_action(data["salt"], "check",
        {"date": today.isoformat(), "level": "enough"}, today)
    manager.data = data
    manager.envelope["settings"] = deepcopy(data)
    await manager.store.async_save(manager.envelope)
    await manager.refresh_notifications()
    publisher = water.notifications.NotificationPublisher(hass, manager,
        SOURCE["instance_id"], "pilot-load-1", None)
    await publisher.publish()
    assert publisher.pending is None
    assert centre.snapshot()["count"] == 3
    problem = next(p for p in centre.snapshot()["problems"] if p["object_key"] == "softening")
    await centre.async_acknowledge(problem["episode_id"], problem["condition_revision"])
    assert centre.snapshot()["count"] == 3

    sent = []
    async def notify(call):
        sent.append(deepcopy(dict(call.data)))
    hass.services.async_register("notify", "mobile_app_pilot", notify)
    await centre.async_settings(centre.data["revision"], {"delivery_enabled": True,
        "notify_service": "notify.mobile_app_pilot", "badge_owner_confirmed": True})
    await centre.async_drain()
    before_revision = manager.revision
    await manager.mutate("replace", {"filter": "ferrostop"}, before_revision, "confirmed-replacement")
    assert (await manager.store.async_load())["notifications"] == manager.envelope["notifications"]
    await publisher.publish()
    await centre.async_drain()
    assert centre.snapshot()["count"] == 2
    assert sent[-1]["data"]["push"]["badge"] == 2
    assert centre.snapshot()["history"][-1]["resolution"]["evidence_id"] == "confirmed-replacement"
    saved_journal = deepcopy(manager.envelope)
    await manager.mutate("replace", {"filter": "ferrostop"}, before_revision, "confirmed-replacement")
    await publisher.publish()
    assert manager.envelope == saved_journal and centre.snapshot()["count"] == 2

    await centre.async_stop()
    reloaded = type(centre)(hass, "centre")
    hass.data["nikas_notifications"]["coordinator"] = reloaded
    await reloaded.async_start(background=False)
    publisher = water.notifications.NotificationPublisher(hass, manager,
        SOURCE["instance_id"], "pilot-load-2", None)
    await publisher.publish()
    assert reloaded.snapshot()["count"] == 2
    assert next(p for p in reloaded.snapshot()["problems"] if p["object_key"] == "softening")["acknowledged"]
    assert len(reloaded.data["history"]) == 1
    await reloaded.async_stop()


async def test_large_real_publisher_replay_sends_only_current_summary(runtime, water, monkeypatch):
    hass, centre, _ = runtime
    async_register_api(hass)
    sent, snapshots = [], []
    async def notify(call):
        sent.append(deepcopy(dict(call.data)))
    hass.services.async_register("notify", "mobile_app_pilot", notify)
    await centre.async_settings(centre.data["revision"], {"delivery_enabled": True,
        "notify_service": "notify.mobile_app_pilot", "badge_owner_confirmed": True})
    journal = water.notification_model.initial_state()
    now = dt_util.now()
    for index in range(301):
        evidence = None if index % 2 == 0 else {"kind": "filter_replaced", "evidence_id": f"past-{index}",
            "subject_id": "ferrostop", "source_revision": index, "evaluated_at": now.isoformat(), "details": {}}
        journal = water.notification_model.assess(journal, "ferrostop", "due" if evidence is None else "ok",
                                                  evidence, index, now)
    manager = SimpleNamespace(envelope={"notifications": journal})
    original = centre.async_sync_source
    async def capture(packet):
        result = await original(packet)
        snapshots.append((packet["complete"], centre.snapshot()["count"], count(centre.data)))
        await centre.async_drain()
        return result
    monkeypatch.setattr(centre, "async_sync_source", capture)
    publisher = water.notifications.NotificationPublisher(hass, manager,
        SOURCE["instance_id"], "pilot-replay", None)
    await publisher.publish()
    assert publisher.cursor == 301 and publisher.pending is None
    assert len(snapshots) == 3
    assert all(public_count is None and durable_count == 0
               for complete, public_count, durable_count in snapshots if not complete)
    assert snapshots[-1] == (True, 1, 1)
    assert len(sent) == 2  # One present summary and one absolute badge, no old alerts.
    assert all(p["data"]["push"]["badge"] == 1 for p in sent)
    assert len(centre.data["history"]) == 150


async def test_producer_absent_centre_and_overflow_do_not_close_episode(runtime, water, caplog):
    """At the journal boundary retain the unresolved episode; never silently close."""
    hass, centre, _ = runtime
    now = dt_util.now()
    journal = water.notification_model.assess(water.notification_model.initial_state(),
                                               "ferrostop", "due", None, 1, now)
    manager = SimpleNamespace(envelope={"notifications": journal})
    publisher = water.notifications.NotificationPublisher(hass, manager,
        SOURCE["instance_id"], "pilot-overflow", None)
    # No registered centre services yet, publisher must be a no-op.
    await publisher.publish()
    assert publisher.cursor is None
    assert manager.envelope["notifications"] == journal
    async_register_api(hass)
    await publisher.publish()
    assert centre.snapshot()["count"] == 1
    assert publisher.cursor == 1
    # Model the precise sequence boundary, without manufacturing 4095 unrelated events.
    journal["lifecycle_seq"] = 4096
    proof = {"kind": "filter_replaced", "evidence_id": "boundary",
             "subject_id": "ferrostop", "source_revision": 2,
             "evaluated_at": now.isoformat(), "details": {}}
    overflow = water.notification_model.assess(journal, "ferrostop", "ok", proof, 2, now)
    assert overflow["overflow"] and overflow["lifecycle_seq"] == 4096
    assert overflow["observations"]["ferrostop"]["state"] == "active"
    manager.envelope["notifications"] = overflow
    await publisher.publish()
    assert centre.snapshot()["count"] == 1 and publisher.cursor == 1
    assert "source lifecycle stream is full" in caplog.text
    assert not centre.data["history"]
