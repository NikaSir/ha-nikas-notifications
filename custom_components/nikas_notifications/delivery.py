"""Pure, durable outbox policy. A submitted request is not observed delivery.

The caller saves every returned mutation before executing its effects. In
particular, save ``prepare_job`` before calling notify, then save ``finish_job``.
Only one job per receiver may be submitting. ``plan_outbox`` is part of its
caller's domain transaction and preserves candidate.revision; timer-only plans
must receive a new revision from the caller when they change state.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
import re
import secrets
from uuid import uuid4

from .protocol import ContractError, iso, stamp
from .registry import acknowledge, count, snooze

PROFILE = "owner"
PANEL_URL = "/dashboard-nikas-notifications"
RETRY_SECONDS = (30, 120, 600)
MAX_HISTORY = 500
MAX_TERMINAL_JOBS = 128
MAX_ACTIVE_JOBS = 1024
MAX_TOKENS = 2048
TOKEN_LIFETIME = timedelta(days=7)
PUBLIC_FIELDS = (
    "id", "kind", "profile_id", "episode_id", "attempt", "status",
    "created_at", "updated_at", "error",
)
_SERVICE = re.compile(r"notify\.mobile_app_[a-z0-9_]+\Z")
_ERROR_CODES = {
    "service_not_found", "service_error", "service_rejected", "submission_timeout", "submission_interrupted",
    "storage_unavailable", "submission_failed", "submission_unknown",
}


def _receiver(state):
    value = state["settings"].get("notify_service", "")
    return value if isinstance(value, str) and _SERVICE.fullmatch(value) else None


def _enabled(state):
    return (state["settings"].get("delivery_enabled") is True
            and state["settings"].get("badge_owner_confirmed") is True
            and _receiver(state) is not None)


def _queued(job):
    return (job["status"] == "pending"
            or job["status"] == "failed" and job.get("next_attempt_at") is not None
            or job["status"] == "unknown" and job["kind"] == "badge"
            and job.get("next_attempt_at") is not None)


def _episode(state, episode_id):
    return next((p for p in state["problems"].values()
                 if p["episode_id"] == episode_id and p["status"] == "open"
                 and PROFILE in p["profiles"]), None)


def _ineligible(p, now):
    if p is None:
        return "resolved"
    if p["assessment"] != "active" or p["quality"] != "verified":
        return "unverified"
    if p.get("valid_until") is not None and stamp(p["valid_until"]) <= now:
        return "stale"
    if p["acknowledgements"].get(PROFILE) == p["condition_revision"]:
        return "acknowledged"
    deferred = p["snoozes"].get(PROFILE)
    if (deferred and deferred["condition_revision"] == p["condition_revision"]
            and stamp(deferred["until"]) > now):
        return "snoozed"
    return None


def _eligible(state, now):
    return [p for p in state["problems"].values()
            if p["status"] == "open" and PROFILE in p["profiles"]
            and _ineligible(p, now) is None]


def _record(state, job):
    """One public diagnostic record per logical job; keep only safe fields."""
    record = {key: job.get(key) for key in PUBLIC_FIELDS}
    state["deliveries"] = [current for current in state["deliveries"]
                           if current["id"] != job["id"]]
    state["deliveries"].append(record)
    state["deliveries"] = state["deliveries"][-MAX_HISTORY:]


def _cancel(state, job, reason, now):
    job.update(status="cancelled", next_attempt_at=None, error=reason, updated_at=iso(now))
    _record(state, job)


def _prune(state, now):
    """Bound terminal diagnostics; pending work is never silently evicted."""
    state["deliveries"] = state["deliveries"][-MAX_HISTORY:]
    terminal = sorted((job for job in state["outbox"].values()
                       if not _queued(job) and job["status"] != "submitting"),
                      key=lambda job: job["updated_at"])
    for job in terminal[:-MAX_TERMINAL_JOBS]:
        del state["outbox"][job["id"]]
    for token, scope in list(state["action_tokens"].items()):
        p = _episode(state, scope["episode_id"])
        if (stamp(scope["expires_at"]) <= now or p is None
                or scope["condition_revision"] != p["condition_revision"]
                or scope["receiver"] != _receiver(state)):
            del state["action_tokens"][token]


def _enqueue(state, kind, now, *, problem=None, reminder_until=None):
    receiver = _receiver(state)
    for job in state["outbox"].values():
        if job["receiver"] != receiver or job["kind"] != kind:
            continue
        if kind in {"summary", "badge"} and _queued(job):
            return job
        if (problem is not None and job["episode_id"] == problem["episode_id"]
                and job["condition_revision"] == problem["condition_revision"]
                and job.get("reminder_until") == reminder_until):
            return job
    if sum(_queued(job) or job["status"] == "submitting"
           for job in state["outbox"].values()) >= MAX_ACTIVE_JOBS:
        raise ContractError("outbox capacity exhausted; queued work retained")
    job = {
        "id": uuid4().hex, "kind": kind, "profile_id": PROFILE, "receiver": receiver,
        "episode_id": problem["episode_id"] if problem else None,
        "condition_revision": problem["condition_revision"] if problem else None,
        "reminder_until": reminder_until, "status": "pending", "attempt": 0,
        "created_at": iso(now), "updated_at": iso(now), "next_attempt_at": iso(now),
        "error": None,
    }
    state["outbox"][job["id"]] = job
    _record(state, job)
    return job


def _check_job(state, job, now):
    if not _enabled(state):
        return "sender_disabled"
    if job["receiver"] != _receiver(state) or job["profile_id"] != PROFILE:
        return "receiver_changed"
    if job["kind"] == "alert":
        p = _episode(state, job["episode_id"])
        if p is not None and p["condition_revision"] != job["condition_revision"]:
            return "superseded"
        return _ineligible(p, now)
    if job["kind"] == "summary" and not _eligible(state, now):
        return "empty_summary"
    if job["kind"] not in {"alert", "summary", "badge"}:
        raise ContractError("invalid outbox kind")
    return None


def _mark_expired_reminder(p, now):
    deferred = p["snoozes"].get(PROFILE)
    if (deferred and deferred["condition_revision"] == p["condition_revision"]
            and stamp(deferred["until"]) <= now):
        deferred["reminded_until"] = deferred["until"]


def plan_outbox(previous, candidate, now, *, reconcile=False):
    """Add effects to the same transaction; unchanged ticks never repeat alerts.

    Use reconcile for the first completed source sync after startup. Enabling
    delivery and changing its receiver also coalesce into one current summary.
    A snooze expiry gets one reminder per saved expiry, not a repeating alarm.
    """
    iso(now)
    value = deepcopy(candidate)
    _prune(value, now)
    for job in list(value["outbox"].values()):
        if _queued(job) and (reason := _check_job(value, job, now)):
            _cancel(value, job, reason, now)
    if not _enabled(value):
        return value

    initial = (reconcile or not _enabled(previous)
               or _receiver(previous) != _receiver(value))
    if initial:
        for job in value["outbox"].values():
            if job["kind"] == "alert" and _queued(job):
                _cancel(value, job, "reconciled_summary", now)
        eligible = _eligible(value, now)
        if eligible:
            _enqueue(value, "summary", now)
            for p in eligible:
                _mark_expired_reminder(p, now)
        _enqueue(value, "badge", now)
    else:
        for p in _eligible(value, now):
            old = _episode(previous, p["episode_id"])
            if old is None or old["condition_revision"] != p["condition_revision"]:
                _enqueue(value, "alert", now, problem=p)
            deferred = p["snoozes"].get(PROFILE)
            if (deferred and deferred["condition_revision"] == p["condition_revision"]
                    and stamp(deferred["until"]) <= now
                    and deferred.get("reminded_until") != deferred["until"]):
                _enqueue(value, "alert", now, problem=p, reminder_until=deferred["until"])
                _mark_expired_reminder(p, now)
        if count(previous) != count(value):
            _enqueue(value, "badge", now)
    _prune(value, now)
    return value


def recover_outbox(state, now):
    """A crash cannot tell whether an in-flight request reached the phone."""
    value = deepcopy(state)
    for job in value["outbox"].values():
        if job["status"] == "submitting":
            job.update(status="unknown", next_attempt_at=None,
                       updated_at=iso(now), error="submission_interrupted")
            _record(value, job)
    value = plan_outbox(state, value, now, reconcile=True)
    if value != state:
        value["revision"] = state["revision"] + 1
    return value


def next_job(state, now):
    """Select due work without mutating it; preparation rechecks eligibility."""
    iso(now)
    if not _enabled(state):
        return None
    receiver = _receiver(state)
    if any(job["status"] == "submitting" and job["receiver"] == receiver
           for job in state["outbox"].values()):
        return None
    due = [job for job in state["outbox"].values()
           if _queued(job) and stamp(job["next_attempt_at"]) <= now]
    if not due:
        return None
    return min(due, key=lambda job: (job["kind"] == "badge", job["created_at"], job["id"]))["id"]


def _truncate(value, maximum):
    encoded = value.encode("utf-8")
    if len(encoded) <= maximum:
        return value
    return encoded[:maximum - 3].decode("utf-8", errors="ignore") + "…"


def _url(value):
    if (isinstance(value, str) and value.startswith("/") and not value.startswith("//")
            and "\\" not in value and len(value.encode()) <= 512
            and not any(ord(char) < 32 or ord(char) == 127 for char in value)):
        return value
    return PANEL_URL


def _issue_action(state, job, operation, now):
    for token, scope in state["action_tokens"].items():
        if (scope.get("job_id") == job["id"] and scope["operation"] == operation
                and stamp(scope["expires_at"]) > now):
            return token
    if len(state["action_tokens"]) >= MAX_TOKENS:
        raise ContractError("action token capacity exhausted")
    prefix = "NIKAS_ACK_" if operation == "acknowledge" else "NIKAS_SNOOZE_"
    token = prefix + secrets.token_urlsafe(32)
    while token in state["action_tokens"]:
        token = prefix + secrets.token_urlsafe(32)
    state["action_tokens"][token] = {
        "operation": operation, "profile_id": PROFILE, "receiver": job["receiver"],
        "episode_id": job["episode_id"], "condition_revision": job["condition_revision"],
        "job_id": job["id"], "created_at": iso(now),
        "expires_at": iso(now + TOKEN_LIFETIME), "used_at": None,
    }
    return token


def prepare_job(state, job_id, now):
    """Return payload only alongside a durable 'submitting' candidate.

    The caller MUST verify its save before submitting the returned service_data.
    No in-memory return value constitutes authorization to skip that save.
    """
    iso(now)
    value = deepcopy(state)
    job = value["outbox"].get(job_id)
    if job is None:
        raise ContractError("unknown outbox job")
    if not _queued(job) or stamp(job["next_attempt_at"]) > now:
        return value, None
    if reason := _check_job(value, job, now):
        _cancel(value, job, reason, now)
        value["revision"] += 1
        return value, None
    if any(other["status"] == "submitting" and other["receiver"] == job["receiver"]
           for other in value["outbox"].values()):
        return value, None
    _prune(value, now)
    badge = count(value)
    if job["kind"] == "badge":
        payload = {"message": "delete_alert", "data": {"push": {"badge": badge}}}
    else:
        namespace = "nikas_" + value["instance_id"]
        details = {"push": {"badge": badge}, "group": namespace, "url": PANEL_URL}
        if job["kind"] == "summary":
            titles = [p["title"] for p in _eligible(value, now)[:3]]
            payload = {"title": "Уведомления NikaS", "message": _truncate(
                f"Нерешённых событий: {badge}. " + "; ".join(titles), 1200), "data": details}
            details["tag"] = namespace + "_summary"
        else:
            p = _episode(value, job["episode_id"])
            url = _url(p["url"])
            details.update(url=url, tag=namespace + "_" + p["episode_id"])
            details["actions"] = [
                {"action": _issue_action(value, job, "acknowledge", now), "title": "Ознакомлен"},
                {"action": _issue_action(value, job, "snooze", now), "title": "Отложить на час"},
                {"action": "URI", "title": "Открыть", "uri": url},
            ]
            payload = {"title": _truncate(p["title"], 160),
                       "message": _truncate(p["message"] or p["title"], 1200), "data": details}
    job.update(status="submitting", attempt=job["attempt"] + 1,
               updated_at=iso(now), next_attempt_at=None, error=None, badge=badge)
    _record(value, job)
    value["revision"] += 1
    return value, payload


def finish_job(state, job_id, status, now, error=None):
    """Only explicit failure retries alerts; ambiguous badge retries are safe."""
    iso(now)
    if status not in {"submitted", "failed", "unknown"}:
        raise ContractError("invalid submission result")
    value = deepcopy(state)
    job = value["outbox"].get(job_id)
    if job is None:
        raise ContractError("unknown outbox job")
    if job["status"] != "submitting":
        if job["status"] == status:
            return value
        raise ContractError("job is not submitting")
    safe_error = (error if isinstance(error, str) and error in _ERROR_CODES else
                  "submission_unknown" if status == "unknown" else "submission_failed")
    job.update(status=status, updated_at=iso(now), next_attempt_at=None,
               error=None if status == "submitted" else safe_error)
    if ((status == "failed" or status == "unknown" and job["kind"] == "badge")
            and job["attempt"] <= len(RETRY_SECONDS)):
        job["next_attempt_at"] = iso(now + timedelta(seconds=RETRY_SECONDS[job["attempt"] - 1]))
    _record(value, job)
    if status == "unknown" and job["kind"] != "badge" and _enabled(value):
        _enqueue(value, "badge", now)
    _prune(value, now)
    value["revision"] += 1
    return value


def consume_action(state, action_token, now):
    """Scope every button to receiver + current episode/revision + expiry."""
    iso(now)
    if not isinstance(action_token, str) or len(action_token) > 128:
        raise ContractError("invalid notification action")
    scope = state["action_tokens"].get(action_token)
    if scope is None:
        raise ContractError("unknown notification action")
    if (scope["profile_id"] != PROFILE or scope["receiver"] != _receiver(state)
            or scope["operation"] not in {"acknowledge", "snooze"}):
        raise ContractError("notification action scope mismatch")
    if stamp(scope["created_at"]) > now or stamp(scope["expires_at"]) <= now:
        raise ContractError("expired notification action")
    p = _episode(state, scope["episode_id"])
    if p is None or scope["condition_revision"] != p["condition_revision"]:
        raise ContractError("stale notification episode")
    if scope.get("used_at") is not None:
        return deepcopy(state), {"accepted": True, "duplicate": True, "count": count(state)}
    args = (state, scope["episode_id"], scope["condition_revision"], PROFILE)
    if scope["operation"] == "acknowledge":
        value, _ = acknowledge(*args, now)
    else:
        value, _ = snooze(*args, 60, now)
    value["action_tokens"][action_token]["used_at"] = iso(now)
    return value, {"accepted": True, "duplicate": False, "count": count(value)}
