"""Behavioral contract: the badge follows unresolved episodes, not messages."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib
import importlib.util

import pytest

NOW = datetime(2026, 11, 8, 12, tzinfo=timezone.utc)
SOURCE = {"domain": "water_treatment", "instance_id": "test-entry"}


@pytest.fixture
def model():
    name = "custom_components.nikas_notifications.registry"
    assert importlib.util.find_spec(name) is not None, "Notification registry is not implemented"
    return importlib.import_module(name)


def observation(state="active", object_key="main", revision=1, evidence=None, **kwargs):
    value = {
        "object_key": object_key,
        "condition_key": "filter_maintenance",
        "state": state,
        "quality": "verified",
        "category": "maintenance",
        "severity": "warning",
        "title": "Фильтр требует замены",
        "message": "Срок приближается",
        "facts": {},
        "observed_at": NOW.isoformat(),
        "valid_until": None,
        "condition_revision": revision,
        "url": "/dashboard-water-treatment",
    }
    if evidence:
        value["resolution"] = evidence
    value.update(kwargs)
    return value


def resolution(evidence_id="replacement-1", subject="main"):
    return {
        "kind": "filter_replaced",
        "evidence_id": evidence_id,
        "source_revision": 3,
        "evaluated_at": NOW.isoformat(),
        "subject_id": subject,
        "details": {"occurred_date": "2026-11-08", "time_precision": "date"},
    }


def packet(observations, revision=1, transitions=None, complete=True, session="load-1"):
    return {
        "schema_version": 1,
        "source": SOURCE,
        "source_session": session,
        "revision": revision,
        "catalog_version": 1,
        "complete": complete,
        "observations": observations,
        "transitions": transitions or [],
    }


def registered(model):
    state = model.empty_state("test-ha")
    state, result = model.register_source(state, SOURCE, "load-1", NOW)
    assert result["lifecycle_cursor"] == 0
    return state


def only_open(model, state):
    values = [v for v in state["problems"].values() if v["status"] == "open"]
    assert model.count(state) == len(values)
    assert len(values) == 1
    return values[0]


def test_initial_active_opens_without_inventing_actual_start(model):
    state, result = model.apply_packet(registered(model), packet([observation()]), NOW)
    p = only_open(model, state)
    assert result["count"] == 1
    assert p["opened_at"] == NOW.isoformat()
    assert p.get("occurred_at") is None


def test_duplicate_packet_is_idempotent_and_does_not_mutate_input(model):
    original = registered(model)
    saved = deepcopy(original)
    state, _ = model.apply_packet(original, packet([observation()]), NOW)
    assert original == saved
    again, result = model.apply_packet(state, packet([observation()]), NOW)
    assert again == state
    assert result["duplicate"] is True
    assert model.count(again) == 1


def test_acknowledge_and_snooze_never_lower_count(model):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    episode = only_open(model, state)["episode_id"]
    state, _ = model.acknowledge(state, episode, 1, "owner", NOW)
    state, _ = model.snooze(state, episode, 1, "owner", 60, NOW)
    p = only_open(model, state)
    assert p["acknowledgements"]["owner"] == 1
    assert p["snoozes"]["owner"]["until"] == (NOW + timedelta(hours=1)).isoformat()


@pytest.mark.parametrize("change", [
    observation("inactive"),
    observation("unknown", quality="unavailable"),
    observation("inactive", quality="stale", evidence=resolution()),
])
def test_unknown_or_inactive_without_verified_evidence_stays_open(model, change):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    state, _ = model.apply_packet(state, packet([change], 2), NOW)
    assert model.count(state) == 1


def test_missing_from_complete_snapshot_stays_open_and_unverified(model):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    state, _ = model.apply_packet(state, packet([], 2), NOW)
    p = only_open(model, state)
    assert p["assessment"] == "unknown"
    assert p["quality"] == "unavailable"


def test_verified_solution_decrements_once_and_keeps_evidence(model):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    closed = observation("inactive", evidence=resolution())
    state, result = model.apply_packet(state, packet([closed], 2), NOW)
    assert result["count"] == 0
    assert state["history"][-1]["resolution"]["evidence_id"] == "replacement-1"
    again, _ = model.apply_packet(state, packet([closed], 3), NOW)
    assert model.count(again) == 0
    assert len(again["history"]) == len(state["history"])


def test_three_to_three_to_two(model):
    observations = [observation(object_key=k) for k in ("main", "ferrostop", "softening")]
    state, _ = model.apply_packet(registered(model), packet(observations), NOW)
    assert model.count(state) == 3
    p = next(iter(state["problems"].values()))
    state, _ = model.acknowledge(state, p["episode_id"], 1, "owner", NOW)
    assert model.count(state) == 3
    observations[0] = observation("inactive", evidence=resolution())
    state, _ = model.apply_packet(state, packet(observations, 2), NOW)
    assert model.count(state) == 2


def test_severity_changes_same_episode_but_requires_new_attention(model):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    first = only_open(model, state)["episode_id"]
    state, _ = model.acknowledge(state, first, 1, "owner", NOW)
    state, _ = model.apply_packet(state, packet([observation(revision=2, severity="urgent")], 2), NOW)
    p = only_open(model, state)
    assert p["episode_id"] == first
    assert p["acknowledgements"].get("owner") != p["condition_revision"]


def test_replay_boundaries_is_atomic_and_does_not_inherit_ack(model):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    first = only_open(model, state)["episode_id"]
    state, _ = model.acknowledge(state, first, 1, "owner", NOW)
    transitions = [
        {"transition_id": "t1", "lifecycle_seq": 1, "observation": observation("inactive", evidence=resolution())},
        {"transition_id": "t2", "lifecycle_seq": 2, "observation": observation(revision=2)},
    ]
    state, result = model.apply_packet(state, packet([observation(revision=2)], 2, transitions), NOW)
    p = only_open(model, state)
    assert result["count"] == 1
    assert result["lifecycle_cursor"] == 2
    assert p["episode_id"] != first
    assert not p["acknowledgements"]
    assert state["history"][-1]["episode_id"] == first


def test_lifecycle_gap_rejects_whole_transaction(model):
    state = registered(model)
    saved = deepcopy(state)
    transitions = [{"transition_id": "t2", "lifecycle_seq": 2, "observation": observation()}]
    with pytest.raises(ValueError, match="lifecycle"):
        model.apply_packet(state, packet([observation()], 1, transitions), NOW)
    assert state == saved


def test_same_revision_with_different_content_rejected(model):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    with pytest.raises(ValueError, match="revision"):
        model.apply_packet(state, packet([observation(title="Different")]), NOW)


def test_new_session_preserves_count_and_rejects_retired_session(model):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    state, _ = model.register_source(state, SOURCE, "load-2", NOW)
    assert model.count(state) == 1
    with pytest.raises(ValueError, match="session"):
        model.apply_packet(state, packet([observation("inactive", evidence=resolution())], 2), NOW)
    with pytest.raises(ValueError, match="retired"):
        model.register_source(state, SOURCE, "load-1", NOW)


def test_stale_button_cannot_acknowledge_new_episode(model):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    old = only_open(model, state)["episode_id"]
    state, _ = model.apply_packet(state, packet([observation("inactive", evidence=resolution())], 2), NOW)
    state, _ = model.apply_packet(state, packet([observation()], 3), NOW)
    with pytest.raises(ValueError, match="episode"):
        model.acknowledge(state, old, 1, "owner", NOW)
    assert model.count(state) == 1


def test_used_evidence_cannot_resolve_a_later_episode(model):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    closed = observation("inactive", evidence=resolution())
    state, _ = model.apply_packet(state, packet([closed], 2), NOW)
    state, _ = model.apply_packet(state, packet([observation()], 3), NOW)
    with pytest.raises(ValueError, match="evidence"):
        model.apply_packet(state, packet([closed], 4), NOW)
    assert model.count(state) == 1


@pytest.mark.parametrize("change", [
    {"url": "https://example.invalid/"},
    {"condition_revision": True},
    {"observed_at": "2026-11-08T12:00:00"},
    {"state": "normal"},
    {"facts": {"not_json": float("nan")}},
])
def test_invalid_packets_never_partially_apply(model, change):
    state = registered(model)
    with pytest.raises(ValueError):
        model.apply_packet(state, packet([observation(), observation(object_key="ferrostop", **change)]), NOW)
    assert model.count(state) == 0


def test_boolean_protocol_version_is_not_integer_version(model):
    bad = packet([observation()])
    bad["schema_version"] = True
    with pytest.raises(ValueError):
        model.apply_packet(registered(model), bad, NOW)


@pytest.mark.parametrize("damage", ["profiles", "resolution", "source_key", "source_session"])
def test_structural_corruption_cannot_silently_drop_incidents(model, damage):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    p = next(iter(state["problems"].values()))
    if damage == "profiles":
        p["profiles"] = []
    elif damage == "resolution":
        p["status"] = "resolved"
    elif damage == "source_key":
        state["sources"]["wrong-key"] = state["sources"].pop(next(iter(state["sources"])))
    else:
        next(iter(state["sources"].values())).pop("session")
    with pytest.raises(ValueError):
        model.validate_state(state)


def test_expired_snapshot_does_not_claim_freshness_before_next_timer(model):
    state, _ = model.apply_packet(registered(model), packet([observation(
        valid_until=(NOW + timedelta(seconds=1)).isoformat())]), NOW)
    assert model.public_problems(state, NOW + timedelta(seconds=2))[0]["quality"] == "stale"
    assert model.count(state) == 1


def test_batched_replay_is_staged_until_final_snapshot_and_survives_register(model):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    old = only_open(model, state)["episode_id"]
    closed = {"transition_id": "close", "lifecycle_seq": 1,
              "observation": observation("inactive", evidence=resolution())}
    batch = {**packet([], 2, [closed], complete=False), "replay": True}
    staged, result = model.apply_packet(state, batch, NOW)
    assert result["reconciling"] is True
    assert result["lifecycle_cursor"] == 1
    assert model.count(staged) == 1
    assert staged["history"] == []
    assert model.validate_state(staged)
    same, repeated = model.apply_packet(staged, batch, NOW)
    assert same == staged and repeated["lifecycle_cursor"] == 1
    staged, registered_result = model.register_source(staged, SOURCE, "load-2", NOW)
    assert registered_result["lifecycle_cursor"] == 1
    active = {"transition_id": "open", "lifecycle_seq": 2, "observation": observation(revision=2)}
    final = {**packet([observation(revision=2)], 1, [active], session="load-2"), "replay": True}
    state, result = model.apply_packet(staged, final, NOW)
    assert result["reconciled"] is True
    assert only_open(model, state)["episode_id"] != old
    assert len(state["history"]) == 1
    assert model.count(state) == 1
    assert model.validate_state(state)


def test_gap_in_staged_replay_never_alters_live_ledger(model):
    state, _ = model.apply_packet(registered(model), packet([observation()]), NOW)
    closed = {"transition_id": "close", "lifecycle_seq": 1,
              "observation": observation("inactive", evidence=resolution())}
    state, _ = model.apply_packet(state, {**packet([], 2, [closed], complete=False), "replay": True}, NOW)
    saved = deepcopy(state)
    gap = {"transition_id": "wrong", "lifecycle_seq": 3, "observation": observation(revision=3)}
    with pytest.raises(ValueError, match="lifecycle"):
        model.apply_packet(state, {**packet([], 3, [gap]), "replay": True}, NOW)
    assert state == saved and model.count(state) == 1
