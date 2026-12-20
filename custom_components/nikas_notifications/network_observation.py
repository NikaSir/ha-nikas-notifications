"""Standalone observation boundary. No registration, services or production I/O."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, replace
from math import isfinite
from .network_monitor import NetworkMonitor, Reading, RULES

MAX_HISTORY = 500


def scrape_reading(value, reported):
    """Only explicit Success is evidence. Missing/failed scrape is unknown."""
    if value == "Success" and _time(reported):
        return Reading("on", reported)
    return None


def _time(value):
    return type(value) in (float, int) and isfinite(value)


class NetworkObservation:
    """Explicit, finite shadow run; caller supplies clock, snapshot and persistence.

    An unqualified probe cannot produce outage decisions. No observer clock
    is substituted for a source report. Restore only durable episode facts.
    """

    def __init__(self, probes, started, deadline, saved=None):
        if not _time(started) or not _time(deadline) or (saved is None and deadline <= started):
            raise ValueError("invalid observation window")
        self.monitor = NetworkMonitor(probes, started)
        self.deadline = deadline
        self.mapping = asdict(probes)
        self.revision = 0
        self.paused = False
        if saved is not None:
            self._restore(saved, started)

    def evaluate_scrape(self, now, snapshot, *, value, reported):
        return self.evaluate(now, replace(snapshot, secondary=scrape_reading(value, reported)))

    def evaluate(self, now, snapshot):
        if not _time(now) or now < self.monitor.started:
            raise ValueError("invalid observer time")
        if self.paused or now >= self.deadline:
            if not self.paused:
                self.paused = True
                self.revision += 1
            return self.export()
        self.monitor.evaluate(now, snapshot)
        self.monitor.history = self.monitor.history[-MAX_HISTORY:]
        self.monitor.transitions = self.monitor.transitions[-MAX_HISTORY:]
        self.revision += 1
        return self.export()

    def export(self):
        return deepcopy({"schema": 1, "mapping": self.mapping,
                         "deadline": self.deadline, "paused": self.paused,
                         "revision": self.revision,
                         "last": self.monitor.last, "ledger": self.monitor.snapshot()})

    def _restore(self, saved, now):
        if (not isinstance(saved, dict) or set(saved) != {
            "schema", "mapping", "deadline", "paused", "revision", "last", "ledger"}
            or saved["schema"] != 1 or saved["mapping"] != self.mapping
            or saved["deadline"] != self.deadline or type(saved["paused"]) is not bool
            or type(saved["revision"]) is not int or saved["revision"] < 0
            or (saved["last"] is not None and
                (not _time(saved["last"]) or saved["last"] > now))):
            raise ValueError("invalid or incompatible checkpoint")
        ledger = saved["ledger"]
        if not isinstance(ledger, dict):
            raise ValueError("invalid ledger")
        ids = set()
        keys = set()
        for name in ("open", "history"):
            records = ledger.get(name)
            if not isinstance(records, list) or len(records) > MAX_HISTORY:
                raise ValueError("invalid records")
            for item in records:
                if not isinstance(item, dict):
                    raise ValueError("invalid episode")
                key, eid, opened = item.get("key"), item.get("id"), item.get("opened_at")
                if (not isinstance(key, str) or key not in RULES or not isinstance(eid, str)
                    or len(eid) != 32 or any(c not in "0123456789abcdef" for c in eid)
                    or eid in ids or not _time(opened) or opened > now
                    or item.get("severity") != RULES[key][2]
                    or item.get("eligible_after_acceptance") is not RULES[key][3]):
                    raise ValueError("invalid episode evidence")
                ids.add(eid)
                if name == "open":
                    if key in keys or "closed_at" in item:
                        raise ValueError("duplicate or closed open episode")
                    keys.add(key)
                elif not _time(item.get("closed_at")) or not opened <= item["closed_at"] <= now:
                    raise ValueError("invalid closure")
        transitions = ledger.get("wan_transitions")
        if not isinstance(transitions, list) or len(transitions) > MAX_HISTORY:
            raise ValueError("invalid transitions")
        for item in transitions:
            if (not isinstance(item, dict) or item.get("from") not in ("ethernet", "lte")
                or item.get("to") not in ("ethernet", "lte") or item["from"] == item["to"]
                or not _time(item.get("at")) or item["at"] > now):
                raise ValueError("invalid WAN transition")
        self.monitor.open = {item["key"]: deepcopy(item) for item in ledger["open"]}
        self.monitor.history = deepcopy(ledger["history"])
        self.monitor.transitions = deepcopy(transitions)
        for key in keys:
            if key == "probe_degradation":
                self.monitor.window.active = True
            else:
                self.monitor.gates[key].active = True
        self.revision = saved["revision"] + 1
        self.paused = saved["paused"] or now >= self.deadline
        # Pending confirmations, freshness, rolling window and WAN baseline
        # intentionally reset. No closure without new reports after restart.
