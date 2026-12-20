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
