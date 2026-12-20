"""Experimental Keenetic incident rules: pure, no HA registration or delivery.

A caller must qualify the independent probe and supply each actual report time.
This module is not a producer and has no access to the production registry.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from uuid import uuid4

FRESH = 90
MAX_GAP = 90
RULES = {
    "internet_outage": (120, 300, "critical", True),
    "primary_degraded": (600, 300, "urgent", True),
    "reserve_unavailable": (600, 300, "urgent", True),
    "router_observability": (900, 300, "warning", True),
    "reserve_active_unconfirmed": (600, 300, "warning", False),
    "probe_degradation": (600, 600, "warning", False),
}


@dataclass(frozen=True)
class Reading:
    value: str
    reported: float | None

    def valid(self, now, started, values):
        return (self.value in values and type(self.reported) in (float, int)
                and isfinite(self.reported)
                and started <= self.reported <= now and now - self.reported <= FRESH)


@dataclass(frozen=True)
class ProbeSource:
    source_id: str
    target: str
    transport: str


@dataclass(frozen=True)
class ProbePair:
    primary: ProbeSource
    secondary: ProbeSource | None = None
    secondary_qualified: bool = False

    def independent(self):
        # Distinct names alone are not evidence of independence. Qualification
        # must follow a live review of target, method, source host and route.
        b = self.secondary
        return (self.secondary_qualified is True and b is not None
                and all(isinstance(v, str) and v.strip()
                        for p in (self.primary, b)
                        for v in (p.source_id, p.target, p.transport))
                and self.primary.source_id != b.source_id
                and self.primary.target.strip().casefold() != b.target.strip().casefold()
                and self.primary.transport.strip().casefold() != b.transport.strip().casefold())


@dataclass(frozen=True)
class Snapshot:
    ping: Reading | None = None
    secondary: Reading | None = None
    router: Reading | None = None
    ethernet: Reading | None = None
    lte: Reading | None = None
    active_wan: Reading | None = None
    # Fresh explicit per-poll RCI success/failure, NOT a cached link value.
    rci_health: Reading | None = None
    # Optional independently corroborated Ethernet failure; not inferred from a
    # historical switch reason or high latency alone.
    ethernet_failure: Reading | None = None


@dataclass
class Gate:
    pending: bool | None = None
    since: float = 0
    first: tuple | None = None
    latest: tuple | None = None
    last: float | None = None
    active: bool = False

    def assess(self, now, evidence, samples, open_after, close_after):
        gap = self.last is not None and now - self.last > MAX_GAP
        self.last = now
        if gap or evidence is None or not samples or evidence == self.active:
            self.pending = self.first = self.latest = None
        if evidence is None or not samples or evidence == self.active:
            return False
        # Out-of-order or incompatible sample identities invalidate continuity.
        if (self.latest is not None and (len(samples) != len(self.latest)
                or any(a < b for a,b in zip(samples,self.latest)))):
            self.pending = self.first = self.latest = None
        if self.pending != evidence:
            self.pending, self.since, self.first = evidence, now, samples
        self.latest = samples
        # Every constituent must advance, not just one changing source.
        if (now - self.since >= (open_after if evidence else close_after)
                and all(a > b for a,b in zip(samples,self.first))):
            self.active = evidence
            self.pending = self.first = self.latest = None
            return True
        return False


@dataclass
class ProbeWindow:
    previous: bool | None = None
    last: float | None = None
    run_since: float | None = None
    samples: list[tuple[float,float,bool]] = field(default_factory=list)
    first_report: float | None = None
    bad_reports: set[float] = field(default_factory=set)
    active: bool = False

    def assess(self, now, healthy, report):
        gap = self.last is None or now-self.last > MAX_GAP
        # Exclude unobserved gaps and unknown-to/from boundaries.
        if not gap and healthy is not None and self.previous is not None:
            self.samples.append((self.last,now,self.previous))
        if gap or healthy is None or healthy != self.previous:
            self.run_since = now if healthy is not None else None
            self.first_report = report
        self.last,self.previous = now,healthy
        self.samples = [(max(a,now-3600),b,h) for a,b,h in self.samples if b>now-3600]
        if healthy is False and report is not None:
            self.bad_reports.add(report)
        self.bad_reports={r for r in self.bad_reports if r>now-3600}
        bad = sum(b-a for a,b,h in self.samples if not h)
        run = now-self.run_since if self.run_since is not None else 0
        old = self.active
        # A rolling threshold requires distinct failed probe reports in the
        # window, even if failures alternate with successful samples.
        advanced = report is not None and self.first_report is not None and report>self.first_report
        if healthy is False and ((advanced and run>=600) or (bad>=1200 and len(self.bad_reports)>=2)):
            self.active=True
        elif advanced and healthy is True and run>=600 and bad<600:
            self.active=False
        return self.active != old


class NetworkMonitor:
    """In-memory observation prototype. Persistence/runtime intentionally absent."""
    def __init__(self, probes: ProbePair, started: float):
        if type(started) not in (int,float) or not isfinite(started):
            raise ValueError("invalid start time")
        self.probes, self.started = probes, started
        self.last = None
        self.gates={key:Gate() for key in RULES if key!="probe_degradation"}
        self.window=ProbeWindow()
        self.open={}
        self.history=[]
        self.transitions=[]
        self.last_wan=None
        self.last_wan_report=None
        self.quality={}
        self.last_reports={}

    def evaluate(self, now, snapshot: Snapshot):
        if (type(now) not in (int,float) or not isfinite(now) or now<self.started
                or self.last is not None and now<=self.last):
            raise ValueError("time must strictly advance")
        gap=self.last is not None and now-self.last>MAX_GAP
        self.last=now

        def read(role,r,values=("on","off")):
            if not r or not r.valid(now,self.started,values):
                return None,None
            previous=self.last_reports.get(role)
            if previous is not None and (r.reported<previous[1]
                    or r.reported==previous[1] and r.value!=previous[0]):
                return None,None
            self.last_reports[role]=(r.value,r.reported)
            return r.value,r.reported
        p,pt=read("ping",snapshot.ping)
        q,qt=read("secondary",snapshot.secondary) if self.probes.independent() else (None,None)
        router,rt=read("router",snapshot.router)
        eth,et=read("ethernet",snapshot.ethernet)
        lte,lt=read("lte",snapshot.lte)
        wan,wt=read("wan",snapshot.active_wan,("ethernet","lte"))
        rci,ct=read("rci",snapshot.rci_health)
        ef,ft=read("ethernet_failure",snapshot.ethernet_failure)
        # RCI-originated values are not trusted if RCI's poll is unconfirmed.
        valid_rci=rci=="on"
        if not valid_rci:
            eth=lte=wan=ef=None
            et=lt=wt=ft=None
        if wan is None or gap:
            self.last_wan=self.last_wan_report=None
        if wan is not None and self.last_wan_report is not None and wt>self.last_wan_report and wan!=self.last_wan:
            self.transitions.append({"from":self.last_wan,"to":wan,"at":now})
        if wan is not None:
            self.last_wan,self.last_wan_report=wan,wt

        def assess(key,value,timestamps):
            self.quality[key]="confirmed" if value is not None else "unknown"
            if self.gates[key].assess(now,value,timestamps,*RULES[key][:2]):
                self._transition(key,now,self.gates[key].active)
        # Mixed results, one missing source, and stale reports cannot resolve.
        outage=True if p==q=="off" else False if p==q=="on" else None
        assess("internet_outage",outage,(pt,qt) if outage is not None else None)
        primary=(
            True if wan=="lte" and lte=="on" and (eth=="off" or ef=="on")
            else False if wan=="ethernet" and eth=="on" and p=="on"
            else None
        )
        times=(wt,ct,lt,et if eth=="off" else ft) if primary is True else (wt,ct,et,pt)
        # Keep equal arity only within a particular pending confirmation.
        assess("primary_degraded",primary,times if primary is not None else None)
        reserve=(True if wan=="ethernet" and eth=="on" and p=="on" and lte=="off"
                 else False if wan in ("ethernet","lte") and lte=="on"
                 else None)
        assess("reserve_unavailable",reserve,(wt,ct,lt,et,pt) if reserve is True else
               (wt,ct,lt) if reserve is False else None)
        unconfirmed=(True if wan=="lte" and lte=="on" and primary is None
                     else False if (wan=="ethernet" and eth=="on" and p=="on") or primary is True else None)
        assess("reserve_active_unconfirmed",unconfirmed,
               (wt,ct,lt) if unconfirmed is True else
               (wt,ct,lt,et if eth=="off" else ft) if primary is True else
               (wt,ct,et,pt) if unconfirmed is False else None)

        # A fresh poll failure, router off, or elapsed absence of expected
        # reports is an observability problem, never proof of a power/WAN fault.
        # The sample is the *observer tick* for absence, not device telemetry.
        observable=(True if router=="on" and valid_rci and all(x is not None for x in (eth,lte,wan))
                    else False if router=="off" or rci=="off" or now-self.started>FRESH else None)
        assess("router_observability",None if observable is None else not observable,
               (now,) if observable is False else (rt,ct,et,lt,wt) if observable is True else None)
        self.quality["probe_degradation"]="confirmed" if p is not None else "unknown"
        if self.window.assess(now, None if p is None else p=="on",pt):
            self._transition("probe_degradation",now,self.window.active)
        return self.snapshot()

    def _transition(self,key,now,active):
        if active:
            self.open[key]={"key":key,"id":uuid4().hex,"opened_at":now,
                            "severity":RULES[key][2],"eligible_after_acceptance":RULES[key][3]}
        else:
            self.history.append(dict(self.open.pop(key),closed_at=now))

    def snapshot(self):
        from copy import deepcopy
        return deepcopy({"mode":"offline_observation","secondary_qualified":self.probes.independent(),
                "open":list(self.open.values()),"history":self.history,"quality":self.quality,
                "wan_transitions":self.transitions,
                "candidate_count":sum(x["eligible_after_acceptance"] for x in self.open.values())})
