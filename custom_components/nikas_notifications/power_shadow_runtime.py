"""HA lifecycle adapter for an opt-in, separate observation ledger.

Never calls services, the normal registry, outbox, or mobile notifications.
A failing shadow store cannot block the normal centre.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import timedelta

from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .power_shadow import (Reading, ShadowLedger, entity_ids, initial_state,
                           validate_mapping)

from .power_shadow_store import KEY, _read, _save

class PowerShadowRuntime:
    def __init__(self, hass):
        self.hass = hass
        self.path = hass.config.path(".storage", KEY)
        self.ledger = None
        self.error = None
        self.lock = asyncio.Lock()
        self.unsub = None
        self.stopped = False
        self.started = False

    async def async_start(self):
        try:
            state = await self.hass.async_add_executor_job(_read, self.path)
            if state is not None:
                self.ledger = ShadowLedger(state, dt_util.utcnow().timestamp())
        except (OSError, ValueError, TypeError):
            self.error = "shadow_storage_unavailable"
        self.unsub = async_track_time_interval(self.hass, self.async_tick, timedelta(seconds=60))
        self.started = True
        if (self.ledger is not None and self.ledger.data["enabled"]
                and self.ledger.data["deadline"] is not None
                and dt_util.utcnow().timestamp() >= self.ledger.data["deadline"]):
            await self.async_tick(dt_util.utcnow())

    async def async_stop(self):
        self.stopped = True
        if self.unsub:
            self.unsub()
            self.unsub = None
        # Serialize unload with any in-flight verified write.
        async with self.lock:
            pass

    def snapshot(self):
        if self.error or not self.started or self.stopped:
            return {"mode": "observation", "ready": False,
                    "error": self.error or "shadow_not_loaded", "candidate_count": None}
        if self.ledger is None:
            return {"mode": "observation", "ready": True, "enabled": False, "revision": 0,
                    "candidate_count": None, "open": [], "history": []}
        return dict(self.ledger.snapshot(), ready=True)

    async def async_configure(self, *, revision, enabled, mapping=None, duration_minutes=None):
        """First explicit mapping only; pause/resume preserves all episodes."""
        if (type(enabled) is not bool or type(revision) is not int
                or (duration_minutes is not None and (not enabled or type(duration_minutes) is not int
                                                     or not 1 <= duration_minutes <= 10080))):
            raise ValueError("invalid shadow configuration")
        async with self.lock:
            if not self.started or self.stopped or self.error:
                raise ValueError("shadow unavailable")
            if self.ledger is None:
                if revision != 0 or not enabled or mapping is None:
                    raise ValueError("first configure requires explicit mapping")
                data = initial_state(mapping)
                if any(self.hass.states.get(eid) is None for eid in entity_ids(data["mapping"])):
                    raise ValueError("mapped entity not present in HA")
            else:
                data = deepcopy(self.ledger.data)
                if revision != data["revision"] or (mapping is not None and validate_mapping(mapping) != data["mapping"]):
                    raise ValueError("stale revision or mapping change")
                data["enabled"] = enabled
            if enabled:
                data["deadline"] = (dt_util.utcnow().timestamp() + 60 * duration_minutes
                                    if duration_minutes is not None else None)
            data["revision"] += 1
            await self._write(data)
            self.ledger = ShadowLedger(data, dt_util.utcnow().timestamp())
            return self.snapshot()

    async def _write(self, data):
        try:
            await self.hass.async_add_executor_job(_save, self.path, data)
        except (OSError, ValueError, TypeError):
            self.error = "shadow_storage_unavailable"
            raise

    async def async_tick(self, now):
        async with self.lock:
            if self.stopped or self.error or self.ledger is None or not self.ledger.data["enabled"]:
                return
            candidate = deepcopy(self.ledger)
            deadline = candidate.data["deadline"]
            if deadline is not None and dt_util.utcnow().timestamp() >= deadline:
                candidate.data["enabled"] = False
                candidate.data["revision"] += 1
                try:
                    await self._write(candidate.data)
                except (OSError, ValueError, TypeError):
                    return
                self.ledger = candidate
                return
            readings = {}
            for eid in entity_ids(candidate.data["mapping"]):
                state = self.hass.states.get(eid)
                if state is not None:
                    reported = getattr(state, "last_reported", None)
                    readings[eid] = Reading(state.state, reported.timestamp() if reported else None,
                                            dict(state.attributes))
            try:
                candidate.evaluate(dt_util.utcnow().timestamp(), readings)
                await self._write(candidate.data)
            except (OSError, ValueError, TypeError):
                self.error = "shadow_evaluation_or_storage_unavailable"
                return
            self.ledger = candidate
