"""Outbox policy is independent from real HA delivery and phone observations."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib
import json

import pytest

from custom_components.nikas_notifications import registry


NOW = datetime(2026, 11, 8, 12, tzinfo=timezone.utc)
SOURCE = {"domain": "water_treatment", "instance_id": "test-entry"}
RECEIVER = "notify.mobile_app_test_phone"


@pytest.fixture
def delivery():
    return importlib.import_module("custom_components.nikas_notifications.delivery")


def observation(key="main", revision=1, **changes):
    value = {
        "object_key": key, "condition_key": "filter_maintenance", "state": "active",
        "quality": "verified", "category": "maintenance", "severity": "warning",
        "title": "Проверить фильтр", "message": "Приближается срок замены",
        "facts": {}, "observed_at": NOW.isoformat(), "valid_until": None,
        "condition_revision": revision, "url": "/dashboard-water-treatment",
    }
    value.update(changes)
    return value


def apply(state, observations, *, now=NOW):
    source = next(iter(state["sources"].values()))
    return registry.apply_packet(state, {
        "schema_version": 1, "source": SOURCE, "source_session": "source-load",
        "revision": source["revision"] + 1, "catalog_version": 1,
        "complete": True, "observations": observations, "transitions": [],
    }, now)[0]


def initial(*, enabled=True):
    value = registry.register_source(registry.empty_state("test-centre"), SOURCE,
                                     "source-load", NOW)[0]
    if enabled:
        value["settings"].update(delivery_enabled=True, badge_owner_confirmed=True,
                                 notify_service=RECEIVER)
    return value


def pending(state, kind=None):
    return [job for job in state["outbox"].values()
            if (job["status"] == "pending"
                or job["status"] == "failed" and job.get("next_attempt_at") is not None)
            and (kind is None or job["kind"] == kind)]


def opened(delivery, amount=1):
    before = initial()
    current = apply(before, [observation(key) for key in ("main", "ferrostop", "softening")[:amount]])
    return delivery.plan_outbox(before, current, NOW)


def close_main(state):
    observations = [observation("main", state="inactive", resolution={
        "kind": "filter_replaced", "evidence_id": "saved-replacement", "source_revision": 3,
        "evaluated_at": NOW.isoformat(), "subject_id": "main", "details": {},
    })]
    observations += [observation(p["object_key"], p["condition_revision"])
                     for p in state["problems"].values() if p["object_key"] != "main"]
    return apply(state, observations)


def prepared_alert(delivery):
    state = opened(delivery)
    job_id = pending(state, "alert")[0]["id"]
    prepared, payload = delivery.prepare_job(state, job_id, NOW)
    return prepared, job_id, payload


def action(payload, verb):
    return next(item["action"] for item in payload["data"]["actions"]
                if item["action"].startswith("NIKAS_" + verb.upper() + "_"))


def test_default_off_never_queues_and_does_not_change_count(delivery):
    before = initial(enabled=False)
    candidate = apply(before, [observation()])
    saved = deepcopy(candidate)
    result = delivery.plan_outbox(before, candidate, NOW)
    assert candidate == saved
    assert registry.count(result) == 1
    assert result["outbox"] == {}
    assert delivery.next_job(result, NOW) is None


def test_enabling_coalesces_current_issues_into_one_summary_and_badge(delivery):
    before = apply(initial(enabled=False), [observation(k) for k in ("main", "ferrostop", "softening")])
    candidate = deepcopy(before)
    candidate["settings"].update(delivery_enabled=True, badge_owner_confirmed=True,
                                 notify_service=RECEIVER)
    state = delivery.plan_outbox(before, candidate, NOW)
    assert len(pending(state, "summary")) == 1
    assert len(pending(state, "badge")) == 1
    assert pending(state, "alert") == []
    again = delivery.plan_outbox(state, state, NOW, reconcile=True)
    assert len(pending(again, "summary")) == 1
    assert len(pending(again, "badge")) == 1
    assert registry.count(again) == 3


def test_live_episode_gets_one_alert_and_unchanged_ticks_do_not_repeat(delivery):
    state = opened(delivery)
    assert len(pending(state, "alert")) == 1
    assert len(pending(state, "badge")) == 1
    repeated = delivery.plan_outbox(state, state, NOW + timedelta(minutes=1))
    assert repeated == state
    job_id = pending(state, "alert")[0]["id"]
    submitted, _ = delivery.prepare_job(state, job_id, NOW)
    finished = delivery.finish_job(submitted, job_id, "submitted", NOW)
    assert delivery.plan_outbox(finished, finished, NOW) == finished


def test_badge_uses_current_absolute_count_and_silent_command(delivery):
    state = opened(delivery, 3)
    badge_id = pending(state, "badge")[0]["id"]
    solved = close_main(state)
    prepared, payload = delivery.prepare_job(solved, badge_id, NOW)
    assert payload == {"message": "delete_alert", "data": {"push": {"badge": 2}}}
    assert prepared["outbox"][badge_id]["status"] == "submitting"
    assert registry.count(prepared) == 2
    assert state["outbox"][badge_id]["status"] == "pending"


@pytest.mark.parametrize("change", ["resolved", "revision", "ack", "snooze", "unknown", "expired"])
def test_unsent_obsolete_alert_is_cancelled_at_dispatch(delivery, change):
    state = opened(delivery)
    job_id = pending(state, "alert")[0]["id"]
    p = next(iter(state["problems"].values()))
    if change == "resolved":
        state = close_main(state)
    elif change == "revision":
        state = apply(state, [observation(revision=2, severity="urgent")])
    elif change == "ack":
        state = registry.acknowledge(state, p["episode_id"], 1, "owner", NOW)[0]
    elif change == "snooze":
        state = registry.snooze(state, p["episode_id"], 1, "owner", 60, NOW)[0]
    elif change == "unknown":
        state = apply(state, [observation(state="unknown", quality="unavailable")])
    else:
        state = apply(state, [observation(valid_until=(NOW + timedelta(seconds=1)).isoformat())])
    result, payload = delivery.prepare_job(state, job_id, NOW + timedelta(seconds=2))
    assert payload is None
    assert result["outbox"][job_id]["status"] == "cancelled"
    assert result["outbox"][job_id]["attempt"] == 0
    assert registry.count(result) == (0 if change == "resolved" else 1)


def test_receiver_dispatch_is_serial(delivery):
    state = opened(delivery, 3)
    job_id = delivery.next_job(state, NOW)
    state, payload = delivery.prepare_job(state, job_id, NOW)
    assert payload is not None
    assert delivery.next_job(state, NOW) is None
    state = delivery.finish_job(state, job_id, "submitted", NOW)
    assert delivery.next_job(state, NOW) is not None


def test_explicit_failures_have_three_bounded_retries(delivery):
    state = opened(delivery)
    job_id = pending(state, "alert")[0]["id"]
    current_time = NOW
    for attempt, delay in enumerate((30, 120, 600, None), start=1):
        state, payload = delivery.prepare_job(state, job_id, current_time)
        assert payload is not None
        assert state["outbox"][job_id]["attempt"] == attempt
        state = delivery.finish_job(state, job_id, "failed", current_time, error="service_error")
        job = state["outbox"][job_id]
        if delay is not None:
            assert job["next_attempt_at"] == (current_time + timedelta(seconds=delay)).isoformat()
            assert delivery.prepare_job(state, job_id, current_time)[1] is None
            current_time += timedelta(seconds=delay)
        else:
            assert job["next_attempt_at"] is None
            assert delivery.prepare_job(state, job_id, current_time + timedelta(days=1))[1] is None
    assert registry.count(state) == 1


def test_uncertain_attempt_never_blindly_retries_alert(delivery):
    state, job_id, _ = prepared_alert(delivery)
    state = delivery.finish_job(state, job_id, "unknown", NOW, error="submission_timeout")
    assert state["outbox"][job_id]["next_attempt_at"] is None
    assert delivery.prepare_job(state, job_id, NOW + timedelta(days=1))[1] is None
    state = delivery.plan_outbox(state, state, NOW + timedelta(minutes=10))
    assert pending(state, "alert") == []
    assert len(pending(state, "badge")) == 1
    assert registry.count(state) == 1


def test_uncertain_badge_can_retry_without_immediate_loop_and_is_bounded(delivery):
    state = opened(delivery)
    # ACK removes the ordinary alert, while the absolute badge still needs sync.
    p = next(iter(state["problems"].values()))
    candidate = registry.acknowledge(state, p["episode_id"], 1, "owner", NOW)[0]
    state = delivery.plan_outbox(state, candidate, NOW)
    job_id = pending(state, "badge")[0]["id"]
    current_time = NOW
    for attempt, delay in enumerate((30, 120, 600, None), 1):
        assert delivery.next_job(state, current_time) == job_id
        state, payload = delivery.prepare_job(state, job_id, current_time)
        assert payload["data"]["push"]["badge"] == 1
        state = delivery.finish_job(state, job_id, "unknown", current_time,
                                    error="submission_timeout")
        assert delivery.next_job(state, current_time) is None
        if delay is not None:
            current_time += timedelta(seconds=delay)
        else:
            assert delivery.next_job(state, current_time + timedelta(days=1)) is None
    assert state["outbox"][job_id]["attempt"] == 4


def test_prepare_cannot_start_a_second_request_for_same_receiver(delivery):
    state = opened(delivery, 3)
    first, second = pending(state, "alert")[:2]
    state, _ = delivery.prepare_job(state, first["id"], NOW)
    saved = deepcopy(state)
    blocked, payload = delivery.prepare_job(state, second["id"], NOW)
    assert payload is None and blocked == saved


def test_explicit_retry_reuses_scoped_tokens(delivery):
    state, job_id, first_payload = prepared_alert(delivery)
    state = delivery.finish_job(state, job_id, "failed", NOW, error="service_rejected")
    state, retried_payload = delivery.prepare_job(state, job_id, NOW + timedelta(seconds=30))
    assert action(first_payload, "ack") == action(retried_payload, "ack")
    assert action(first_payload, "snooze") == action(retried_payload, "snooze")
    assert len(state["action_tokens"]) == 2


def test_summary_rechecks_acknowledgement_before_sending(delivery):
    state = opened(delivery, 3)
    state = delivery.plan_outbox(state, state, NOW, reconcile=True)
    summary_id = pending(state, "summary")[0]["id"]
    for p in list(state["problems"].values()):
        state = registry.acknowledge(state, p["episode_id"], 1, "owner", NOW)[0]
    state, payload = delivery.prepare_job(state, summary_id, NOW)
    assert payload is None
    assert state["outbox"][summary_id]["status"] == "cancelled"
    assert registry.count(state) == 3


def test_restart_records_uncertainty_and_sends_only_current_summary(delivery):
    state = opened(delivery, 3)
    first = pending(state, "alert")[0]["id"]
    state, _ = delivery.prepare_job(state, first, NOW)
    original = deepcopy(state)
    recovered = delivery.recover_outbox(state, NOW + timedelta(minutes=2))
    assert state == original
    assert recovered["outbox"][first]["status"] == "unknown"
    assert pending(recovered, "alert") == []
    assert len(pending(recovered, "summary")) == 1
    assert len(pending(recovered, "badge")) == 1
    assert registry.count(recovered) == 3


def test_payload_has_scoped_random_actions_without_critical_delivery(delivery):
    state, job_id, payload = prepared_alert(delivery)
    assert payload["data"]["push"]["badge"] == 1
    assert "critical" not in json.dumps(payload)
    assert payload["data"]["url"] == "/dashboard-water-treatment"
    assert state["instance_id"] in payload["data"]["tag"]
    ack = action(payload, "ack")
    snooze = action(payload, "snooze")
    assert len(ack.removeprefix("NIKAS_ACK_")) >= 43
    assert ack != snooze
    assert state["action_tokens"][ack]["receiver"] == RECEIVER
    assert state["action_tokens"][ack]["expires_at"] == (NOW + timedelta(days=7)).isoformat()
    public = json.dumps(state["deliveries"])
    assert ack not in public and snooze not in public and RECEIVER not in public
    state = delivery.finish_job(state, job_id, "failed", NOW, error="contains secret " + ack)
    assert ack not in json.dumps(state["deliveries"])


def test_ack_token_is_idempotent_and_never_resolves(delivery):
    state, _, payload = prepared_alert(delivery)
    token = action(payload, "ack")
    acknowledged, result = delivery.consume_action(state, token, NOW)
    assert result == {"accepted": True, "duplicate": False, "count": 1}
    repeated, result = delivery.consume_action(acknowledged, token, NOW + timedelta(minutes=2))
    assert repeated == acknowledged
    assert result == {"accepted": True, "duplicate": True, "count": 1}
    assert next(iter(acknowledged["problems"].values()))["acknowledgements"]["owner"] == 1


@pytest.mark.parametrize("invalid", ["unknown", "expired", "receiver", "profile", "revision", "resolved"])
def test_old_or_wrongly_scoped_action_is_rejected_without_mutation(delivery, invalid):
    state, _, payload = prepared_alert(delivery)
    token = action(payload, "ack")
    now = NOW
    if invalid == "unknown":
        token += "missing"
    elif invalid == "expired":
        now += timedelta(days=7)
    elif invalid == "receiver":
        state["settings"]["notify_service"] = "notify.mobile_app_another_test_phone"
    elif invalid == "profile":
        state["action_tokens"][token]["profile_id"] = "other"
    elif invalid == "revision":
        state = apply(state, [observation(revision=2)])
    else:
        state = close_main(state)
    saved = deepcopy(state)
    with pytest.raises(ValueError):
        delivery.consume_action(state, token, now)
    assert state == saved


def test_snooze_repeat_does_not_extend_timer_and_expiry_reminds_once(delivery):
    state, job_id, payload = prepared_alert(delivery)
    state = delivery.finish_job(state, job_id, "submitted", NOW)
    token = action(payload, "snooze")
    state, _ = delivery.consume_action(state, token, NOW)
    repeated, result = delivery.consume_action(state, token, NOW + timedelta(minutes=5))
    assert repeated == state and result["duplicate"]
    before_expiry = delivery.plan_outbox(state, state, NOW + timedelta(minutes=59))
    assert pending(before_expiry, "alert") == []
    expired = delivery.plan_outbox(before_expiry, before_expiry, NOW + timedelta(hours=1))
    assert len(pending(expired, "alert")) == 1
    repeated = delivery.plan_outbox(expired, expired, NOW + timedelta(hours=2))
    assert len(pending(repeated, "alert")) == 1
    assert registry.count(repeated) == 1


def test_disabling_cancels_unsent_work_and_never_queues_zero(delivery):
    state = opened(delivery)
    changed = deepcopy(state)
    changed["settings"]["delivery_enabled"] = False
    disabled = delivery.plan_outbox(state, changed, NOW)
    assert pending(disabled) == []
    assert registry.count(disabled) == 1
    assert delivery.next_job(disabled, NOW) is None


def test_changed_receiver_cannot_receive_old_job(delivery):
    state = opened(delivery)
    old = pending(state, "alert")[0]["id"]
    changed = deepcopy(state)
    changed["settings"]["notify_service"] = "notify.mobile_app_another_test_phone"
    result = delivery.plan_outbox(state, changed, NOW)
    assert result["outbox"][old]["status"] == "cancelled"
    assert pending(result, "alert") == []
    assert len(pending(result, "summary")) == 1
    assert all(job["receiver"] == changed["settings"]["notify_service"] for job in pending(result))


def test_unverified_assessment_remains_in_badge_but_not_in_alert(delivery):
    state = opened(delivery)
    changed = apply(state, [observation(state="unknown", quality="unavailable")])
    result = delivery.plan_outbox(state, changed, NOW, reconcile=True)
    assert registry.count(result) == 1
    assert pending(result, "alert") == []
    assert pending(result, "summary") == []
    badge = pending(result, "badge")[0]["id"]
    assert delivery.prepare_job(result, badge, NOW)[1]["data"]["push"]["badge"] == 1


def test_long_unicode_text_fits_push_without_losing_actions(delivery):
    before = initial()
    candidate = apply(before, [observation(title="Ж" * 256, message="💧" * 2000)])
    state = delivery.plan_outbox(before, candidate, NOW)
    job_id = pending(state, "alert")[0]["id"]
    _, payload = delivery.prepare_job(state, job_id, NOW)
    assert len(json.dumps(payload, ensure_ascii=False).encode()) < 3500
    assert len(payload["data"]["actions"]) == 3


def test_public_delivery_history_is_bounded_without_dropping_pending_jobs(delivery):
    state = opened(delivery)
    active_ids = {job["id"] for job in pending(state)}
    state["deliveries"] = [{"id": "old-" + str(i), "kind": "badge", "profile_id": "owner",
                             "episode_id": None, "attempt": 1, "status": "submitted",
                             "created_at": NOW.isoformat(), "updated_at": NOW.isoformat(), "error": None}
                            for i in range(520)]
    result = delivery.plan_outbox(state, state, NOW)
    assert len(result["deliveries"]) <= 500
    assert active_ids <= set(result["outbox"])
