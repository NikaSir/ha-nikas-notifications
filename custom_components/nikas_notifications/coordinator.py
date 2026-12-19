"""Durable orchestration of producers, applied-build checks and optional delivery."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import timedelta
import logging
import re
from uuid import uuid4
from urllib.parse import urlsplit

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import (DOMAIN, EVENT_CHANGED, EVENT_READY, EVENT_RECONCILE,
                    INTEGRATION_VERSION, PROCESS_SESSION_KEY, UI_VERSION)
from . import registry
from .protocol import ContractError, canonical, integer, iso, source_key, stamp, text
from .storage import RegistryStore

_LOGGER = logging.getLogger(__name__)
_NOTIFY = re.compile(r"notify\.mobile_app_[a-z0-9_]+\Z")
_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\Z")
_WRITABLE = {"delivery_enabled", "ha_notifications_enabled", "badge_owner_confirmed",
             "notify_service", "update_entity_id", "update_repository"}


class NotificationCoordinator:
    """All accepted changes are verified on disk before side effects or responses."""

    def __init__(self, hass, entry_id):
        self.hass = hass
        self.entry_id = entry_id
        self.store = RegistryStore(hass)
        self.data = registry.empty_state()
        self.ready = False
        self.error = "initializing"
        self.process_session = hass.data.setdefault(PROCESS_SESSION_KEY, uuid4().hex)
        self.live_runtime = {}
        self._lock = asyncio.Lock()
        self._drain_lock = asyncio.Lock()
        self._update_lock = asyncio.Lock()
        self._unsubs = []
        self._tasks = set()
        self._background = False
        self._stopped = False
        self._needs_reconcile = True
        self._update_session = uuid4().hex
        self._resolver = None
        self._summary_signature = None

    async def async_start(self, *, background=True):
        from .delivery import recover_outbox

        self._background = background
        self._stopped = False
        try:
            loaded = await self.store.async_load()
            self.data = registry.empty_state() if loaded is None else loaded
            candidate = recover_outbox(self.data, dt_util.utcnow())
            candidate.pop("update_signature", None)
            # Last persisted assessments are not fresh observations after a reload.
            for p in candidate["problems"].values():
                if p["status"] == "open":
                    p.update(assessment="unknown", quality="unavailable")
            candidate, _ = registry.register_source(candidate, self._update_source,
                                                     self._update_session, dt_util.utcnow())
            await self.store.async_save(candidate)
            self.data = candidate
        except (OSError, ValueError, HomeAssistantError):
            self.ready, self.error = False, "storage_unavailable"
            raise
        self.ready, self.error = True, None
        if background:
            self._unsubs.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._state_changed))
            self._unsubs.append(self.hass.bus.async_listen("entity_registry_updated", self._registry_changed))
            self._unsubs.append(self.hass.bus.async_listen("mobile_app_notification_action", self._mobile_action))
            self._unsubs.append(async_track_time_interval(self.hass, self._tick, timedelta(seconds=30)))
            self._spawn(self.async_refresh_update())
        self.hass.bus.async_fire(EVENT_READY, {"entry_id": self.entry_id})
        self.hass.bus.async_fire(EVENT_RECONCILE)

    @property
    def _update_source(self):
        # The internal adapter belongs to the retained ledger, not to the
        # removable HA configuration entry. Preserve an already saved identity.
        internal = [s["source"] for s in self.data["sources"].values()
                    if s["source"]["domain"] == DOMAIN]
        if len(internal) > 1:
            raise ContractError("ambiguous stored internal update source")
        return dict(internal[0]) if internal else {"domain": DOMAIN, "instance_id": self.data["instance_id"]}

    def _spawn(self, coroutine):
        if self._stopped:
            coroutine.close()
            return
        task = self.hass.async_create_background_task(coroutine, "nikas_notifications.worker")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(self._task_done)

    @staticmethod
    def _task_done(task):
        if not task.cancelled() and task.exception() is not None:
            # No exception payload: transport exceptions can include private URLs.
            _LOGGER.warning("Notification background operation failed (%s)",
                            type(task.exception()).__name__)

    async def async_stop(self):
        self._stopped = True
        self._background = False
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.live_runtime.clear()
        self.ready, self.error = False, "not_loaded"

    def _require_ready(self):
        if not self.ready or self._stopped:
            raise ContractError("notification registry is unavailable")

    def _reconciling(self, data=None):
        return any(s.get("replay") is not None for s in (data or self.data)["sources"].values())

    def _source_entry(self, source):
        source_key(source)
        entry = self.hass.config_entries.async_get_entry(source["instance_id"])
        if (entry is None or entry.domain != source["domain"]
                or entry.state not in {ConfigEntryState.LOADED, ConfigEntryState.SETUP_IN_PROGRESS}):
            raise ContractError("source does not match an active config entry")
        return entry

    async def _commit(self, candidate):
        if candidate == self.data:
            return
        try:
            await self.store.async_save(candidate)
        except (OSError, ValueError, HomeAssistantError):
            self.ready, self.error = False, "storage_unavailable"
            self.hass.bus.async_fire(EVENT_CHANGED, {"ready": False})
            raise
        self.data = candidate
        self.hass.bus.async_fire(EVENT_CHANGED, {"ready": True, "revision": candidate["revision"]})

    async def _apply(self, operation, *, reconcile=False):
        from .delivery import plan_outbox

        async with self._lock:
            self._require_ready()
            candidate, result = operation(self.data, dt_util.utcnow())
            if not self._reconciling(candidate):
                candidate = plan_outbox(self.data, candidate, dt_util.utcnow(),
                                        reconcile=reconcile or result.get("reconciled", False))
            if candidate != self.data and candidate["revision"] <= self.data["revision"]:
                candidate["revision"] = self.data["revision"] + 1
            await self._commit(candidate)
        self._effects()
        return result

    def _effects(self):
        if not self._background or not self.ready or self._stopped or self._reconciling():
            return
        if not self._drain_lock.locked():
            self._spawn(self.async_drain())
        self._refresh_ha_summary()

    async def async_register_source(self, payload):
        source = payload.get("source")
        self._source_entry(source)
        if source["domain"] == DOMAIN:
            raise ContractError("reserved source")
        session = text(payload.get("source_session"), "source_session", 128)
        runtime = payload.get("runtime")
        if runtime is not None:
            required = {"domain", "instance_id", "process_session", "load_generation",
                        "version", "fingerprint", "verified", "loaded_at"}
            if not isinstance(runtime, dict) or set(runtime) != required:
                raise ContractError("invalid runtime fields")
            if (runtime["domain"] != source["domain"] or runtime["instance_id"] != source["instance_id"]
                    or runtime["load_generation"] != session
                    or runtime["process_session"] != self.process_session
                    or type(runtime["verified"]) is not bool):
                raise ContractError("runtime does not match current source session")
            if not isinstance(runtime["fingerprint"], str) or not re.fullmatch("[a-f0-9]{64}", runtime["fingerprint"]):
                raise ContractError("invalid runtime fingerprint")
            text(runtime["version"], "runtime version", 128)
            stamp(runtime["loaded_at"], "runtime loaded_at")
        result = await self._apply(lambda data, now: registry.register_source(data, source, session, now, runtime))
        key = source_key(source)
        if runtime is not None:
            self.live_runtime[key] = deepcopy(runtime)
        else:
            self.live_runtime.pop(key, None)
        if self._background and self.data["settings"]["update_entity_id"]:
            self._spawn(self.async_refresh_update())
        return result

    async def async_sync_source(self, packet):
        self._source_entry(packet.get("source"))
        if packet["source"]["domain"] == DOMAIN:
            raise ContractError("reserved source")
        result = await self._apply(lambda data, now: registry.apply_packet(data, packet, now),
                                   reconcile=self._needs_reconcile)
        if not result.get("reconciling"):
            self._needs_reconcile = False
        return result

    async def async_report(self, packet):
        packet = deepcopy(packet)
        packet["observations"] = [packet.pop("observation", None)]
        packet["complete"] = False
        return await self.async_sync_source(packet)

    async def async_acknowledge(self, episode_id, condition_revision, profile_id="owner"):
        return await self._apply(lambda data, now: registry.acknowledge(
            data, episode_id, condition_revision, profile_id, now))

    async def async_snooze(self, episode_id, condition_revision, minutes, profile_id="owner"):
        return await self._apply(lambda data, now: registry.snooze(
            data, episode_id, condition_revision, profile_id, minutes, now))

    def notify_services(self):
        return sorted("notify." + name for name in self.hass.services.async_services().get("notify", {})
                      if name.startswith("mobile_app_"))

    async def async_settings(self, revision, settings):
        integer(revision, "revision")
        if not isinstance(settings, dict) or set(settings) - _WRITABLE:
            raise ContractError("invalid settings")

        def mutate(data, now):
            if data["revision"] != revision:
                raise ContractError("stale settings revision")
            candidate = deepcopy(data)
            s = candidate["settings"]
            s.update(settings)
            for key in ("delivery_enabled", "ha_notifications_enabled", "badge_owner_confirmed"):
                if type(s[key]) is not bool:
                    raise ContractError("invalid boolean setting")
            if not isinstance(s["notify_service"], str) or (s["notify_service"] and (
                    not _NOTIFY.fullmatch(s["notify_service"]) or s["notify_service"] not in self.notify_services())):
                raise ContractError("notify action is not registered")
            if s["delivery_enabled"] and (not s["badge_owner_confirmed"] or not s["notify_service"]):
                raise ContractError("badge ownership and notify action are required")
            entity_id = s["update_entity_id"]
            if not isinstance(entity_id, str) or (entity_id and (
                    not entity_id.startswith("update.") or self.hass.states.get(entity_id) is None)):
                raise ContractError("update entity is not available")
            if not isinstance(s["update_repository"], str) or not _REPOSITORY.fullmatch(s["update_repository"]):
                raise ContractError("invalid public repository")
            if entity_id != data["settings"]["update_entity_id"]:
                item = er.async_get(self.hass).async_get(entity_id) if entity_id else None
                candidate["selected_update_registry_id"] = item.id if item else None
            candidate["revision"] += 1
            return candidate, {"accepted": True}

        result = await self._apply(mutate)
        if self._background:
            self._spawn(self.async_refresh_update())
        return result

    def snapshot(self):
        now = dt_util.utcnow()
        reconciling = self._reconciling()
        ready = self.ready and not reconciling
        return {
            "ready": ready, "error": "source_reconciling" if self.ready and reconciling else self.error,
            "revision": self.data["revision"],
            "count": registry.count(self.data) if ready else None,
            "problems": registry.public_problems(self.data, now),
            "history": deepcopy(list(reversed(self.data["history"]))),
            "deliveries": deepcopy(list(reversed(self.data["deliveries"]))),
            "sources": [{"source": deepcopy(s["source"]), "last_seen": s.get("last_seen"),
                         "lifecycle_cursor": s["lifecycle_cursor"],
                         "reconciling": s.get("replay") is not None,
                         "live": source_key(s["source"]) in self.live_runtime}
                        for s in self.data["sources"].values()],
            "settings": deepcopy(self.data["settings"]),
            "notify_services": self.notify_services(),
            "update_entities": sorted(s.entity_id for s in self.hass.states.async_all("update")),
            "integration_version": INTEGRATION_VERSION, "ui_version": UI_VERSION,
        }

    async def _mobile_action(self, event):
        from .delivery import consume_action

        token = event.data.get("action")
        if not isinstance(token, str) or token not in self.data["action_tokens"]:
            return
        try:
            await self._apply(lambda data, now: consume_action(data, token, now))
        except (ValueError, OSError, HomeAssistantError):
            _LOGGER.info("Notification action was rejected or could not be saved")

    async def async_drain(self):
        from .delivery import finish_job, next_job, prepare_job

        async with self._drain_lock:
            while self.ready and not self._stopped:
                async with self._lock:
                    if self._reconciling():
                        return
                    job_id = next_job(self.data, dt_util.utcnow())
                    if job_id is None:
                        return
                    candidate, payload = prepare_job(self.data, job_id, dt_util.utcnow())
                    await self._commit(candidate)
                    if payload is None:
                        continue
                    receiver = candidate["outbox"][job_id]["receiver"]
                try:
                    domain, name = receiver.split(".", 1)
                    async with asyncio.timeout(30):
                        await self.hass.services.async_call(domain, name, payload, blocking=True)
                except TimeoutError:
                    status, error = "unknown", "submission_timeout"
                except HomeAssistantError:
                    status, error = "failed", "service_rejected"
                except asyncio.CancelledError:
                    # Durable 'submitting' becomes unknown on the next startup.
                    raise
                except Exception:  # Unexpected result is ambiguous, never blindly replay it.
                    status, error = "unknown", "submission_interrupted"
                else:
                    status, error = "submitted", None
                async with self._lock:
                    await self._commit(finish_job(self.data, job_id, status, dt_util.utcnow(), error))

    def _refresh_ha_summary(self):
        enabled = self.data["settings"]["ha_notifications_enabled"]
        problems = registry.public_problems(self.data, dt_util.utcnow())
        signature = canonical([enabled, [(p["episode_id"], p["condition_revision"], p["quality"])
                                         for p in problems]])
        if signature == self._summary_signature:
            return
        notification_id = f"{DOMAIN}_{self.data['instance_id']}"
        if enabled and problems:
            persistent_notification.async_create(
                self.hass, f"Открытых событий: {len(problems)}. "
                "[Открыть центр уведомлений](/dashboard-nikas-notifications)",
                title="NikaS — требуется внимание", notification_id=notification_id)
        else:
            persistent_notification.async_dismiss(self.hass, notification_id)
        self._summary_signature = signature

    async def _state_changed(self, event):
        if event.data.get("entity_id") == self.data["settings"]["update_entity_id"]:
            await self.async_refresh_update()

    async def _registry_changed(self, event):
        selected = self.data.get("selected_update_registry_id")
        if selected and event.data.get("action") in {"update", "remove"}:
            await self.async_refresh_update()

    async def _tick(self, now):
        if not self.ready or self._stopped:
            return
        from .delivery import plan_outbox

        async with self._lock:
            candidate = deepcopy(self.data)
            for p in candidate["problems"].values():
                if p["status"] != "open":
                    continue
                entry_id = self.entry_id if p["source"] == self._update_source else p["source"]["instance_id"]
                entry = self.hass.config_entries.async_get_entry(entry_id)
                if entry is None or entry.state != ConfigEntryState.LOADED:
                    p.update(assessment="unknown", quality="unavailable")
                    self.live_runtime.pop(source_key(p["source"]), None)
                elif p.get("valid_until") and stamp(p["valid_until"]) <= now:
                    p["quality"] = "stale"
            candidate = plan_outbox(self.data, candidate, now)
            if candidate != self.data:
                candidate["revision"] = self.data["revision"] + 1
                await self._commit(candidate)
        await self.async_refresh_update()
        self._effects()

    def _runtime_for_water(self):
        matches = []
        for key, runtime in self.live_runtime.items():
            stored = self.data["sources"].get(key)
            if not stored or runtime["domain"] != "water_treatment":
                continue
            entry = self.hass.config_entries.async_get_entry(runtime["instance_id"])
            if (entry is not None and entry.domain == "water_treatment"
                    and entry.state == ConfigEntryState.LOADED
                    and runtime["load_generation"] == stored["session"]
                    and runtime["process_session"] == self.process_session):
                matches.append(runtime)
        # A pilot with ambiguous installations cannot prove which code was applied.
        return matches[0] if len(matches) == 1 else None

    def _update_attributes(self, entity_id, state, repository):
        """Bind selected state to its registry provider and reported repository."""
        attributes = dict(state.attributes) if state else {}
        entry = er.async_get(self.hass).async_get(entity_id)
        attributes["provider"] = entry.platform if entry is not None else "unknown"
        try:
            release = urlsplit(attributes.get("release_url") or "")
            path = release.path.strip("/").split("/")
            verified = (attributes["provider"] in {"marketplace", "hacs"}
                        and release.scheme == "https" and release.netloc == "github.com"
                        and len(path) >= 2 and "/".join(path[:2]).lower() == repository.lower())
        except (TypeError, ValueError):
            verified = False
        return attributes, verified

    async def async_refresh_update(self):
        from .delivery import plan_outbox
        from .updates import ManifestResolver, evaluate_update

        async with self._update_lock:
            if not self.ready or self._stopped:
                return
            settings = deepcopy(self.data["settings"])
            entity_id = settings["update_entity_id"]
            registry_id = self.data.get("selected_update_registry_id")
            if registry_id:
                selected = er.async_get(self.hass).async_get(registry_id)
                if selected is not None:
                    entity_id = selected.entity_id
            identity = registry_id or entity_id
            previous = deepcopy(self.data["update_targets"].get(identity))
            state = self.hass.states.get(entity_id) if entity_id else None
            now = dt_util.utcnow()
            result = None
            if entity_id:
                attributes, mapping_verified = self._update_attributes(entity_id, state, settings["update_repository"])
                runtime = self._runtime_for_water()
                result = evaluate_update(entity_id, state.state if state else "unavailable",
                    attributes, previous, runtime, None,
                    process_session=self.process_session, entry_loaded=runtime is not None and mapping_verified, now=now)
                target = result["target"]
                if result["needs_manifest"] and target and mapping_verified:
                    if self._resolver is None:
                        self._resolver = ManifestResolver(self.hass)
                    manifest = await self._resolver.async_get(settings["update_repository"], target["offered_ref"])
                    # Network await may overlap settings/source changes: assess current values.
                    if settings != self.data["settings"] or not self.ready:
                        return
                    state = self.hass.states.get(entity_id)
                    runtime = self._runtime_for_water()
                    attributes, mapping_verified = self._update_attributes(entity_id, state, settings["update_repository"])
                    result = evaluate_update(entity_id, state.state if state else "unavailable",
                        attributes, previous, runtime, manifest,
                        process_session=self.process_session, entry_loaded=runtime is not None and mapping_verified,
                        now=dt_util.utcnow())
                result["observation"]["facts"]["repository_mapping_verified"] = mapping_verified
                if not mapping_verified and result["observation"]["state"] != "active":
                    result["observation"]["facts"]["reason"] = "repository_mapping_unverified"
                    result["observation"]["message"] = "Связь объекта обновления с выбранным репозиторием не подтверждена. Задача сохранена."
            async with self._lock:
                if not self.ready or self._stopped or settings != self.data["settings"]:
                    return
                candidate = deepcopy(self.data)
                observations = []
                if result is not None:
                    target = result["target"]
                    if target is not None:
                        candidate["update_targets"][identity] = target
                    obs = result["observation"]
                    if obs is not None:
                        obs["object_key"] = identity
                        if obs.get("resolution"):
                            obs["resolution"]["subject_id"] = identity
                        observations.append(obs)
                if entity_id != settings["update_entity_id"]:
                    candidate["settings"]["update_entity_id"] = entity_id
                internal = candidate["sources"][source_key(self._update_source)]
                packet = {"schema_version": 1, "source": self._update_source,
                          "source_session": self._update_session, "revision": internal["revision"] + 1,
                          "catalog_version": 1, "complete": True, "observations": observations,
                          "transitions": []}
                # Polls with only a new observation timestamp must not write the disk.
                semantic = deepcopy(observations)
                for obs in semantic:
                    obs.pop("observed_at", None)
                    if obs.get("resolution"):
                        obs["resolution"].pop("evaluated_at", None)
                signature = canonical([identity, candidate["update_targets"].get(identity), semantic])
                if signature == candidate.get("update_signature") and candidate["settings"] == self.data["settings"]:
                    return
                candidate, _ = registry.apply_packet(candidate, packet, dt_util.utcnow())
                candidate["update_signature"] = signature
                candidate = plan_outbox(self.data, candidate, dt_util.utcnow())
                await self._commit(candidate)
            self._effects()
