"""Experimental, pure power-incident assessment. No HA or delivery side effects.

Time is monotonic elapsed seconds supplied by caller; sample_id identifies an
actual source sample, not the evaluation tick. None means unverified.
This module is deliberately not registered with the production registry yet.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import Hashable


@dataclass(frozen=True)
class Evidence:
    active: bool | None
    sample_id: Hashable | None = None
    severity: str = "urgent"


@dataclass(frozen=True)
class Rule:
    open_after: float = 0
    close_after: float = 120
    samples: int = 2
    max_gap: float = 90


@dataclass
class Episode:
    active: bool = False
    severity: str = "urgent"
    pending: bool | None = None
    since: float = 0
    samples: set = field(default_factory=set)
    last_observation: float | None = None
    last_sample: Hashable | None = None

    def assess(self, now: float, evidence: Evidence, rule: Rule) -> None:
        """Unknown breaks a pending confirmation, never clears an open issue."""
        if self.last_observation is not None and now < self.last_observation:
            raise ValueError("time must not go backwards")
        if self.last_observation is not None and now - self.last_observation > rule.max_gap:
            self.pending = None
            self.samples.clear()
        self.last_observation = now
        if evidence.active is None or evidence.sample_id is None:
            self.pending = None
            self.samples.clear()
            return
        if evidence.active == self.active:
            self.pending = None
            self.samples.clear()
            self.last_sample = evidence.sample_id
            if self.active:
                # A higher severity changes the same episode, never its identity.
                rank = {"warning": 0, "urgent": 1, "critical": 2}
                if rank[evidence.severity] > rank[self.severity]:
                    self.severity = evidence.severity
            return
        if self.pending != evidence.active:
            self.pending = evidence.active
            self.since = now
            self.samples.clear()
        if evidence.sample_id != self.last_sample:
            self.samples.add(evidence.sample_id)
        self.last_sample = evidence.sample_id
        delay = rule.open_after if evidence.active else rule.close_after
        if now - self.since >= delay and len(self.samples) >= rule.samples:
            self.active = evidence.active
            self.severity = evidence.severity
            self.pending = None
            self.samples.clear()


def numeric(value):
    """Reject bool, unknown, unavailable, NaN and infinity; never coerce to 0."""
    try:
        if isinstance(value, bool):
            return None
        result = float(value)
        return result if isfinite(result) and result >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def voltage(value, *, verified: bool, sample_id, upstream: bool,
            already_open: bool = False) -> Evidence:
    """Use existing LIDER UI bounds; require normal band for closure."""
    v = numeric(value)
    if not verified or v is None or sample_id is None:
        return Evidence(None)
    low, high, emergency_low, emergency_high = (
        (135, 265, 125, 275) if upstream else (205, 235, 198, 242)
    )
    if v < emergency_low or v > emergency_high:
        return Evidence(True, sample_id, "critical")
    if v < low or v > high:
        return Evidence(True, sample_id, "urgent")
    # Recovery hysteresis: attention band neither opens nor resolves.
    normal_low, normal_high = (150, 265) if upstream else (210, 230)
    if already_open and not normal_low <= v <= normal_high:
        return Evidence(None)
    return Evidence(False, sample_id)



def phase_loss(*, phase_alarm: bool | None, voltages_verified: bool,
               affected_phases: tuple[str, ...] | None, sample_id) -> Evidence:
    """Require a validated phase-alarm source AND corroborated measurements.

    The caller must implement the meter-specific phase-loss classification;
    absent/unavailable voltage is never corroboration.
    """
    if not voltages_verified or sample_id is None or affected_phases is None:
        return Evidence(None)
    if phase_alarm is True and affected_phases:
        return Evidence(True, sample_id, "critical")
    if phase_alarm is False and not affected_phases:
        return Evidence(False, sample_id, "critical")
    return Evidence(None)

def ups_mode(mode, *, cloud_ok: bool, fresh: bool, awaiting_new_sample: bool,
             sample_id, output_voltage=None) -> dict[str, Evidence]:
    """A retained/replayed cloud reading is not a new working state."""
    if not cloud_ok or not fresh or awaiting_new_sample or sample_id is None:
        return {key: Evidence(None) for key in ("battery", "fault", "output")}
    output = numeric(output_voltage)
    good_mode = mode == "line_mode" and output is not None and output > 0
    battery = True if mode == "battery_mode" else False if good_mode else None
    normal = mode in ("line_mode", "battery_mode") and output is not None and output > 0
    fault = True if mode == "fault_mode" else False if normal else None
    # Zero measured output is actionable in an expected powered operating mode;
    # standby/shutdown require external expectation/context, not guessed here.
    expected = mode in ("line_mode", "battery_mode", "fault_mode")
    lost = (output == 0) if expected and output is not None else None
    if mode == "fault_mode" and lost is False:
        lost = None
    return {"battery": Evidence(battery, sample_id),
            "fault": Evidence(fault, sample_id, "critical"),
            "output": Evidence(lost, sample_id, "critical")}


def battery_reserve(charge, *, verified: bool, mode, sample_id,
                    already_open: bool = False) -> Evidence:
    n = numeric(charge)
    if not verified or n is None or n > 100 or sample_id is None:
        return Evidence(None)
    if mode == "battery_mode" and n <= 30:
        return Evidence(True, sample_id, "critical" if n <= 20 else "urgent")
    if already_open:
        return Evidence(False, sample_id) if mode == "line_mode" and n >= 50 else Evidence(None)
    return Evidence(False, sample_id) if mode in ("line_mode", "battery_mode") else Evidence(None)


@dataclass
class TelemetryWindow:
    """15 min continuous OR 30 min confirmed failure in 60 min.

    Recovery requires 10 min of confirmed healthy samples and less than
    15 min confirmed failure in the rolling hour. Unobserved gaps are
    never added to failure time (caller should sample at <= 60 s).
    """
    intervals: list[tuple[float, float, bool]] = field(default_factory=list)
    previous: bool | None = None
    last: float | None = None
    run_since: float | None = None
    active: bool = False

    def assess(self, now: float, healthy: bool | None) -> bool:
        if self.last is not None and now < self.last:
            raise ValueError("time must not go backwards")
        gap = self.last is None or now - self.last > 90
        if not gap and self.previous is not None:
            self.intervals.append((self.last, now, self.previous))
        if gap or healthy is None or healthy != self.previous:
            self.run_since = now if healthy is not None else None
        self.last, self.previous = now, healthy
        start = now - 3600
        self.intervals = [(max(a, start), b, val) for a, b, val in self.intervals if b > start]
        bad = sum(b-a for a,b,val in self.intervals if not val)
        run = now - self.run_since if self.run_since is not None else 0
        if healthy is False and (run >= 900 or bad >= 1800):
            self.active = True
        elif healthy is True and run >= 600 and bad < 900:
            self.active = False
        return self.active


def group_episodes(open_keys: set[str], proven_dependencies: dict[str, str]) -> dict[str, set[str]]:
    """One count per root. Only externally verified correlations are accepted.

    No grouping by mere simultaneous timestamps. A child becomes independent
    when its root is gone. Unsafe cycles are rejected.
    """
    groups: dict[str, set[str]] = {}
    for key in open_keys:
        root, seen = key, set()
        while root in proven_dependencies and proven_dependencies[root] in open_keys:
            if root in seen:
                raise ValueError("cyclic dependency")
            seen.add(root)
            root = proven_dependencies[root]
        groups.setdefault(root, set()).add(key)
    return groups
