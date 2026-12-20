# Keenetic incident rules — offline pilot

This is stage 1 of an observation-only source for NikaS Notifications. The
module is not imported by the HA integration. There is no network I/O, HA
configuration, storage, service, production registry, badge, or push change.

## Evidence contract

- HA-originated independent ICMP probe, plus a separately qualified second
  external check (prefer HTTPS with verified TLS, expected response, short
  timeout and a different operator/target). Qualification requires a real
  test from the HA host on the intended route. A different entity name,
  cloud service state, router link, VPN status or a cached value is not
  independent outage evidence. No second source is assumed or provisioned.
  Positive HTTPS reachability proves only that destination; failure of a
  single target is diagnostic. Even combined failure is an observed access
  failure to the two targets, not proof of a carrier fault.
- Explicit RCI poll health, active WAN, Ethernet and LTE link states, local
  router reachability. An optional Ethernet failure flag must itself be
  independently verified; do not infer it from a historical switch reason.
- All source reports must be fresh (<=90 s with 30 s polling), after
  observer start, non-future and monotonic; same-time conflicting reports
  are rejected. Evaluation gaps >90 s break pending confirmation.
- Distinct reports from every required constituent must advance during
  confirmation. Unknown/stale data never resolves an open incident, and
  RCI failure cannot prove a physical WAN failure.
- Observability loss uses the time of an actual observer evaluation as
  evidence of missing expected reports after a startup grace; it is not
  a fabricated device sample.
- The prototype ledger is in memory only. Persisted state, fresh-start
  reconciliation, secure admin-only opt-in, mapping and bounded history,
  verified target configuration and isolated runtime must be implemented
  in stage 2 before live use.

## Preliminary rules

| Key | Open | Close | Candidate for later badge? |
| --- | --- | --- | --- |
| internet_outage | both qualified external probes off for 2 min | both on for 5 min | Yes |
| primary_degraded | active LTE and corroborated Ethernet failure for 10 min | active Ethernet, link on and current primary external probe on for 5 min | Yes |
| reserve_unavailable | active Ethernet, link on and current primary external probe on, with LTE unavailable (explicit off) for 10 min | fresh LTE on for 5 min | Yes |
| router_observability | expected RCI/router observations absent or failed for 15 min | valid telemetry for 5 min | Yes |
| reserve_active_unconfirmed | active LTE, cause unconfirmed, for 10 min | Ethernet restored or verified cause for 5 min | No |
| probe_degradation | ICMP failure for 10 min or >=20 min observed failure within 1 h | healthy for 10 min and <10 min failure within 1 h | No |

Fresh WAN transitions are diagnostic history. Short failovers do not open a
badge candidate. No grouping is done based solely on concurrent timestamps;
a future production contract must join power and network incidents only
with explicit proof of common cause. Stable identity is retained while an
episode is open in this in-memory prototype. Candidate count is local to
this module and not the HA/iOS count.

## Verification

Run the pure unit tests with `python -m unittest discover -s tests -p
test_network_monitor.py`. Test scenarios cover absent/unqualified/duplicate
probes, conflicting or stale/future reports, outage/recovery, partial evidence,
gaps, short and long failovers, loss of reserve, observability and rolling
probe failures. Historical replay assumes a regularly sampled state timeline,
not actual repeated report timestamps; excluded from public artifacts
because deployment-specific source IDs and telemetry are private.

## Stage 2a — observation boundary and HTTPS diagnostic

A native HA Scrape entity can test an external HTTPS resource independently
of ICMP. Its exact expected title `Success` maps to a timestamped positive
report; unavailable, unknown, unexpected content and failed scraping map to
unknown, never to negative connectivity evidence. Use the actual report
timestamp, not the time when the observer reads the entity. Before qualifying
a source, verify route, TLS, response and cadence on the live host. Scrape
may poll too slowly for the 90-second freshness budget, so a separate direct
probe with explicit status and transport-error reporting is still required
for complete outage detection. No live entity IDs or private history are
included here.

`NetworkObservation` is a standalone explicit finite-duration observer,
with an exportable checkpoint (mapping, deadline, revision, open episodes,
bounded closed history and WAN transitions). It preserves episode IDs on
restore, rejects malformed or incompatible checkpoints and resets pending
confirmation, rolling evidence and source freshness. It automatically
pauses at the deadline; stale or missing Scrape results cannot open or
resolve an outage. The checkpoint format is not yet a registered HA store.
Atomic file persistence, HA adapter, administrator lifecycle and a direct
probe with proven route/cadence remain prerequisites for release. No HA
runtime imports this module, no production registry/count or delivery is
called, and nothing changes panel geometry or version.

## Stage 2b — HA observation runtime (candidate, off by default)

Two admin-only websocket commands, `nikas_notifications/network_shadow_get`
and `nikas_notifications/network_shadow_configure`, expose only the separate
observer. First configuration requires revision 0, explicit entity mapping
(ping, router, Ethernet, LTE, active WAN, Keenetic entry ID, primary target
1.1.1.1, secondary_qualified boolean), and finite duration 1–10080 minutes.
The qualification flag must remain false until real source and route review;
pause before changing it, then restart confirmation. No other source mapping
can change in the same journal. Existing episodes and history survive pause,
reload and restart. Missing/corrupt initialized storage fails closed.
The dedicated versioned atomic file is separate from other centre storage,
with revision check, readback and initialization marker. Recent direct probe
diagnostics (up to 2880) and bounded episode/WAN history are stored.

A dedicated aiohttp client performs an exact fixed Apple HTTPS request every
60 seconds while enabled, verified TLS, no environment proxy, credentials,
cookies or redirects, 10 s total timeout and 16 KiB response bound. HTTP 200
and an exact Success title are positive evidence; connection failure/timeout
are observed inability to reach this target, not proof of WAN/provider fault;
TLS, HTTP, content ambiguity are unknown. No user URL is accepted. This does
not prove a physically independent route or exclude transparent interception:
qualification is an explicit administrator decision after live acceptance.
The current standalone Scrape diagnostic is positive-only and not a direct
runtime source. RCI quality uses Keenetic beta076 coordinator's actual
rci_telemetry_received_at and last_update_success; failed/unavailable data
with no authentic timestamp remains unknown, never observer-stamped. Entity
reports use last_reported, not last_changed or observation time. No source
updates are requested, no services called, no mobile delivery, no normal
registry/count, no version or UI changes. Before production acceptance,
validate the exact mapped sources, primary target, route and freshness in HA,
and compare live probe diagnostics with source history.
