"""Strict JSON wire validation without Home Assistant or transport dependencies."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import re


class ContractError(ValueError):
    """A rejected packet never changes the durable incident ledger."""


def text(value, name, maximum=256):
    if not isinstance(value, str) or not value or len(value) > maximum:
        raise ContractError(f"invalid {name}")
    return value


def integer(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ContractError(f"invalid {name}")
    return value


def stamp(value, name="timestamp"):
    if not isinstance(value, str):
        raise ContractError(f"invalid {name}")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as err:
        raise ContractError(f"invalid {name}") from err
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ContractError(f"naive {name}")
    return parsed


def iso(now):
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ContractError("aware now required")
    return now.astimezone(timezone.utc).isoformat()


def canonical(value):
    try:
        result = json.dumps(value, ensure_ascii=False, sort_keys=True,
                            separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, RecursionError) as err:
        raise ContractError("invalid JSON value") from err
    if len(result.encode()) > 2_000_000:
        raise ContractError("packet too large")
    return result


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def source_key(source):
    if not isinstance(source, dict) or set(source) != {"domain", "instance_id"}:
        raise ContractError("invalid source")
    domain = text(source["domain"], "source domain", 64)
    if not re.fullmatch(r"[a-z][a-z0-9_]*", domain):
        raise ContractError("invalid source domain")
    text(source["instance_id"], "source instance", 128)
    return canonical(source)


def validate_observation(obs):
    if not isinstance(obs, dict):
        raise ContractError("invalid observation")
    for name in ("object_key", "condition_key"):
        text(obs.get(name), name, 128)
    allowed = {
        "state": {"active", "inactive", "unknown"},
        "quality": {"verified", "stale", "unavailable", "invalid"},
        "category": {"maintenance", "update"},
        "severity": {"info", "warning", "urgent", "critical"},
    }
    for name, values in allowed.items():
        if obs.get(name) not in values:
            raise ContractError(f"invalid {name}")
    text(obs.get("title"), "title", 256)
    if not isinstance(obs.get("message"), str) or len(obs["message"]) > 2000:
        raise ContractError("invalid message")
    if not isinstance(obs.get("facts"), dict):
        raise ContractError("invalid facts")
    canonical(obs["facts"])
    integer(obs.get("condition_revision"), "condition_revision")
    stamp(obs.get("observed_at"), "observed_at")
    if obs.get("valid_until") is not None:
        stamp(obs["valid_until"], "valid_until")
    url = text(obs.get("url"), "url", 512)
    if not url.startswith("/") or url.startswith("//") or "\\" in url or "\n" in url:
        raise ContractError("invalid local url")
    if (resolution := obs.get("resolution")) is not None:
        if not isinstance(resolution, dict):
            raise ContractError("invalid resolution")
        if resolution.get("kind") not in {"filter_replaced", "salt_checked", "update_applied"}:
            raise ContractError("invalid resolution kind")
        text(resolution.get("evidence_id"), "evidence_id", 256)
        text(resolution.get("subject_id"), "subject_id", 128)
        integer(resolution.get("source_revision"), "source_revision")
        stamp(resolution.get("evaluated_at"), "evaluated_at")
        if not isinstance(resolution.get("details"), dict):
            raise ContractError("invalid resolution details")
    canonical(obs)


def validate_packet(packet):
    if (not isinstance(packet, dict) or type(packet.get("schema_version")) is not int
            or packet["schema_version"] != 1):
        raise ContractError("unsupported schema_version")
    source_key(packet.get("source"))
    text(packet.get("source_session"), "source_session", 128)
    integer(packet.get("revision"), "revision")
    integer(packet.get("catalog_version"), "catalog_version", 1)
    if type(packet.get("complete")) is not bool:
        raise ContractError("invalid complete")
    if "replay" in packet and type(packet["replay"]) is not bool:
        raise ContractError("invalid replay")
    observations = packet.get("observations")
    transitions = packet.get("transitions", [])
    if not isinstance(observations, list) or len(observations) > 256:
        raise ContractError("invalid observations")
    if not isinstance(transitions, list) or len(transitions) > 4096:
        raise ContractError("invalid transitions")
    seen = set()
    for obs in observations:
        validate_observation(obs)
        key = (obs["object_key"], obs["condition_key"])
        if key in seen:
            raise ContractError("duplicate observation")
        seen.add(key)
    sequence = -1
    for transition in transitions:
        if not isinstance(transition, dict):
            raise ContractError("invalid lifecycle transition")
        text(transition.get("transition_id"), "transition_id", 256)
        current = integer(transition.get("lifecycle_seq"), "lifecycle_seq", 1)
        if current <= sequence:
            raise ContractError("unordered lifecycle")
        sequence = current
        validate_observation(transition.get("observation"))
    canonical(packet)
