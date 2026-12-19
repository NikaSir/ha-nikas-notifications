"""Pure, copy-on-write registry for evidence-backed NikaS incidents."""
from __future__ import annotations

from copy import deepcopy
from datetime import timedelta
import re
from uuid import uuid4

from .protocol import (
    ContractError, canonical, digest, integer, iso, source_key, stamp, text,
    validate_observation, validate_packet,
)

RESOLUTION_KINDS = {
    "filter_maintenance": "filter_replaced",
    "salt_attention": "salt_checked",
    "update_available": "update_applied",
}
_DELIVERY_KINDS = ("alert", "summary", "badge")
_DELIVERY_STATUSES = ("pending", "submitting", "submitted", "failed", "unknown", "cancelled")
_DELIVERY_RECEIVER = re.compile(r"notify\.mobile_app_[a-z0-9_]+\Z")


def empty_state(instance_id=None):
    return {
        "schema_version": 1,
        "instance_id": instance_id or uuid4().hex,
        "revision": 0,
        "sources": {},
        "problems": {},
        "history": [],
        "evidence_used": {},
        "outbox": {},
        "deliveries": [],
        "action_tokens": {},
        "update_targets": {},
        "settings": {
            "delivery_enabled": False,
            "ha_notifications_enabled": False,
            "badge_owner_confirmed": False,
            "notify_service": "",
            "update_entity_id": "",
            "update_repository": "NikaSir/ha-water-treatment",
        },
    }


def count(state, profile_id="owner"):
    return sum(p["status"] == "open" and profile_id in p["profiles"]
               for p in state["problems"].values())


def _validate_delivery_record(record):
    """Validate fields shared by durable jobs and their public diagnostic rows."""
    if (not isinstance(record, dict) or record.get("kind") not in _DELIVERY_KINDS
            or record.get("status") not in _DELIVERY_STATUSES or record.get("profile_id") != "owner"):
        raise ContractError("invalid stored delivery record")
    text(record.get("id"), "stored delivery id", 128)
    integer(record.get("attempt"), "stored delivery attempt")
    stamp(record.get("created_at"), "stored delivery created_at")
    stamp(record.get("updated_at"), "stored delivery updated_at")
    if record["kind"] == "alert":
        text(record.get("episode_id"), "stored delivery episode_id", 128)
    elif record.get("episode_id") is not None:
        raise ContractError("unexpected stored delivery episode_id")
    if record.get("error") is not None and not isinstance(record["error"], str):
        raise ContractError("invalid stored delivery error")


def _validate_delivery_receiver(value):
    if not isinstance(value, str) or not _DELIVERY_RECEIVER.fullmatch(value):
        raise ContractError("invalid stored delivery receiver")


def _validate_delivery_state(value):
    """Reject damaged records before recovery or queue consumers can use them."""
    for key, job in value["outbox"].items():
        _validate_delivery_record(job)
        if job["id"] != key:
            raise ContractError("stored outbox identity mismatch")
        _validate_delivery_receiver(job.get("receiver"))
        if job["kind"] == "alert":
            integer(job.get("condition_revision"), "stored outbox condition_revision")
        elif job.get("condition_revision") is not None:
            raise ContractError("unexpected stored outbox condition_revision")
        for field in ("next_attempt_at", "reminder_until"):
            if job.get(field) is not None:
                stamp(job[field], "stored outbox " + field)
        if job["status"] == "pending" and job.get("next_attempt_at") is None:
            raise ContractError("pending stored outbox job has no deadline")
        if "badge" in job:
            integer(job["badge"], "stored outbox badge")
    for record in value["deliveries"]:
        _validate_delivery_record(record)
    for token, scope in value["action_tokens"].items():
        text(token, "stored action token", 128)
        if (not isinstance(scope, dict) or scope.get("operation") not in ("acknowledge", "snooze")
                or scope.get("profile_id") != "owner"):
            raise ContractError("invalid stored action scope")
        prefix = "NIKAS_ACK_" if scope["operation"] == "acknowledge" else "NIKAS_SNOOZE_"
        if not token.startswith(prefix) or len(token) == len(prefix):
            raise ContractError("stored action operation mismatch")
        _validate_delivery_receiver(scope.get("receiver"))
        text(scope.get("episode_id"), "stored action episode_id", 128)
        text(scope.get("job_id"), "stored action job_id", 128)
        integer(scope.get("condition_revision"), "stored action condition_revision")
        stamp(scope.get("created_at"), "stored action created_at")
        stamp(scope.get("expires_at"), "stored action expires_at")
        if scope.get("used_at") is not None:
            stamp(scope["used_at"], "stored action used_at")


def validate_state(value):
    if not isinstance(value, dict) or type(value.get("schema_version")) is not int or value["schema_version"] != 1:
        raise ContractError("unsupported stored registry")
    text(value.get("instance_id"), "stored instance_id", 128)
    integer(value.get("revision"), "stored revision")
    for key in ("sources", "problems", "evidence_used", "outbox", "action_tokens", "settings", "update_targets"):
        if not isinstance(value.get(key), dict):
            raise ContractError(f"invalid stored {key}")
    for key in ("history", "deliveries"):
        if not isinstance(value.get(key), list):
            raise ContractError(f"invalid stored {key}")
    for p in list(value["problems"].values()) + value["history"]:
        if (not isinstance(p, dict) or p.get("status") not in {"open", "resolved"}
                or p.get("profiles") != ["owner"]):
            raise ContractError("invalid stored problem")
        text(p.get("episode_id"), "stored episode_id", 128)
        text(p.get("id"), "stored problem id", 128)
        integer(p.get("generation"), "stored generation", 1)
        integer(p.get("condition_revision"), "stored condition_revision")
        if source_key(p.get("source")) not in value["sources"]:
            raise ContractError("unknown stored problem source")
        stamp(p.get("opened_at"), "stored opened_at")
        stamp(p.get("updated_at"), "stored updated_at")
        validate_observation({**p, "state": p.get("assessment")})
        if not isinstance(p.get("acknowledgements"), dict) or not isinstance(p.get("snoozes"), dict):
            raise ContractError("invalid stored awareness")
        for profile, revision in p["acknowledgements"].items():
            if profile != "owner":
                raise ContractError("invalid stored profile")
            integer(revision, "stored acknowledgement revision")
        for profile, snoozed in p["snoozes"].items():
            if profile != "owner" or not isinstance(snoozed, dict):
                raise ContractError("invalid stored snooze")
            stamp(snoozed.get("until"), "stored snooze expiry")
            integer(snoozed.get("condition_revision"), "stored snooze revision")
        if p["status"] == "resolved":
            proof = p.get("resolution")
            if (not isinstance(proof, dict) or proof.get("kind") != RESOLUTION_KINDS.get(p["condition_key"])
                    or proof.get("subject_id") != p["object_key"]
                    or value["evidence_used"].get(canonical([p["source"], proof.get("evidence_id")])) != p["episode_id"]):
                raise ContractError("stored resolution has no matching evidence")
            stamp(p.get("resolved_at"), "stored resolved_at")
    for key, p in value["problems"].items():
        if p["id"] != key or _problem_key(value, p["source"], p) != key:
            raise ContractError("stored problem identity mismatch")
    for key, s in value["sources"].items():
        if not isinstance(s, dict):
            raise ContractError("invalid stored source")
        if source_key(s.get("source")) != key:
            raise ContractError("stored source identity mismatch")
        text(s.get("session"), "stored source session", 128)
        integer(s.get("revision"), "stored source revision", -1)
        integer(s.get("lifecycle_cursor"), "stored lifecycle_cursor")
        if (not isinstance(s.get("lifecycle_digests"), dict)
                or not isinstance(s.get("transition_ids"), dict)
                or not isinstance(s.get("retired_sessions"), list)
                or len(s["lifecycle_digests"]) != s["lifecycle_cursor"]
                or len(s["transition_ids"]) != s["lifecycle_cursor"]):
            raise ContractError("invalid stored lifecycle history")
        for session in s["retired_sessions"]:
            text(session, "retired source session", 128)
        if (replay := s.get("replay")) is not None:
            if not isinstance(replay, dict):
                raise ContractError("invalid stored replay")
            integer(replay.get("cursor"), "stored replay cursor")
            validate_packet({"schema_version": 1, "source": s["source"],
                "source_session": s["session"], "revision": 0,
                "catalog_version": replay.get("catalog_version"), "complete": False,
                "observations": [], "transitions": replay.get("transitions")})
            expected = list(range(s["lifecycle_cursor"] + 1, replay["cursor"] + 1))
            if [t["lifecycle_seq"] for t in replay["transitions"]] != expected:
                raise ContractError("invalid stored replay sequence")
    settings = value["settings"]
    for key in ("delivery_enabled", "ha_notifications_enabled", "badge_owner_confirmed"):
        if type(settings.get(key)) is not bool:
            raise ContractError("invalid stored delivery settings")
    for key in ("notify_service", "update_entity_id", "update_repository"):
        if not isinstance(settings.get(key), str):
            raise ContractError("invalid stored receiver settings")
    _validate_delivery_state(value)
    canonical(value)
    return value


def register_source(state, source, session, now, runtime=None):
    key = source_key(source)
    text(session, "source_session", 128)
    value = deepcopy(state)
    current = value["sources"].get(key)
    if current is None:
        current = {
            "source": deepcopy(source), "session": session, "retired_sessions": [],
            "revision": -1, "packet_digest": None, "lifecycle_cursor": 0,
            "lifecycle_digests": {}, "transition_ids": {},
        }
        value["sources"][key] = current
    elif current["session"] != session:
        if session in current["retired_sessions"]:
            raise ContractError("retired source session")
        current["retired_sessions"].append(current["session"])
        current.update(session=session, revision=-1, packet_digest=None)
    current["registered_at"] = iso(now)
    if runtime is not None:
        if not isinstance(runtime, dict):
            raise ContractError("invalid runtime attestation")
        canonical(runtime)
        current["runtime"] = deepcopy(runtime)
    value["revision"] += 1
    return value, {"accepted": True, "lifecycle_cursor": _cursor(current)}


def _cursor(source):
    return source["replay"]["cursor"] if source.get("replay") else source["lifecycle_cursor"]


def _stage_replay(source, packet):
    """Acknowledge durable batches without publishing intermediate historical states."""
    staged = deepcopy(source.get("replay") or {"cursor": source["lifecycle_cursor"],
        "transitions": [], "catalog_version": packet["catalog_version"]})
    if staged["catalog_version"] != packet["catalog_version"]:
        raise ContractError("catalog changed within replay")
    ids = set(source["transition_ids"]) | {t["transition_id"] for t in staged["transitions"]}
    for transition in packet.get("transitions", []):
        seq = transition["lifecycle_seq"]
        if seq <= source["lifecycle_cursor"]:
            if source["lifecycle_digests"].get(str(seq)) != digest(transition):
                raise ContractError("conflicting lifecycle replay")
            continue
        if seq <= staged["cursor"]:
            if digest(staged["transitions"][seq - source["lifecycle_cursor"] - 1]) != digest(transition):
                raise ContractError("conflicting staged lifecycle replay")
            continue
        if seq != staged["cursor"] + 1:
            raise ContractError("lifecycle sequence gap")
        if transition["transition_id"] in ids:
            raise ContractError("duplicate lifecycle transition_id")
        ids.add(transition["transition_id"])
        staged["transitions"].append(deepcopy(transition))
        staged["cursor"] = seq
    if len(staged["transitions"]) > 4096:
        raise ContractError("staged lifecycle capacity exceeded")
    return staged


def _problem_key(state, source, obs):
    return digest([state["instance_id"], source, obs["object_key"], obs["condition_key"]])


def _observe(value, source, obs, now):
    key = _problem_key(value, source, obs)
    p = value["problems"].get(key)
    assessment = obs["state"]
    quality = obs["quality"]
    if obs.get("valid_until") is not None and stamp(obs["valid_until"]) <= now:
        quality = "stale"
    verified = quality == "verified"
    if assessment == "active" and verified and (p is None or p["status"] == "resolved"):
        generation = 1 if p is None else p["generation"] + 1
        p = {
            "id": key, "source": deepcopy(source), "object_key": obs["object_key"],
            "condition_key": obs["condition_key"], "episode_id": uuid4().hex,
            "generation": generation, "status": "open", "profiles": ["owner"],
            "opened_at": iso(now), "acknowledgements": {}, "snoozes": {},
        }
        value["problems"][key] = p
    if p is None or p["status"] == "resolved":
        return
    if obs["condition_revision"] < p.get("condition_revision", 0):
        raise ContractError("stale condition revision")
    p.update(
        assessment=assessment, quality=quality, severity=obs["severity"],
        category=obs["category"], title=obs["title"], message=obs["message"],
        facts=deepcopy(obs["facts"]), url=obs["url"],
        condition_revision=obs["condition_revision"],
        observed_at=obs["observed_at"], valid_until=obs.get("valid_until"),
        updated_at=iso(now),
    )
    resolution = obs.get("resolution")
    if assessment != "inactive" or not verified or resolution is None:
        return
    expected = RESOLUTION_KINDS.get(obs["condition_key"])
    if resolution["kind"] != expected or resolution["subject_id"] != obs["object_key"]:
        raise ContractError("resolution does not match condition")
    evidence_key = canonical([source, resolution["evidence_id"]])
    already = value["evidence_used"].get(evidence_key)
    if already is not None and already != p["episode_id"]:
        raise ContractError("evidence already used for another episode")
    value["evidence_used"][evidence_key] = p["episode_id"]
    p.update(status="resolved", resolved_at=iso(now), resolution=deepcopy(resolution))
    value["history"].append(deepcopy(p))
    value["history"] = value["history"][-500:]


def apply_packet(state, packet, now):
    validate_packet(packet)
    key = source_key(packet["source"])
    existing = state["sources"].get(key)
    if existing is None or existing["session"] != packet["source_session"]:
        raise ContractError("unregistered source session")
    packet_digest = digest(packet)
    if packet["revision"] < existing["revision"]:
        raise ContractError("stale revision")
    if packet["revision"] == existing["revision"]:
        if packet_digest != existing["packet_digest"]:
            raise ContractError("conflicting revision")
        return deepcopy(state), {
            "accepted": True, "duplicate": True,
            "lifecycle_cursor": _cursor(existing), "count": count(state),
            "reconciling": bool(existing.get("replay")),
        }
    value = deepcopy(state)
    source = value["sources"][key]
    reconciled = bool(source.get("replay"))
    if source.get("replay") and not packet.get("replay"):
        raise ContractError("source has unfinished lifecycle replay")
    if packet.get("replay"):
        staged = _stage_replay(source, packet)
        if not packet["complete"]:
            if packet["observations"]:
                raise ContractError("partial replay cannot publish final observations")
            source.update(replay=staged, revision=packet["revision"], packet_digest=packet_digest,
                          last_seen=iso(now), complete=False)
            value["revision"] += 1
            return value, {"accepted": True, "duplicate": False, "reconciling": True,
                           "lifecycle_cursor": staged["cursor"], "count": count(value)}
        packet = {**packet, "transitions": staged["transitions"]}
        source.pop("replay", None)
    before = {(p["episode_id"], p["condition_revision"]) for p in value["problems"].values()
              if p["status"] == "open"}
    for transition in packet.get("transitions", []):
        seq = transition["lifecycle_seq"]
        tdigest = digest(transition)
        if seq <= source["lifecycle_cursor"]:
            if source["lifecycle_digests"].get(str(seq)) != tdigest:
                raise ContractError("conflicting lifecycle replay")
            continue
        if seq != source["lifecycle_cursor"] + 1:
            raise ContractError("lifecycle sequence gap")
        tid = transition["transition_id"]
        if tid in source["transition_ids"]:
            raise ContractError("duplicate lifecycle transition_id")
        _observe(value, packet["source"], transition["observation"], now)
        source["lifecycle_cursor"] = seq
        source["lifecycle_digests"][str(seq)] = tdigest
        source["transition_ids"][tid] = seq
    present = set()
    for obs in packet["observations"]:
        present.add((obs["object_key"], obs["condition_key"]))
        _observe(value, packet["source"], obs, now)
    if packet["complete"]:
        for p in value["problems"].values():
            if (p["status"] == "open" and p["source"] == packet["source"]
                    and (p["object_key"], p["condition_key"]) not in present):
                p.update(assessment="unknown", quality="unavailable",
                         message="Источник не подтвердил состояние правила", updated_at=iso(now))
    source.update(
        revision=packet["revision"], packet_digest=packet_digest,
        catalog_version=packet["catalog_version"], last_seen=iso(now),
        complete=packet["complete"],
    )
    value["revision"] += 1
    changed = [
        p["episode_id"] for p in value["problems"].values()
        if p["status"] == "open" and p["quality"] == "verified"
        and p["assessment"] == "active"
        and (p["episode_id"], p["condition_revision"]) not in before
    ]
    return value, {
        "accepted": True, "duplicate": False,
        "lifecycle_cursor": source["lifecycle_cursor"],
        "count": count(value), "changed_episodes": changed, "reconciled": reconciled,
    }


def _current_episode(state, episode_id, revision, profile_id):
    if profile_id != "owner":
        raise ContractError("unknown profile")
    integer(revision, "condition_revision")
    for p in state["problems"].values():
        if p["status"] == "open" and p["episode_id"] == episode_id:
            if revision != p["condition_revision"]:
                raise ContractError("stale episode revision")
            return p
    raise ContractError("unknown or resolved episode")


def acknowledge(state, episode_id, revision, profile_id, now):
    value = deepcopy(state)
    p = _current_episode(value, episode_id, revision, profile_id)
    p["acknowledgements"][profile_id] = revision
    p["acknowledged_at"] = iso(now)
    value["revision"] += 1
    return value, {"accepted": True, "count": count(value)}


def snooze(state, episode_id, revision, profile_id, minutes, now):
    integer(minutes, "minutes", 1)
    if minutes > 1440:
        raise ContractError("minutes exceeds 1440")
    value = deepcopy(state)
    p = _current_episode(value, episode_id, revision, profile_id)
    p["snoozes"][profile_id] = {
        "until": iso(now + timedelta(minutes=minutes)), "condition_revision": revision,
    }
    value["revision"] += 1
    return value, {"accepted": True, "count": count(value)}


def public_problems(state, now, profile_id="owner"):
    result = []
    for p in state["problems"].values():
        if p["status"] != "open" or profile_id not in p["profiles"]:
            continue
        public = deepcopy(p)
        if public.get("valid_until") and stamp(public["valid_until"]) <= now:
            public["quality"] = "stale"
        public["acknowledged"] = p["acknowledgements"].get(profile_id) == p["condition_revision"]
        snoozed = p["snoozes"].get(profile_id)
        public["snoozed_until"] = (
            snoozed["until"] if snoozed and snoozed["condition_revision"] == p["condition_revision"]
            and stamp(snoozed["until"]) > now else None
        )
        public.pop("acknowledgements", None)
        public.pop("snoozes", None)
        result.append(public)
    return sorted(result, key=lambda p: p["opened_at"], reverse=True)
