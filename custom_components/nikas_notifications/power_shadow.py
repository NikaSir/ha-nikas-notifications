"""Private observation ledger for power notifications; never calls delivery.

The configuration contains explicit entity IDs and remains in HA storage.
No site-specific entity IDs or inferred phase-to-UPS association.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
import math
import json
import re
from uuid import uuid4

from .power_monitor import (Evidence, Episode, Rule, TelemetryWindow, battery_reserve,
                            group_episodes, numeric, phase_loss, ups_mode, voltage)

_ENTITY = re.compile(r"(?:sensor|binary_sensor)\.[a-z0-9_]+\Z")
_KEY = re.compile(r"[a-z0-9_]{1,48}\Z")
_PHASES = ("a", "b", "c")
_UPS_FIELDS = {"cloud", "stale", "sample_time", "mode", "output", "charge"}
MAX_HISTORY = 256


def _entity(value):
    if not isinstance(value, str) or not _ENTITY.fullmatch(value):
        raise ValueError("invalid entity mapping")
    return value


def validate_mapping(mapping):
    if not isinstance(mapping, dict) or set(mapping) != {"grid", "ups"}:
        raise ValueError("expected grid and ups mapping")
    grid, ups = mapping["grid"], mapping["ups"]
    if not isinstance(grid, dict) or set(grid) != {"online", "phase_alarm", "inputs", "outputs", "phase_loss_below_v"}:
        raise ValueError("invalid grid mapping")
    for field in ("online", "phase_alarm"):
        if not _entity(grid[field]).startswith("binary_sensor."):
            raise ValueError("binary meter status required")
    for field in ("inputs", "outputs"):
        if not isinstance(grid[field], dict) or set(grid[field]) != set(_PHASES):
            raise ValueError("three explicit phase mappings required")
        for value in grid[field].values():
            if not _entity(value).startswith("sensor."):
                raise ValueError("voltage sensor required")
    threshold = grid["phase_loss_below_v"]
    # Null intentionally disables phase-loss determination until meter policy verified.
    if threshold is not None and (type(threshold) not in (int, float)
                                  or not math.isfinite(threshold) or not 0 < threshold < 125):
        raise ValueError("invalid verified phase-loss threshold")
    if not isinstance(ups, dict) or not 1 <= len(ups) <= 8:
        raise ValueError("one to eight UPS mappings required")
    ids = [grid["online"], grid["phase_alarm"], *grid["inputs"].values(), *grid["outputs"].values()]
    for key, fields in ups.items():
        if not isinstance(key, str) or not _KEY.fullmatch(key) or not isinstance(fields, dict) or set(fields) != _UPS_FIELDS:
            raise ValueError("invalid UPS mapping")
        for field, value in fields.items():
            value = _entity(value)
            if not value.startswith("binary_sensor." if field in {"cloud", "stale"} else "sensor."):
                raise ValueError("wrong UPS entity domain")
            ids.append(value)
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate source mapping")
    return deepcopy(mapping)


def entity_ids(mapping):
    g = mapping["grid"]
    return {g["online"], g["phase_alarm"], *g["inputs"].values(), *g["outputs"].values(),
            *(eid for ups in mapping["ups"].values() for eid in ups.values())}


@dataclass(frozen=True)
class Reading:
    value: str
    reported: float | None
    attrs: dict

    def valid(self, now, started, max_age):
        return (self.value not in ("unknown", "unavailable", "")
                and self.reported is not None and started <= self.reported <= now
                and now-self.reported <= max_age)


def timestamp(value):
    try:
        dt = datetime.fromisoformat(str(value))
        if dt.tzinfo is None:
            return None
        return dt.timestamp()
    except (ValueError, TypeError, OverflowError):
        return None


def _bool(reading):
    return {"on": True, "off": False}.get(reading.value) if reading else None


def _keys(mapping):
    return {"grid/phase_loss", "grid/telemetry",
            *(f"grid/{side}/{phase}" for side in ("inputs", "outputs") for phase in _PHASES),
            *(f"ups/{name}/{condition}" for name in mapping["ups"]
              for condition in ("battery", "fault", "output", "reserve", "telemetry"))}


def _time(v):
    return type(v) in (float, int) and math.isfinite(v) and v >= 0


def validate_state(data):
    """Reject malformed persisted ledgers rather than pretending no incidents."""
    if not isinstance(data, dict) or set(data) != {"version", "enabled", "mapping", "open", "history", "windows", "dependencies", "revision", "deadline"}:
        raise ValueError("unsupported shadow state")
    if type(data["version"]) is not int or data["version"] != 1 or type(data["enabled"]) is not bool:
        raise ValueError("invalid shadow version/flag")
    if type(data["revision"]) is not int or data["revision"] < 0:
        raise ValueError("invalid shadow revision")
    if data["deadline"] is not None and not _time(data["deadline"]):
        raise ValueError("invalid observation deadline")
    mapping = validate_mapping(data["mapping"])
    keys = _keys(mapping)
    records, history, windows = data["open"], data["history"], data["windows"]
    if not isinstance(records, dict) or not set(records) <= keys or not isinstance(history, list) or len(history) > MAX_HISTORY:
        raise ValueError("invalid incident records")
    if not isinstance(windows, dict) or not set(windows) <= {k for k in keys if k.endswith("/telemetry")}:
        raise ValueError("invalid telemetry windows")
    seen = set()
    for key, record in list(records.items()) + [(None, r) for r in history]:
        if not isinstance(record, dict) or set(record) != {"key", "episode_id", "opened_at", "severity", "sample", "facts", "resolved_at", "resolution_sample", "resolution_facts"}:
            raise ValueError("invalid incident")
        if (record["key"] not in keys or (key is not None and record["key"] != key)
                or not isinstance(record["episode_id"], str) or not re.fullmatch(r"[a-f0-9]{32}", record["episode_id"])
                or record["episode_id"] in seen or not _time(record["opened_at"])
                or record["severity"] not in {"warning", "urgent", "critical"}
                or not isinstance(record["sample"], str) or not record["sample"] or len(record["sample"]) > 512):
            raise ValueError("invalid incident identity/evidence")
        seen.add(record["episode_id"])
        def valid_facts(value):
            if not isinstance(value, dict):
                return False
            try:
                return len(json.dumps(value, allow_nan=False)) <= 4096
            except (TypeError, ValueError):
                return False
        if not valid_facts(record["facts"]):
            raise ValueError("invalid opening facts")
        if key is not None:
            if record["resolved_at"] is not None or record["resolution_sample"] is not None or record["resolution_facts"] is not None:
                raise ValueError("open incident has resolution")
        elif (not _time(record["resolved_at"]) or record["resolved_at"] < record["opened_at"]
              or not isinstance(record["resolution_sample"], str) or not record["resolution_sample"]
              or len(record["resolution_sample"]) > 512 or not valid_facts(record["resolution_facts"])):
            raise ValueError("invalid resolution evidence")
    for key, rows in windows.items():
        if not isinstance(rows, list) or len(rows) > 240:
            raise ValueError("invalid window")
        previous_end = -1
        for row in rows:
            if (not isinstance(row, list) or len(row) != 3 or not _time(row[0]) or not _time(row[1])
                    or not previous_end <= row[0] < row[1] or type(row[2]) is not bool):
                raise ValueError("invalid window interval")
            previous_end = row[1]
    deps = data["dependencies"]
    if not isinstance(deps, dict):
        raise ValueError("invalid dependencies")
    for child, link in deps.items():
        if (child not in {f"grid/inputs/{p}" for p in _PHASES} or child not in records
                or not isinstance(link, dict) or set(link) != {"root", "child_episode", "root_episode", "sample"}
                or link["root"] != "grid/phase_loss" or link["root"] not in records
                or link["child_episode"] != records[child]["episode_id"]
                or link["root_episode"] != records[link["root"]]["episode_id"]
                or not isinstance(link["sample"], str) or not link["sample"]):
            raise ValueError("invalid persisted dependency")
    return deepcopy(data)


def initial_state(mapping):
    return {"version": 1, "enabled": True, "mapping": validate_mapping(mapping),
            "open": {}, "history": [], "windows": {}, "dependencies": {}, "revision": 0, "deadline": None}


class ShadowLedger:
    """Candidate-only incident registry; after restart confirmations start anew."""

    def __init__(self, state, started):
        self.data = validate_state(state)
        self.started = started
        self.last = None
        self.episodes = {key: Episode(active=True, severity=rec["severity"], last_sample=rec["sample"])
                         for key, rec in self.data["open"].items() if not key.endswith("/telemetry")}
        self.windows = {key: TelemetryWindow(active=key in self.data["open"],
                         intervals=[tuple(row) for row in rows if started-3600 < row[1] <= started])
                        for key, rows in self.data["windows"].items()}
        self.quality = {}
        self.escalations = {}
        self.pending_severity = {}
        self.last_evidence = {}

    def _record(self, key, active, severity, sample, now, facts):
        sample = str(sample)
        facts = deepcopy(facts)
        previous = self.data["open"].get(key)
        if active and previous is None:
            self.data["open"][key] = {"key": key, "episode_id": uuid4().hex,
                "opened_at": now, "severity": severity, "sample": sample, "facts": facts,
                "resolved_at": None, "resolution_sample": None, "resolution_facts": None}
        elif active and previous:
            previous["severity"] = severity
        elif not active and previous:
            if now < previous["opened_at"]:
                raise ValueError("resolution predates episode")
            previous.update(resolved_at=now, resolution_sample=sample, resolution_facts=facts)
            self.data["history"].append(self.data["open"].pop(key))
            self.data["history"] = self.data["history"][-MAX_HISTORY:]

    def _assess(self, key, evidence, now, *, facts=None, duration=0, recovery=120):
        episode = self.episodes.setdefault(key, Episode())
        before = episode.active
        # An urgent sample cannot count as confirmation of an emergency.
        # When entering a different severity band restart the pending window.
        if not before and evidence.active is True:
            if self.pending_severity.get(key) != evidence.severity:
                episode.pending = None
                episode.samples.clear()
                self.pending_severity[key] = evidence.severity
        else:
            self.pending_severity.pop(key, None)
        # A critical escalation, like opening, requires two distinct samples.
        # The underlying assessment already requires two for initial opening.
        actual = evidence
        if before and evidence.active is True and evidence.severity == "critical" and episode.severity != "critical":
            last = self.escalations.get(key)
            if last is None or now-last[1] > 90:
                self.escalations[key] = (evidence.sample_id, now)
                actual = Evidence(True, evidence.sample_id, episode.severity)
            elif last[0] == evidence.sample_id:
                actual = Evidence(True, evidence.sample_id, episode.severity)
            else:
                self.escalations.pop(key, None)
        else:
            self.escalations.pop(key, None)
        episode.assess(now, actual, Rule(duration, recovery))
        self.quality[key] = "unknown" if evidence.active is None else "verified"
        self.last_evidence[key] = evidence
        if evidence.sample_id is not None and (episode.active or before):
            self._record(key, episode.active, episode.severity, evidence.sample_id, now, facts or {})

    def _window(self, key, healthy, now, *, sample_id=None):
        window = self.windows.setdefault(key, TelemetryWindow(active=key in self.data["open"]))
        # Repeated known failure samples indicate an outage, not a new fault.
        # Recovery is based on current healthy reports, separately from equipment rules.
        active = window.assess(now, healthy)
        self.quality[key] = "unknown" if healthy is None else "verified"
        self.data["windows"][key] = [list(row) for row in window.intervals if row[1] > row[0]]
        if active or key in self.data["open"]:
            self._record(key, active, "warning", sample_id if sample_id is not None else f"window:{now}", now,
                         {"healthy": healthy, "bad_seconds_last_hour": sum(b-a for a,b,ok in window.intervals if not ok),
                          "continuous_seconds": now-window.run_since if window.run_since is not None else None})

    def evaluate(self, now, readings):
        if not _time(now) or now < self.started or (self.last is not None and now < self.last):
            raise ValueError("clock moved backwards")
        if not self.data["enabled"]:
            return
        self.last = now
        mapping = self.data["mapping"]
        g = mapping["grid"]
        lookup = readings.get
        def read(eid, age=180):
            r = lookup(eid)
            return r if r is not None and r.valid(now, self.started, age) else None

        # A local sensor's last_reported is HA freshness evidence, not an
        # independently verified device timestamp. Pilot remains observational.
        # Meter status is a persistent template state: real HA leaves last_reported
        # unchanged for many minutes. Only combine its level with fresh phase
        # readings; never substitute the template's timestamp for a measurement.
        online = _bool(lookup(g["online"]))
        ins, outs = {}, {}
        for side, dest in (("inputs", ins), ("outputs", outs)):
            for phase in _PHASES:
                key = f"grid/{side}/{phase}"
                r = read(g[side][phase], 90 if side == "inputs" else 300)
                v = numeric(r.value) if r else None
                dest[phase] = (v, r.reported) if r and v is not None else None
                evidence = voltage(v, verified=r is not None and (side == "outputs" or online is True),
                                   sample_id=str(r.reported) if r else None, upstream=side == "inputs",
                                   already_open=key in self.data["open"])
                self._assess(key, evidence, now, facts={"voltage_v": v, "meter_online": online, "phase": phase},
                             duration=0 if evidence.severity == "critical" else 120)

        all_inputs = all(ins.values())
        alarm = _bool(lookup(g["phase_alarm"]))
        threshold = g["phase_loss_below_v"]
        affected = tuple(p for p in _PHASES if ins[p][0] < threshold) if all_inputs and threshold is not None else None
        # Count a new phase measurement only when all three have advanced:
        # the oldest phase report must advance, not just one changing phase.
        phase_sample = str(min(v[1] for v in ins.values())) if all_inputs else None
        phase_evidence = phase_loss(phase_alarm=alarm, voltages_verified=bool(all_inputs and online is True),
                                    affected_phases=affected, sample_id=phase_sample)
        self._assess("grid/phase_loss", phase_evidence, now, facts={"alarm": alarm,
                     "phase_voltages_v": {p: ins[p][0] if ins[p] else None for p in _PHASES},
                     "affected_phases": list(affected) if affected is not None else None,
                     "verified_loss_below_v": threshold})
        grace = now-self.started < 360
        grid_health = (True if online is True and all_inputs else False
                       if online is False or not grace else None)
        self._window("grid/telemetry", grid_health, now)

        for name, cfg in mapping["ups"].items():
            prefix = f"ups/{name}/"
            cloud, stale = _bool(read(cfg["cloud"], 180)), _bool(read(cfg["stale"], 180))
            sample = read(cfg["sample_time"], 360)
            sample_at = timestamp(sample.value) if sample else None
            sample_valid = bool(sample_at is not None and self.started <= sample_at <= now and now-sample_at <= 360)
            awaiting = bool(sample is None or sample.attrs.get("awaiting_new_sample", False) is not False)
            healthy = (False if cloud is False or stale is True or (sample is not None and awaiting)
                       else True if cloud is True and stale is False and sample_valid and not awaiting
                       else None if grace else False)
            self._window(prefix+"telemetry", healthy, now, sample_id=str(sample_at) if sample_valid else None)
            mode, out, charge = (read(cfg[field], 360) for field in ("mode", "output", "charge"))
            # Actual HA reports for the live fields must not predate the vendor sample.
            mode = mode if mode and sample_valid and mode.reported >= sample_at else None
            out = out if out and sample_valid and out.reported >= sample_at else None
            charge = charge if charge and sample_valid and charge.reported >= sample_at else None
            mode_val = mode.value if mode else None
            out_val = out.value if out else None
            # Snapshot readings are also checked against live values to avoid
            # mixing samples (Stark beta013 data_timestamp contract).
            cached = sample.attrs.get("last_snapshot_readings", {}) if sample else {}
            if not isinstance(cached, dict):
                cached = {}
            output_number = numeric(out_val)
            charge_number = numeric(charge.value) if charge else None
            output_matches = output_number is not None and output_number == numeric(cached.get("output_voltage"))
            charge_matches = charge_number is not None and charge_number == numeric(cached.get("battery_capacity"))
            verified = healthy is True and mode is not None
            token = str(sample_at) if sample_valid else None
            observations = ups_mode(mode_val, cloud_ok=cloud is True, fresh=verified,
                awaiting_new_sample=awaiting, sample_id=token, output_voltage=out_val if output_matches else None)
            for condition, evidence in observations.items():
                self._assess(prefix+condition, evidence, now, recovery=60,
                    facts={"mode": mode_val, "output_v": output_number if output_matches else None,
                           "vendor_sample_at": sample_at, "cloud_healthy": healthy})
            evidence = battery_reserve(charge_number, verified=verified and charge_matches,
                mode=mode_val, sample_id=token, already_open=prefix+"reserve" in self.data["open"])
            self._assess(prefix+"reserve", evidence, now, recovery=120,
                facts={"mode": mode_val, "charge_percent": charge_number if charge_matches else None,
                       "vendor_sample_at": sample_at, "cloud_healthy": healthy})

        # Only a positively diagnosed lost phase corroborates its own input
        # voltage episode. UPS association and downstream outlets are NOT
        # inferred from simultaneous changes or from phase names.
        opened = self.data["open"]
        links = self.data["dependencies"]
        for key in list(links):
            link = links[key]
            if (key not in opened or link["root"] not in opened
                    or opened[key]["episode_id"] != link["child_episode"]
                    or opened[link["root"]]["episode_id"] != link["root_episode"]
                    or (phase_evidence.active is True and key.rsplit("/", 1)[1] not in affected)):
                del links[key]
        if phase_evidence.active is True and "grid/phase_loss" in opened:
            for phase in affected or ():
                key = f"grid/inputs/{phase}"
                if key in opened and self.last_evidence[key].active is True:
                    links[key] = {"root": "grid/phase_loss", "child_episode": opened[key]["episode_id"],
                                  "root_episode": opened["grid/phase_loss"]["episode_id"], "sample": phase_sample}
        self.data["revision"] += 1

    def snapshot(self):
        groups = group_episodes(set(self.data["open"]), {k:v["root"] for k,v in self.data["dependencies"].items()})
        return {"mode": "observation", "enabled": self.data["enabled"], "revision": self.data["revision"], "deadline": self.data["deadline"],
                "candidate_count": len(groups) if self.data["enabled"] else None, "groups": {k: sorted(v) for k,v in sorted(groups.items())},
                "open": [dict(deepcopy(rec), quality=self.quality.get(key, "unknown"))
                         for key, rec in sorted(self.data["open"].items())],
                "history": deepcopy(self.data["history"]), "last_evaluated_at": self.last}
