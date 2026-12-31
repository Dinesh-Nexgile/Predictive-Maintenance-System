# Running and recovering the simulator

## First run

Use the [prepared offline checkout](../README.md). A fresh home contains the [June fixture](fixtures.md), generated local accounts, history through 1 June 2026 at 06:00 Asia/Kolkata, and a paused clock. An ordinary stop and start keep the same run ID, committed observations, speed and processing checkpoint. Keep the home, archives and `demo-accounts.txt` private.

1. Sign in with the planner account for both June groups. Open **Equipment**. Check the simulation panel, the current time and the two groups. Inspect a component before starting.
2. Select **Start**. At 1× the feed asks for two simulated hours every three real seconds. A full June batch accounts for 120 slots on 60 channels, including 118 readings and two explicit gaps for LV-05. At 2× and 4× the maximums are four and eight hours. Delays and business boundaries can shorten a batch. The feed waits for the worker before advancing again.
3. Select **Pause**. An owned interval finishes first. A pending control remains visible until its boundary. Resume to collect more evidence. If another user has changed the run, inspect the refreshed version before trying again. The service only accepts one pending control at a time.
4. **Pause at story steps** uses the June LV-07 pump as the initial focus. Starting or resuming an explicit scenario selects that component. The worker remembers the first visible alert and the decisions, booked starts and completions already encountered. Resume explicitly after a hold. When multiple jobs overlap on one asset, the first start records unavailability. The asset stays stopped until all active jobs end, including a handoff at the same instant. Only the repaired component advances its service epoch. The simulator never fabricates an alert, decision, start or completion. Later workflows supply those records.
5. Read-only operational accounts see status for their permitted scope. A whole-run change requires control of every affected group. Administrators with reset permission use **Settings → Check reset status**. That view exposes state, permitted targets and concurrency metadata without observations, fleet details or operational polling.

Synthetic observation and receipt times use the run clock. Session expiration, service contact and leases use real elapsed time. A running feed with no contact for ten seconds shows **Feed not responding**. Continue to inspect recorded evidence. Check the service account and its grants, the local processes and free disk space. Stop and reopen the same home to reconnect. A missing or inactive service account cannot advance the clock. Keep generated credentials out of logs and command lines.

## Switch or repeat a fixture

Cancel leaves the current run untouched. Confirming **Reset demo** archives the whole database, replaces the run and signs everyone out. The standard local demo prepares grants for every synthetic fixture. A planner with a customized scope can load the fixtures covered by their grants. A reset administrator can switch to the others. Playback and Model Visualization show progress during the reset and reopen after the next sign-in. The available fixtures are `june`, `land-extra`, `factory`, `air`, `marine` and `all-equipment`. Use `all-equipment` to advance every category together with the Equipment simulation. Guided playback uses the individual June, Factory, Aviation or Marine fixture. To reset or switch from PowerShell, stop the instance first. Choose one of the two middle commands and enter the authenticated operator's password when prompted. Use the same `--home` on all commands for a custom home.

```powershell
.\.venv\Scripts\aimi.exe demo stop
.\.venv\Scripts\aimi.exe demo reset --username pm_planner --confirm
.\.venv\Scripts\aimi.exe demo prepare --fixture factory --username platform_admin --confirm
.\.venv\Scripts\aimi.exe demo start
```

A reset refuses an owned interval. Let the feed reconcile it, then pause. During replacement new requests receive 503 `DEMO_RESETTING`. The coordinator drains existing requests, locks the worker and freezes the prior run. It verifies a local archive, builds a separate database, verifies the fixture, audit, run number and empty task and session tables, then swaps it into place. Five verified archives are retained. The replacement starts paused with a new UUID and an incremented run number. Users, roles, prior grants and revocations, and settings survive. When an administrator first introduces a synthetic group, eligible original demo role accounts receive its corresponding grants. Check customized grants before presenting.

If the reset is interrupted, inspect the current run after signing in again. Verify local storage and the archive before retrying. An old session or command cannot write to the new run. Follow [database recovery](database.md) to recover from a verified archive. A restore rotates the run identity. Replaying business behavior requires the same fixture, seed, profile and script revisions, and the same authorized actions at the same synthetic instants.

## API handoffs

Paths below start with `/api/v1/pm`. Use the [reviewed schema](../backend/openapi.json) and the [platform request rules](platform.md). Send the session cookie, CSRF token and an idempotency key on mutations. For run commands pass `run_id` and `expected_version` from the current status. Use the quoted current version as `If-Match` for mutable controls and reset. Scenario commands match the scenario version in that header. Preserve the original request when retrying a lost response. Changed content under the same key or a stale run requires a fresh read.

| Operation | Purpose |
| --- | --- |
| `POST /runs` | On a clean seed supply fixture, seed, bound profile IDs and script digest. Use confirmed reset on an occupied home. |
| `GET /runs/{id}` and `GET /runs/{id}/events?after_seq=0` | Inspect scoped scenario state and ordered events. Event history requires both control and history grants. Use the returned sequence for the next page. |
| `POST /runs/{id}/scenarios` | Bind a component, profile, S01–S14 code, valid channels, variant, duration in days (7, 14, 30, 60 or 90), severity (0.25–2) and future offset-aware start on an hourly boundary. An occupied channel returns 409. |
| `POST /scenarios/{id}/commands` | Start, pause, resume or stop. Stop is terminal and leaves the last physical state in effect until service or reset. |
| `GET /feed`, `POST /feed/start`, `POST /feed/pause`, `PUT /feed/speed`, `PUT /feed/pause-points` | Inspect status and submit controls. Use `speed` of 1, 2 or 4 and a Boolean `enabled` for story pauses. Start also resumes a paused clock. |
| `GET /updates?after=…` | Visible operational pages poll every three seconds. Start without a cursor. Reuse the returned cursor only in that session, scope and run. On `reload` fetch the authorized view again. Hidden tabs catch up on return. Background refresh does not prolong the session. |
| `POST /feed/reset` | Supply `confirm: true` and optionally `fixture`. Discard client data and credentials on success. |
| `GET /feed/checkpoint` and `POST /feed/next` | The scoped ingest service alone needs the feed execution grant. Request the next sequence after the previous worker checkpoint. A response without a reservation means wait. |
| `POST /readings` and `POST /assets/{aid}/availability` | Stage a complete reservation using the same run, version, sequence and lease token. Include explicit gaps. Submit only required recorded work transitions. [Ordinary imports](equipment.md) use the same normalization. |
| `POST /feed/batches/{seq}/ack` | Supply the import ID, token, digest, expected, received, missing and exclusive end instant. The server compares the authorized slots and statuses before one transactional publication. |

A reservation covers a half-open interval. Splits at manual, story and work boundaries carry the unused portion to the next request. The owner can recover an open reservation after interruption. The 60-second lease rotates expired tokens without advancing the clock. The digest binds the scenario revision, rows, gaps and statuses. Until reconciliation, staged material is private. A successful acknowledgement publishes readings, status, counts, receipt, clock and a worker task together. The durable receipt handles identical retries even after the normal 24-hour response cache expires. Compare `committed_seq` with `processed_seq` to distinguish publication from completed assessment.

## Repeat the fault and cadence checks

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_simulation.py backend/tests/test_simulator_api.py
.\.venv\Scripts\python.exe scripts/verify_scenarios.py
.\.venv\Scripts\python.exe scripts/verify_feed.py
```

The second command builds a temporary June fixture and compares the readings, gaps and work transitions for S01–S14 across 72 hours, three speeds and split intervals. It checks the crossing and preceding sample for each supported duration at four severities. Service cases use recorded-event inputs to test the simulator interface.

The third command needs a built frontend. It creates a temporary instance, measures the first 60 seconds, interrupts its own feed child while the API remains available, reopens the same home and checks pause, timestamps, slot counts and SQLite integrity. Run it separately from resource-intensive suites. The output contains timings and synthetic counts. The full [quality run](quality.md) separately exercises real browser controls and confirmed reset.
