"""Conservative update evidence and bounded public build-manifest lookup.

The caller supplies only a live producer registration whose load_generation
matches the current source session. Persisted runtime records alone are not
evidence of code running in the current Home Assistant process.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Mapping
from copy import deepcopy
import json
import re
from time import monotonic
from urllib.parse import quote

from aiohttp import ClientError, ClientTimeout
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .protocol import ContractError, digest, integer, iso, stamp, text


_HEX_DIGEST = re.compile(r"[0-9a-f]{64}")
_VERSION_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
_UNKNOWN_VERSIONS = {"unknown", "unavailable", "none", "null"}
_MAX_MANIFEST_BYTES = 1_048_576
_SUCCESS_CACHE_SECONDS = 300
_FAILURE_RETRY_SECONDS = 60
_MAX_CACHE_ENTRIES = 64
_MESSAGES = {
    "update_available": "Доступно обновление. Применение новой сборки ещё не подтверждено.",
    "no_observed_target": "Центр ещё не наблюдал подтверждённого предложения обновления.",
    "source_unavailable": "Источник обновления недоступен. Состояние прежней задачи сохранено.",
    "versions_unknown": "Источник не сообщил обе версии. Устранение не подтверждено.",
    "target_changed_without_offer": "Предложенная версия изменилась или отозвана. Прежняя задача сохранена.",
    "offer_hidden": "Предложение скрыто или пропущено. Применение сборки не подтверждено.",
    "update_in_progress": "Завершение обновления ещё не подтверждено источником.",
    "manifest_unavailable": "Не удалось подтвердить состав сборки именно для предложенной версии.",
    "entry_not_loaded": "Интеграция с новой сборкой пока не загружена.",
    "runtime_unavailable": "Версия в файлах совпала, но текущая загруженная сборка ещё не подтверждена.",
    "runtime_invalid": "Данные о загруженной сборке неполны или не прошли проверку.",
    "runtime_other_process": "Подтверждение сборки относится к другому запуску Home Assistant.",
    "runtime_mismatch": "Загруженная сборка не совпадает с предложенной версией.",
    "update_applied": "Точная сборка предложенной версии загружена и проверена.",
}


def _version(value):
    if (not isinstance(value, str) or not _VERSION_REF.fullmatch(value)
            or value.lower() in _UNKNOWN_VERSIONS):
        return None
    return value


def validate_manifest(value):
    """Validate the producer's deterministic, self-consistent build manifest."""
    if (not isinstance(value, dict) or type(value.get("schema_version")) is not int
            or value["schema_version"] != 1):
        raise ContractError("unsupported build manifest")
    version = _version(value.get("version"))
    fingerprint = value.get("fingerprint")
    files = value.get("files")
    if version is None or not isinstance(fingerprint, str) or not _HEX_DIGEST.fullmatch(fingerprint):
        raise ContractError("invalid build identity")
    if (not isinstance(files, dict) or not 2 <= len(files) <= 4096
            or not {"__init__.py", "manifest.json"}.issubset(files)):
        raise ContractError("invalid build files")
    for name, checksum in files.items():
        if (not isinstance(name, str) or not name or len(name) > 512
                or "\\" in name or any(ord(char) < 32 for char in name)
                or any(part in {"", ".", ".."} for part in name.split("/"))
                or name in {"notification_build.json", "_notification_build.py"}
                or not isinstance(checksum, str) or not _HEX_DIGEST.fullmatch(checksum)):
            raise ContractError("invalid build file checksum")
    if digest(files) != fingerprint:
        raise ContractError("build manifest fingerprint mismatch")
    return {"schema_version": 1, "version": version,
            "fingerprint": fingerprint, "files": deepcopy(files)}


def _expected_manifest(value, offered_ref):
    try:
        if not isinstance(value, dict) or value.get("offered_ref") != offered_ref:
            return None
        return validate_manifest(value)
    except ContractError:
        return None


def _previous_target(value):
    if value is None:
        return None
    if not isinstance(value, dict) or _version(value.get("offered_ref")) is None:
        raise ContractError("invalid stored update target")
    integer(value.get("generation"), "target generation", 1)
    integer(value.get("condition_revision"), "target condition_revision", 1)
    text(value.get("identity"), "target identity", 256)
    stamp(value.get("first_observed_at"), "target first_observed_at")
    if type(value.get("resolved")) is not bool:
        raise ContractError("invalid stored target resolution")
    return deepcopy(value)


def _runtime_reason(runtime, manifest, process_session, entry_loaded, now):
    if entry_loaded is not True:
        return "entry_not_loaded"
    if runtime is None:
        return "runtime_unavailable"
    if (not isinstance(runtime, dict) or runtime.get("verified") is not True
            or runtime.get("domain") != "water_treatment"):
        return "runtime_invalid"
    try:
        text(runtime.get("instance_id"), "runtime instance_id", 128)
        text(runtime.get("load_generation"), "runtime load_generation", 128)
        loaded_at = stamp(runtime.get("loaded_at"), "runtime loaded_at")
    except ContractError:
        return "runtime_invalid"
    if loaded_at > now:
        return "runtime_invalid"
    if (not isinstance(process_session, str) or not process_session
            or runtime.get("process_session") != process_session):
        return "runtime_other_process"
    if (runtime.get("version") != manifest["version"]
            or runtime.get("fingerprint") != manifest["fingerprint"]):
        return "runtime_mismatch"
    return None


def evaluate_update(entity_id, state_value, attributes, previous_target, runtime,
                    expected_manifest, *, process_session, entry_loaded, now):
    """Return one observation and its next durable target, without side effects.

    A rename changes only the current entity_id; identity and offer generation
    survive it. Only a new verified offer changes the acknowledgement revision.
    Version strings are opaque refs: never order them or compare SHA prefixes.
    """
    if (not isinstance(entity_id, str) or len(entity_id) > 128
            or not re.fullmatch(r"update\.[a-z0-9_]+", entity_id)):
        raise ContractError("invalid update entity_id")
    observed_at = iso(now)
    target = _previous_target(previous_target)
    attributes = attributes if isinstance(attributes, Mapping) else {}
    installed = _version(attributes.get("installed_version"))
    latest = _version(attributes.get("latest_version"))
    valid_source = state_value in {"on", "off"}
    valid_offer = state_value == "on" and installed is not None and latest is not None and installed != latest

    # Select the new target before considering proof for a superseded target.
    if valid_offer and (target is None or target["offered_ref"] != latest or target["resolved"]):
        target = {
            "identity": target["identity"] if target else entity_id,
            "entity_id": entity_id, "offered_ref": latest,
            "generation": target["generation"] + 1 if target else 1,
            "condition_revision": target["condition_revision"] + 1 if target else 1,
            "first_observed_at": observed_at, "resolved": False,
        }
    elif target is not None:
        target["entity_id"] = entity_id

    expected = _expected_manifest(expected_manifest, target["offered_ref"]) if target else None
    assessment, quality = "unknown", "unavailable"
    resolution = None
    if target is None:
        reason = "no_observed_target"
    elif not valid_source:
        reason = "source_unavailable"
    elif installed is None or latest is None:
        reason = "versions_unknown"
    elif latest != target["offered_ref"]:
        reason = "target_changed_without_offer"
    elif installed != target["offered_ref"]:
        if valid_offer:
            assessment, quality, reason = "active", "verified", "update_available"
        else:
            reason = "offer_hidden"
    elif attributes.get("in_progress") is not False:
        reason = "update_in_progress"
    elif expected is None:
        reason = "manifest_unavailable"
    elif (reason := _runtime_reason(runtime, expected, process_session, entry_loaded, now)) is None:
        assessment, quality, reason = "inactive", "verified", "update_applied"
        target["resolved"] = True
        resolution = {
            "kind": "update_applied",
            "evidence_id": "update:" + digest([
                target["identity"], target["generation"], target["offered_ref"],
                expected["fingerprint"], runtime["process_session"], runtime["load_generation"],
            ]),
            "source_revision": target["condition_revision"],
            "evaluated_at": observed_at, "subject_id": entity_id,
            "details": {
                "offered_ref": target["offered_ref"], "version": expected["version"],
                "fingerprint": expected["fingerprint"],
                "source_instance_id": runtime["instance_id"],
                "process_session": runtime["process_session"],
                "load_generation": runtime["load_generation"],
                "loaded_at": runtime["loaded_at"],
            },
        }

    provider = attributes.get("provider")
    if not isinstance(provider, str) or len(provider) > 64:
        provider = "unknown"
    progress = attributes.get("in_progress")
    if type(progress) not in {bool, int}:
        progress = None
    observation = {
        "object_key": entity_id, "condition_key": "update_available",
        "state": assessment, "quality": quality, "category": "update",
        "severity": "info", "title": "Обновление водоподготовки",
        "message": _MESSAGES[reason], "observed_at": observed_at, "valid_until": None,
        "condition_revision": target["condition_revision"] if target else 0,
        "url": "/config/updates",
        "facts": {
            "entity_id": entity_id, "provider": provider,
            "installed_version": installed, "latest_version": latest,
            "offered_ref": target["offered_ref"] if target else None,
            "in_progress": progress, "reason": reason,
        },
    }
    if resolution is not None:
        observation["resolution"] = resolution
    return {"observation": observation, "target": target,
            "needs_manifest": target is not None and expected is None, "reason": reason}


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate manifest key")
        result[key] = value
    return result


def _reject_json_constant(_value):
    raise ValueError("non-finite manifest number")


class ManifestResolver:
    """Read only a fixed public GitHub path; never follow download URLs.

    Results carry the exact requested ref and repository. A short SHA is sent
    unchanged to GitHub: this code never guesses which full commit it denotes.
    Successes expire after five minutes, failures cannot retry for one minute.
    The HA-managed client owns transport cleanup; this class owns no sockets.
    """

    def __init__(self, hass):
        self.hass = hass
        self.last_error = None
        self._cache = OrderedDict()
        self._lock = asyncio.Lock()

    async def async_get(self, repository, offered_ref):
        """Return a validated build identity or None with a sanitized reason."""
        if (not isinstance(repository, str) or not _REPOSITORY.fullmatch(repository)
                or repository.split("/")[-1] in {".", ".."}
                or _version(offered_ref) is None or ".." in offered_ref
                or "//" in offered_ref or offered_ref.endswith("/")):
            self.last_error = "invalid_manifest_target"
            return None
        key = (repository, offered_ref)
        async with self._lock:
            cached = self._cache.get(key)
            if cached is not None and cached[0] > monotonic():
                self._cache.move_to_end(key)
                self.last_error = cached[2]
                return deepcopy(cached[1])

            result, error = await self._async_fetch(repository, offered_ref)
            lifetime = _SUCCESS_CACHE_SECONDS if result is not None else _FAILURE_RETRY_SECONDS
            self._cache[key] = (monotonic() + lifetime, result, error)
            self._cache.move_to_end(key)
            while len(self._cache) > _MAX_CACHE_ENTRIES:
                self._cache.popitem(last=False)
            self.last_error = error
            return deepcopy(result)

    async def _async_fetch(self, repository, offered_ref):
        url = (f"https://api.github.com/repos/{repository}/contents/"
               "custom_components/water_treatment/notification_build.json"
               f"?ref={quote(offered_ref, safe='')}")
        try:
            session = async_get_clientsession(self.hass)
            async with session.get(
                url, allow_redirects=False,
                timeout=ClientTimeout(total=10, connect=5, sock_read=5),
                headers={"Accept": "application/vnd.github.raw+json",
                         "X-GitHub-Api-Version": "2026-03-10"},
            ) as response:
                if response.status != 200:
                    return None, f"manifest_http_{response.status}"
                length = response.headers.get("Content-Length")
                if length is not None and int(length) > _MAX_MANIFEST_BYTES:
                    return None, "manifest_too_large"
                body = bytearray()
                async for chunk in response.content.iter_chunked(65_536):
                    if len(body) + len(chunk) > _MAX_MANIFEST_BYTES:
                        return None, "manifest_too_large"
                    body.extend(chunk)
                content = json.loads(body.decode("utf-8"), object_pairs_hook=_json_object,
                                     parse_constant=_reject_json_constant)
                manifest = validate_manifest(content)
                manifest.update(repository=repository, offered_ref=offered_ref)
                return manifest, None
        except TimeoutError:
            return None, "manifest_timeout"
        except (ClientError, OSError):
            return None, "manifest_network_error"
        except (ValueError, UnicodeError, RecursionError):
            return None, "invalid_manifest"
