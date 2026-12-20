"""Admin opt-in HA lifecycle. No registry, delivery, badge or HA actions."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import datetime, timedelta
from dataclasses import asdict
import re
import aiohttp

from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .network_https import TARGET, check
from .network_monitor import ProbePair, ProbeSource, Reading, Snapshot
from .network_observation import NetworkObservation
from .network_shadow_store import KEY, read, save

ROLES = {"ping": "binary_sensor", "router": "binary_sensor", "ethernet": "binary_sensor",
         "lte": "binary_sensor", "active_wan": "sensor"}
FIELDS = set(ROLES) | {"keenetic_entry_id", "ping_target", "secondary_qualified"}


def validate_mapping(mapping):
    if not isinstance(mapping, dict) or set(mapping) != FIELDS:
        raise ValueError("explicit network mapping required")
    if type(mapping["secondary_qualified"]) is not bool:
        raise ValueError("explicit qualification required")
    for role, domain in ROLES.items():
        value = mapping[role]
        if not isinstance(value, str) or not re.fullmatch(domain + r"\.[a-z0-9_]+", value):
            raise ValueError("invalid network entity")
    if len(set(mapping[r] for r in ROLES)) != len(ROLES):
        raise ValueError("duplicate network entity")
    entry = mapping["keenetic_entry_id"]
    # Fixed independent pair for this first pilot; other target types need review.
    if not isinstance(entry, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", entry) or mapping["ping_target"] != "1.1.1.1":
        raise ValueError("invalid source identity")
    return deepcopy(mapping)


def probes(mapping):
    return ProbePair(ProbeSource(mapping["ping"], mapping["ping_target"], "icmp"),
                     ProbeSource("direct_https", TARGET, "https"), mapping["secondary_qualified"])


def restore(data, now):
    mapping = validate_mapping(data["mapping"])
    checkpoint = data["checkpoint"]
    return mapping, NetworkObservation(probes(mapping), now, checkpoint["deadline"], checkpoint)


def rci_reading(entry):
    # Keenetic beta076 coordinator timestamps actual core sample receipt.
    # A failed poll exposes no verified failure timestamp; never stamp it now.
    if entry is None or entry.domain != "keenetic_hero_4g":
        return None
    coordinator = getattr(entry, "runtime_data", None)
    if getattr(coordinator, "last_update_success", None) is not True:
        return None
    data = getattr(coordinator, "data", None)
    if not isinstance(data, dict):
        return None
    stamp = data.get("rci_telemetry_received_at")
    try:
        dt = datetime.fromisoformat(stamp)
        return Reading("on", dt.timestamp()) if dt.tzinfo is not None else None
    except (ValueError, TypeError, OverflowError):
        return None


class NetworkShadowRuntime:
    def __init__(self, hass):
        self.hass = hass
        self.path = hass.config.path(".storage", KEY)
        self.mapping = self.observer = self.session = self.unsub = None
        self.last_probe = None
        self.probe_history = []
        self.error = None
        self.started = self.stopped = False
        self.lock = asyncio.Lock()

    @staticmethod
    def clock():
        return dt_util.utcnow().timestamp()

    async def async_start(self):
        try:
            data = await self.hass.async_add_executor_job(read, self.path)
            if data is not None:
                self.mapping, self.observer = restore(data, self.clock())
                self.probe_history = data["probe_history"]
                self.last_probe = self.probe_history[-1] if self.probe_history else None
                await self._write(self.observer)
        except (OSError, ValueError, TypeError, KeyError):
            self.error = "network_storage_unavailable"
        self.unsub = async_track_time_interval(self.hass, self.async_tick, timedelta(seconds=60))
        self.started = True

    async def async_stop(self):
        self.stopped = True
        if self.unsub:
            self.unsub()
            self.unsub = None
        async with self.lock:
            if self.session is not None:
                await self.session.close()
                self.session = None

    def snapshot(self):
        if self.error or not self.started or self.stopped:
            return {"mode": "observation", "ready": False, "error": self.error or "not_loaded"}
        if self.observer is None:
            return {"mode": "observation", "ready": True, "enabled": False, "revision": 0}
        result = self.observer.export()
        return dict(result, ready=True, mode="observation", enabled=not result["paused"],
                    mapping=deepcopy(self.mapping), last_probe=deepcopy(self.last_probe),
                    probe_history=deepcopy(self.probe_history))

    async def _write(self, observer):
        try:
            await self.hass.async_add_executor_job(save, self.path,
                                                   {"mapping": self.mapping, "checkpoint": observer.export(),
                                                    "probe_history": self.probe_history})
        except (OSError, ValueError, TypeError):
            self.error = "network_storage_unavailable"
            raise

    async def async_configure(self, *, revision, enabled, mapping=None, duration_minutes=None):
        if (type(revision) is not int or type(enabled) is not bool
            or (enabled and (type(duration_minutes) is not int or not 1 <= duration_minutes <= 10080))
            or (not enabled and duration_minutes is not None)):
            raise ValueError("invalid network configuration")
        async with self.lock:
            if self.error or not self.started or self.stopped:
                raise ValueError("network shadow unavailable")
            now = self.clock()
            if self.observer is None:
                if revision != 0 or not enabled:
                    raise ValueError("first configure requires enable")
                selected = validate_mapping(mapping)
                if any(self.hass.states.get(selected[r]) is None for r in ROLES):
                    raise ValueError("mapped entity not present")
                entry = self.hass.config_entries.async_get_entry(selected["keenetic_entry_id"])
                if entry is None or entry.domain != "keenetic_hero_4g":
                    raise ValueError("invalid Keenetic entry")
                self.mapping = selected
                candidate = NetworkObservation(probes(selected), now, now + 60 * duration_minutes)
                candidate.revision = 1
            else:
                if revision != self.observer.revision:
                    raise ValueError("stale revision")
                selected = validate_mapping(mapping) if mapping is not None else self.mapping
                if any(selected[k] != self.mapping[k] for k in FIELDS - {"secondary_qualified"}):
                    raise ValueError("source mapping changed")
                if selected != self.mapping and not self.observer.paused:
                    raise ValueError("pause before changing probe qualification")
                saved = self.observer.export()
                saved["mapping"] = asdict(probes(selected))
                candidate = NetworkObservation(probes(selected), now, saved["deadline"], saved)
                self.mapping = selected
                if enabled:
                    candidate.deadline = now + 60 * duration_minutes
                candidate.paused = not enabled
            await self._write(candidate)
            self.observer = candidate
            return self.snapshot()

    def _reading(self, role):
        state = self.hass.states.get(self.mapping[role])
        report = getattr(state, "last_reported", None)
        return Reading(state.state, report.timestamp()) if state is not None and report is not None else None

    async def async_tick(self, _now):
        async with self.lock:
            if self.stopped or self.error or self.observer is None or self.observer.paused:
                return
            candidate = deepcopy(self.observer)
            try:
                now = self.clock()
                if now >= candidate.deadline:
                    candidate.evaluate(now, Snapshot())
                else:
                    if self.session is None:
                        # Dedicated client: no environment proxy, credentials, cookies or redirects.
                        self.session = aiohttp.ClientSession(trust_env=False, cookie_jar=aiohttp.DummyCookieJar())
                    secondary, reason = await check(self.session, self.clock)
                    self.last_probe = {"at": self.clock(), "result": secondary.value if secondary else "unknown",
                                       "reason": reason}
                    if self.stopped:
                        return
                    self.probe_history = (self.probe_history + [self.last_probe])[-2880:]
                    entry = self.hass.config_entries.async_get_entry(self.mapping["keenetic_entry_id"])
                    snapshot = Snapshot(**{r: self._reading(r) for r in ROLES},
                                        secondary=secondary, rci_health=rci_reading(entry))
                    candidate.evaluate(self.clock(), snapshot)
                await self._write(candidate)
            except (OSError, ValueError, TypeError, KeyError, aiohttp.ClientError):
                self.error = "network_evaluation_or_storage_unavailable"
                return
            self.observer = candidate
