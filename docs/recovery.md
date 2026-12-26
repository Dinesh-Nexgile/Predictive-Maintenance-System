# Recovery and isolation drill for #83

Run this after the [benchmark](../scripts/benchmark.py) has released the machine, on the same frozen build. The [driver](../scripts/verify_recovery.py) shares the benchmark lock. It creates a new evidence folder, private pytest databases and a temporary demo home. There is no argument for an existing demo home. The storage test injects an out-of-space error immediately before replacement. It never fills the volume.

## Operator procedure

1. Prepare the Python environment, the production frontend bundle and an installed Playwright browser before isolating the machine. Close other suites. Record the frozen build identifier, reviewer, date, machine, operating system and browser in the release record. Use a fresh evidence directory for every attempt.
2. For witnessed release evidence, the local operator disconnects external networking while leaving loopback available. Keep it disconnected through the final restore. Supply `--disconnected` only after checking the isolation. The command does not change or inspect the machine's network settings. A loopback request trace alone cannot establish disconnection.
3. From the repository root, run the following with the candidate identity and witness name replaced.

   ```powershell
   .\.venv\Scripts\python.exe scripts/verify_recovery.py --build "<frozen-build>" --out .artifacts/recovery-01 --browser chrome --reviewer "<operator>" --disconnected
   ```

4. Preserve `recovery.json`, `recovery.xml` and `browser.json` together. Verify the SHA-256 values recorded for the XML and browser logs. A failed browser may produce only a partial log. Keep the failure record and rerun into a new folder after correcting the defect. Do not publish local credentials, authentication headers or raw database files.
5. The reviewer repeats the affected tests independently on the fixed build and records their outcome, evidence location and any remaining discrepancy. Release review requires the other Wave 8 gates as well.

For development checks, omit `--disconnected` and add `--services-only` to leave the CLI and browser journey unrun. Omitting only `--disconnected` runs the browser with origin checks and leaves the physical isolation gate blocked. Exit codes are 0 for all checks passed, 1 for a failure and 2 for incomplete evidence. The execution record distinguishes failed, blocked, passed and not run. A reviewer name identifies the operator of this attempt. Independent verification needs a separate record.

## What each check establishes

The [process tests](../backend/tests/test_release_recovery.py) run the API and feed client in one expendable interpreter and stop it with an immediate process exit at each barrier. They reopen the same file through the demo startup preparation routine and a fresh application instance. They use a real SQLite transaction and worker effects. The separate [browser drill](../frontend/e2e/recovery.spec.ts) uses the normal CLI to run all three services, stop them, verify projections, restore the original clean archive, and verify projections again.

| Fault or boundary | Expected observation and evidence |
|---|---|
| Exit after reservation | The run token survives. The client can finish the original interval. |
| Exit inside acknowledgement before commit | The interrupted import is staged. No new readings, publications or clock advance leak out of the failed transaction. |
| Exit after commit before receiving acknowledgement | The durable receipt can be recovered even after clearing the response cache. Exactly one import, commit and publication survive with unchanged decision IDs. |
| Last-slot reconciliation | The first two hours cover 60 signals at two instants. The set of 118 unique observations plus two explicit gaps equals all 120 promised slots. Projection rebuild reports no differences. |
| Exit during reset | A verified archive survives before promotion. A successful retry increments the run counter, changes UUID, revokes both sessions and rejects an old worker even with the same task ID. |
| No space during reset and corrupt archive | The existing database remains paused and usable. A second verified archive remains available. SQLite integrity and foreign keys are checked again. |
| Reverse order import | Import the same 118 observations in both orders. Compare ordered observation, asset state, forecast and inference digests and roll back each transaction. |
| Restore committed work | The new run processes a claimed batch once and renders a queued report against its frozen snapshot. A newer queued revision takes precedence over the running revision of the same resource. |
| Restore an interrupted stage | Drop its unpublished import and obsolete pending command. Reject the old acknowledgement and permit one fresh interval. |
| Restore active playback | Pause and sign out. Reject resume without renewed consent. Keep prior actions and the verified source archive. |
| Missing model | [Model serving tests](../backend/tests/test_model_serving.py) remove a private activated model file and check the independent formula and missing-artifact reason. The decision test checks explanation and fallback evidence. |
| Final resource race | [Booking tests](../backend/tests/test_scheduling.py) race two requests for the same final resource. Only one can reserve it. Verify no partial losing writes. |
| Late evidence | [History tests](../backend/tests/test_insights.py) check the earlier service epoch, review denominator, prior approval and schedule. |
| June browser and CLI restore | The planner authorizes J1 and completes approval, service and verification. Record the actual inference methods and PDF digest. Browser page requests must stay on this demo's loopback origin. Verify the restored fixture digest, history digest, clock, readings, decisions, sessions, UUID and paused state. |

The driver stores per-test elapsed time in seconds. Fault observations include duration to the injected exit or failure where measured, plus the relevant run, checkpoint, counts, checksums and integrity checks. Browser logs retain request method, origin and local path, excluding query strings, headers and bodies. A formula-only journey cannot satisfy a trained-model requirement. Use the qualification suite for trained-model evidence.

## Development discrepancies

These were reproducible from private snapshots with `python -m pytest backend/tests/test_release_recovery.py -k restore`. The restore code was corrected in [backup.py](../backend/aimi/core/backup.py). The [database guide](database.md) covers operator-visible behavior.

| Severity | Reproduction and failure | Regression check |
|---|---|---|
| High | Claim an accepted batch, queue a report, then back up and restore. Both pending effects disappeared. | `test_restore_resumes_claimed_batch_and_frozen_report` |
| High | Pause with a staged batch, then back up and restore. An extra staged import remained and prevented a fresh start. | `test_restore_discards_unpublished_stage_and_queued_control` |
| High | Back up and restore an active supervised script. The stored playback still appeared to run after sessions had been revoked. | `test_restore_pauses_playback_until_new_consent` |

The local pre-fix evidence is `.artifacts/recovery-before.xml`. On 26 December, all 30 tests in the recovery and database rerun passed, including the three defects above (`.artifacts/recovery-after.xml`). Two further checks passed independently for reverse import order (`.artifacts/prior-recovery-order.xml`) and pending revision deduplication (`.artifacts/prior-recovery-versions.xml`). These development checks do not establish an independently witnessed offline release run.
