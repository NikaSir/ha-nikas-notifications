# NikaS notification contract v1

Accepted pilot: one shared Home Assistant centre; four water-treatment filter conditions, one salt attention condition, and the selected water-treatment update. The badge counts unresolved episodes. Reading, acknowledgement, snooze, deletion, skip, source absence and delivery failure never resolve an episode. A resolution needs persisted domain evidence. Production delivery defaults OFF.

## Wire protocol

All actions are in domain `nikas_notifications`. Producers never import centre modules.
`register_source` takes `source={domain, instance_id}`, `source_session` (new UUID per producer load), optional `runtime` (below); response `{accepted, lifecycle_cursor}`.
`sync_source` takes:
- `schema_version: 1`, `source`, `source_session`, `revision` (integer > previous within this session), `catalog_version: 1`, `complete: true|false`;
- `observations: [Observation]`;
- `transitions: [{transition_id, lifecycle_seq, observation: Observation}]`, an ordered continuous source lifecycle stream starting after the returned centre cursor; duplicates must have identical content.
For a batched full reconciliation, set optional `replay: true` on every batch. Non-final batches must have `complete: false` and no final observations; the centre persists them in a separate staging area and returns its durable cursor without changing live episodes. The final `complete: true` packet atomically applies the entire staged stream plus the final observations. Registering again returns the staged cursor. Delivery is paused and the public count is unknown until the final snapshot; there is no intermediate historical badge or alert. Single-condition `report` is an ordinary non-replay envelope.
Response: `{accepted: true, duplicate: bool, lifecycle_cursor: int, count: int}`.
`report` uses the same envelope with one `observation` and `complete=false`.
`acknowledge` and `snooze` take `episode_id`, `condition_revision`, `profile_id="owner"`; snooze additionally takes `minutes` in `[1,1440]`.

Observation:
`object_key, condition_key, state(active|inactive|unknown), quality(verified|stale|unavailable|invalid), category(maintenance|update), severity(info|warning|urgent|critical), title, message, facts(dict), observed_at(aware ISO UTC), valid_until(aware ISO UTC|null), condition_revision(nonnegative integer), url(relative HA path), resolution(optional)`.
Resolution:
`kind(filter_replaced|salt_checked|update_applied), evidence_id, source_revision(nonnegative integer), evaluated_at(aware ISO UTC), subject_id, details(dict)`.
Resolution is a producer attestation, not a centre claim to have measured physical maintenance. The centre requires verified inactive state and the correct evidence kind for the registered condition. Old evidence cannot close a later episode. The producer owns chronological validation.

Runtime:
`domain, instance_id, process_session, load_generation, version, fingerprint, verified, loaded_at`.
The process session comes from shared `hass.data.setdefault("nikas_notifications_process_session", uuid4().hex)`, not from persistent storage. Load generation equals producer source_session.
A runtime attestation is accepted for update resolution only after live source registration in this HA process, a matching currently loaded config entry and exact target build fingerprint. Persisted attestations are history only until revalidated.

## Identity, persistence and replay

Problem identity is the centre instance + source + object + rule. Episode UUID changes only on a genuine resolution followed by a new occurrence; first verified active also creates an episode even when prior history is unknown. Separate assessment, episode lifecycle, acknowledgement, snooze and transport.

External producers use their actual HA config entry ID. The internal update adapter belongs to the persistent centre ledger; its source identity survives removing and re-adding the centre's HA config entry. A new config entry must not duplicate an unresolved update or erase its episode. A previously saved sole internal source identity is retained.

Apply unseen ordered transitions and final observations atomically. Missing records even in a complete snapshot become unknown; they never resolve. Sequence gaps reject a whole packet. Preserve source sequence and evidence with the producer journal. Retain all source transitions for the first pilot; maximum 4096 per producer, and never discard silently. Runtime publication revision is not maintenance journal revision.

Source session retirement rejects old-session packets. Same session/revision with different content is an error. Every accepted centre mutation is saved and verified before acknowledgement and before effects. Failed/corrupt storage keeps the last valid state unavailable; no silent empty registry and no badge zero. No secret tokens or private home inventories in code/docs.

## Water rules

Objects `main, ferrostop, softening, postcarbon`, condition `filter_maintenance`: existing `warning/due` -> active; `warning/urgent` severity. Resolve only from persisted replacement evidence and valid recalculation.
Object `softener`, condition `salt_attention`: `check/low/empty` is one episode. Resolve from a suitable persisted enough check; no inference from topup, service, regeneration or settings.
Legacy history has no invented evidence/time. A day-only record does not establish order within that day. A check explicitly performed now may carry its recorded UTC instant; a historical enough check before the newest low never resolves.
Late replacement may prove an intermediate healthy cycle and a new due condition; send inactive+active boundaries atomically, without old acknowledgement.

The baseline for a volume replacement must be explicitly confirmed by the user. A numeric cached water reading alone is not verified freshness. Use the actual timestamp companion sensor for diagnostics, not a guessed TTL. A verified subsequent sample at/after the maintenance record may establish the current volume; unsupported/unknown/reset values keep the case open. Time-only evaluation is independent of meter quality.

Opening a volume warning/due is separate from proving resolution: it does not require newly recorded replacement evidence. The current reading and timestamp must be valid and follow the saved installation. For a legacy record with only a date, a same-day sample cannot establish order and stays unknown; a sample on a later local calendar day may support the initial assessment. Exact new evidence uses its recorded instant. Baseline confirmation remains required for resolution.

## Updates

Pilot config selects a real update entity and the public repository `NikaSir/ha-water-treatment`; never derive entity IDs from displayed names. Current provider is Marketplace in the user's system; HACS support remains conservative.
Open only on verified source `on` with known versions. One condition per registry entity, `update_available`. New target -> same episode. Skip, unknown, disappearance, in_progress ending, downloaded version equality or restart alone never resolve.
Exact target build identity comes from the repository's `custom_components/water_treatment/notification_build.json` at the offered ref via HTTPS GitHub API; bound response size, timeouts, cache per target, no version ordering. Producer embeds the same deterministic fingerprint at module import and validates package files in executor during startup. An attestation must match the current process/load generation; no disk-only claim.
Only when installed==latest==saved target, in_progress is false, fresh loaded runtime matches expected fingerprint and the source is loaded may an update_applied attestation close. Unknown mapping or changed/withdrawn target retains the case with a clear reason.
The registry provider and its HTTPS GitHub `release_url` must map to the configured repository. A version coincidence in another update entity cannot use the water producer's runtime as proof. Entity-registry UUID survives entity_id renames; when no registry record exists the actual entity_id is a conservative fallback and runtime resolution is unavailable until the mapping is known.

## Delivery and UI

One pilot profile `owner`. Delivery and native HA notifications default false. UI explicitly selects an existing notify.mobile_app action; require badge ownership acknowledgement before enable. Changing delivery settings does not remove open episodes.

Persist outbox before submission. Sequential dispatch per receiver; recompute absolute badge before each send. Drop superseded unsent alerts. Explicit failures retry after 30/120/600 seconds (maximum 3 retries); timeout or crash during submission -> unknown, no claim of display and no blind alert retry. Absolute badge reconciliation may be retried.
Persist random recipient/episode/revision-scoped action tokens, expiry 7 days. Only acknowledge/snooze, never resolve/install/restart. Validate token scope, expiry and current episode/revision; repeated use is idempotent. Redact tokens from UI/logs/diagnostics.
One HA persistent summary notification is optional; dismissing it does not mutate the ledger.
Four tabs: Внимание / История / Доставка / Настройки. Route `/dashboard-nikas-notifications`, parent `/home/overview`. Canonical NikaS shell v2.2/navigation v1.3, host menu button, title parent navigation, fixed header/footer, single content scroll/zoom region. Full UI and integration versions.

WebSocket:
- `nikas_notifications/get`: authenticated read of public snapshot.
- `nikas_notifications/acknowledge`: episode_id, condition_revision (admin).
- `nikas_notifications/snooze`: same plus minutes (admin).
- `nikas_notifications/settings`: expected `revision` and `settings` (admin).
Settings fields: `delivery_enabled, ha_notifications_enabled, badge_owner_confirmed, notify_service, update_entity_id, update_repository`. A missing field leaves prior value. Settings revision is centre-wide and stale writes are rejected.
Snapshot: `ready, error, revision, count, problems, history, deliveries, sources, settings, notify_services, update_entities, integration_version, ui_version`. Problem fields include `episode_id, condition_revision, source, object_key, condition_key, title, message, severity, assessment, quality, opened_at, url, acknowledged, snoozed_until`.
No graph or UI action fabricates actual delivery/read status. Observed phone tests remain a separate acceptance stage.
