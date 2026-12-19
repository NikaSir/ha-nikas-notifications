# NikaS Notifications Pilot Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development or superpowers:executing-plans with tests before feature code. The user accepted the design and requested implementation; do not repeat design approval.

**Goal:** Deliver a tested, installable centre and a compatible water-treatment producer.
**Architecture:** Pure durable registry, HA adapters/storage and outbox; optional integration-owned producers; deterministic build proof for update resolution. Reconcile snapshots and lifecycle transitions atomically, then deliver absolute count.
**Tech Stack:** Python compatible with HA 2026.11.0; actual HA tests on Python 3.14; unittest/pytest; standalone JavaScript and canonical NikaS shell.
**Spec:** docs/notification-contract.md.

## Global Constraints

- Badge decreases only with verified resolution; acknowledge/snooze/skip/unknown never resolve.
- No live HA mutations, notifications, restart, merge or release in this implementation stage.
- Code and examples contain no private household config entry IDs, push service names, tokens or webhook secrets.
- New integration/UI version 0.1.0-beta001; minimum HA 2026.11.0 (actual runtime tested). Water integration/UI next version 0.2.0-beta008; recheck current HEAD before publishing.
- Water base d4835b5f70d2ec4ea703a1d67a6d5deb21feea43, beta007, baseline npm run check PASS (76 Python / 43 form / 31 overview).
- Optional centre must not block successful maintenance writes or equipment operation.
- Follow the exact wire and frontend contract in the spec. Existing Water histories, retry IDs and retrospective records remain intact.
- Isolated locations only; no implementation on main. Distinct workers own distinct files/repositories; no shared index commits while other changes run.

## Review Focus

1. Silent persistence failure/corruption must never acknowledge a resolution or emit zero.
2. Lifecycle gaps, replay, initial active, historical replacement and stale action tokens must preserve episode boundaries.
3. Day-only salt chronology and cached/unchanged meter samples must not produce false resolution.
4. Downloaded update target is not applied runtime; prior process/load attestations are invalid.
5. Settings/read failures, empty bootstrap and panel collisions must leave a usable truthful UI.

## Task 1: Centre registry and durable runtime (root)

**Files:** create custom_components/nikas_notifications/{protocol.py,registry.py,storage.py,coordinator.py,const.py,__init__.py,config_flow.py,services.yaml,strings.json,translations/ru.json,translations/en.json,manifest.json}; tests/test_registry.py, test_storage.py, test_ha_runtime.py.
**Interfaces:** register_source(data, source, session); apply_packet(data, packet, now) -> candidate/result; public_snapshot(data,...); async coordinator commit copies then verifies persistence.
- [x] Write failing tests: initial active count1; duplicate remains1; ACK/snooze remain1; inactive without evidence remains1; matching evidence resolves0; repeat remains0; unknown/missing remains1; stale session/revision and gap reject unchanged; active-inactive-active yields new episode and same final count.
- [x] Run tests and record red before code.
- [x] Implement validators, state machine, source lifecycle cursor and storage transaction.
- [x] Add failing storage/runtime tests: failed save keeps memory; corruption blocks reset; restart restores ACK/snooze; stale UI revision rejected; admin validation; service response after save.
- [x] Implement integration bootstrap, actions and WebSocket; register panel/API before first storage failure; singleton setup/unload cleanup.
- [x] Run actual HA runtime tests and complete suite; local commit.

## Task 2: Water producer and maintenance evidence (delegated independent repo)

**Files:** modify filters.py, migration.py, __init__.py; create notification_model.py, notifications.py, notification_build.json, _notification_build.py; extend build script with deterministic fingerprint; minimal existing main-filter form confirmation; tests/test_notification_model.py, test_notifications.py and existing store/form tests. Update version contract files and docs.
**Consumes:** exact register_source/sync_source wire from spec, no Python imports from centre.
**Produces:** five conditions; persisted evidence and lifecycle_seq/transitions in envelope notifications section, same verified save as maintenance; optional async publisher after commit.
- [x] Fail tests on missing evidence/journal sequence and duplicate operation_id, write failure, settings-only inactive, low/empty enough chronology, late replacement, full replay and no-centre mode.
- [x] Implement pure evaluator and evidence capture without changing existing domain thresholds or old logs.
- [x] Treat current salt inspection as explicit now only when UI sends performed_now=true; old clients/day-only data remain conservative. Include a performed_now boolean in the check UI tied to today's selected date; record time only for explicit now.
- [x] Main-filter form visibly shows baseline and requires baseline_confirmed for volume verification; old API writes remain valid but do not fabricate verified evidence. Preserve every existing form draft/retry behavior.
- [x] Subscribe after store ready to meter state, discovered timestamp companion (constant verified real ID may stay in this existing repository only), local calendar day, centre ready/reconcile, with full cleanup. Publication failures never undo committed maintenance.
- [x] Add deterministic build manifest generator and capture imported fingerprint at bootstrap. Validate files off loop. Register runtime only after successful setup; centre independently verifies loaded entry.
- [x] Run npm run build/check/browser with new tests and verify old 76 tests; prepare isolated local commit/report. No push/merge/release by worker.

## Task 3: Centre panel and release scaffolding (delegated, owned frontend files only)

**Files:** frontend/src (or existing kit-style src), frontend production bundle under custom_components/nikas_notifications/frontend; panel.py, panel_manifest.json, panel_contract.json, brand icon, scripts/build.mjs, scripts/check*.py, .nikas-ui-standard.json, package.json, frontend tests/browser tests; generic README and docs describing UI.
**Consumes:** exact WebSocket snapshot/actions/settings from spec. Do not edit backend files owned by Task1.
- [x] Add functional JS tests against a fake HA bridge: rendering unknown/ready, one episode severity change, ACK/snooze calls, stale settings conflict, saved draft preservation and no resolve button.
- [x] Implement four tabs and deterministic production build using current canonical kit; include two full versions, accessible states and safe text rendering.
- [x] Register static/panel before data reads; honor ownership/collision/unload. Panel should remain visible with storage error.
- [x] Check production bundle in required five viewports/sidebar states with synthetic data; record screenshot observations locally, not physical iPhone.
- [x] Emit scripts/readme and exact test report. Do not commit while root backend work is running; root owns final git commit.

## Task 4: Update adapter, delivery and integrated tests (root after wire exists)

**Files:** updates.py, delivery.py, diagnostics.py, tests/test_updates.py, test_delivery.py, test_pilot.py; deployment/acceptance docs and CI.
- [x] Fail tests for skip/off, in_progress failure, target succession, unknown source, same downloaded target without runtime, stale runtime, exact manifest mapping and loaded runtime.
- [x] Implement a selected update entity adapter with bounded HTTPS GitHub manifest resolution and cache. No silent default to HACS; record platform Marketplace/HACS/other.
- [x] Fail outbox tests: persistence-before-send, coalesced absolute badge, resolved/superseded job cancellation, bounded explicit retries, timeout/boot unknown, token duplicate/expiry/wrong episode, delivery-disabled no outbound call.
- [x] Implement optional HA persistent summary and mobile actions; actual notify calls only through configured existing action with explicit enabled and badge ownership.
- [x] Run a synthetic full pilot using the real centre and producer contract: 3 ->3 ACK ->2 confirmed replacement; crash/reload replay; no notifications delivered to user's phone.
- [x] Run complete suites and independent final diff review, fix actual findings with regression tests.
- [ ] Package installable centre and water change; prepare reviewable branch/PR when supported and authorized. Do not merge or install.
- [ ] Refresh latest KB versions and append accepted design, exact commits/tests, limits and next step preserving all newer history.

## Rulings

- User's «Принято. Продолжай» accepts v0.1 and pilot, authorizes implementation. It does not authorize merge/release/live HA deployment.
- Fresh HA reads show actual update provider Marketplace 2026.11.0, not HACS. Keep applied-build proof generic and never parse a HACS-only release_summary.
- Elehant timestamp sensor advances even when reading.last_reported does not. No arbitrary timeout from recorder frequency; require explicit baseline confirmation and post-maintenance sample for volume resolution.
- Root implements coupled centre state/runtime. Water and panel are independent delegated changes with exclusive ownership; final integration review remains required.
- New centre is a new isolated local repository; remote creation is separate. Water uses a linked feature worktree.

## Implementation status — 09.11.2026

Implementation and independent review are complete. Final centre suite: 197 passed including the two actual producer/centre scenarios. Water producer PR #9 is a draft with three successful checks; its remote tree matches tested local source exactly. Package identity and final canonical KB persistence are recorded outside this source snapshot when the archive is built; see docs/verification.md and the canonical project journal. No release, merge or live installation occurred.
