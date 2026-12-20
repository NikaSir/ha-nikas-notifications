# Power incident rules — offline pilot

This is stage 1: a transport-free assessment library and regression tests.
No existing service, config flow, registry, UI, device or notify integration
is modified. The new module is not imported on HA setup. No release or live
activation is implied. The generic adapter must receive explicit, verified
entity mappings; no site-specific identifiers are committed to this repository.

## Provisional policies

- Phase loss: a meter phase-alarm and corroborated measurements, two distinct
  source samples. The exact meter-specific lost-phase evaluator must be validated.
- Input voltage: existing LIDER classification (significant below 135 or above
  265 V; emergency below 125 or above 275 V); output significant below 205 or
  above 235 V, emergency below 198 or above 242 V. These are existing panel
  categories, not electrical protection settings. Significant: two minutes and
  two source samples; emergency: two genuine source samples. A return to the
  normal band must be confirmed before closing (two minutes/two samples).
- UPS: only fresh, connected and post-interruption samples. Battery, explicit
  Fault Mode and verified loss of expected output are separate candidate rules.
  No standby/shutdown inference. Reserve 30% urgent / 20% critical while
  discharging; recover only at >=50% in line mode (provisional). Runtime estimates
  and raw diagnostics are not asserted as faults. Actual input/output bounds
  and expected-power context must be checked before live activation.
- Telemetry: 15 minutes uninterrupted known bad OR at least 30 minutes known bad
  in an hour. Recovery: 10 minutes uninterrupted known good AND less than
  15 minutes known bad in the hour. State sampling at <=60 seconds; >90-second
  gaps break continuity. Unknown gaps never accrue failure time.
- Unknown breaks pending confirmation but does not close an episode. Distinct
  source samples are required, not scheduler ticks. Group only independently
  evidenced dependencies, not near-simultaneous event timestamps. Unknown
  causal mapping remains independent. Severity changes do not add a count.

## Follow-on before activation

1. Validate source mappings, cadence/age and phase loss calculation; implement
   a normalized HA state adapter including the UPS awaiting-new-sample flag.
2. Persist candidate timestamps/active identities and explicit resolution
   evidence; preserve existing registry schema and outbox until a reviewed
   protocol extension is ready. Restart reconciliation must not infer closure.
3. Add a dry-run mode separate from active registry and badge; verify history
   replay, clock gaps, correlated and independent failure, stale data and
   restart. A physical fault must never be closed by missing or cached data.
4. Integration tests with HA, migration and existing Water Treatment regression,
   then explicit approval for deployment and later notification enablement.

Tests: `python -m unittest discover -s tests -p test_power_monitor.py -v`.

## Stage 2: opt-in shadow runtime and persistent candidate registry

The centre now hosts an isolated observation subsystem. Its default state is
disabled; no mapping exists until an HA administrator explicitly configures
it. A 60-second reader reads existing entity states only. The regular centre
registry, normal get API, count, badge, summary, services and outbox have no
dependency on this subsystem. Its count is an **experimental candidate count**,
not the badge number. Storage uses a separate private, atomically written
ledger; a corrupted or missing initialized ledger is shown as unavailable
rather than treated as zero. Restart/pause retains open incident IDs and the
rolling telemetry window, re-establishes freshness and pending confirmations
from scratch. Only confirmed phase loss + the corresponding phase input
deviation can group, with episode-linked evidence retained across unknown
periods. UPS and downstream correlations stay independent until actual mapping
and causation are validated.

An administrator can use WebSocket `nikas_notifications/power_shadow_get`
to inspect state; `nikas_notifications/power_shadow_configure` accepts
`revision`, boolean `enabled`, and for initial enable a `mapping` dictionary:

- `grid`: `online`, `phase_alarm` (binary sensor IDs),
  `inputs` and `outputs` (objects of sensor IDs with keys a/b/c),
  `phase_loss_below_v` (null until verified from the meter source; this
  disables only the phase-loss incident, not voltage surveillance);
- `ups`: one to eight stable user-defined keys, each with `cloud`, `stale`
  (binary sensor IDs), `sample_time`, `mode`, `output`, `charge` (sensor IDs).
  The timestamp entity must implement Stark beta013 snapshot attributes.
  `awaiting_new_sample` true is unverified even if the mode says line_mode;
  output/charge must agree with the snapshot and vendor sample must advance.

The first mapping must consist of distinct existing entities. No entity is
selected by name inference. Mapping changes are rejected for the pilot to
avoid implicitly resolving or reidentifying saved incidents; pause/resume uses
the existing mapping and current revision. Disabled observation does not report
a candidate count, retains incident records, and performs no sampling/writes.
The API is admin-only and not exposed as a delivery service.

Input voltage freshness uses direct HA report age <=90 seconds; output
controls <=300 seconds (read-only pilot estimates, not device clock evidence).
Meter connectivity/phase alarm template levels are corroborated with live
voltage reports; the unchanged template timestamps are not voltage samples.
Stark vendor samples must be post-start, no older than six minutes, and live
fields must not predate the sample. Unknown or absent required telemetry after
a six-minute startup grace accrues an observation-quality problem, never
inferred equipment failure; actual live samples are still required for
equipment recovery. Thresholds, sampling and mapping require live acceptance.

**Not implemented**: production incident promotion or shared-registry
resolution evidence contract, iOS routing for power incidents, verified
UPS-to-phase causation and actual meter-specific phase-loss threshold.
The shadow ledger intentionally cannot write to the production registry.
The earlier stage-1 follow-on steps remain applicable to promotion.

For a finite observation, pass duration_minutes (1–10080) at enable. The persisted UTC deadline stops sampling and preserves the candidate ledger even after restart; 2880 minutes = 48 hours. No notification or badge action occurs on expiration.
