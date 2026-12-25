# Wave 2 follow-up verification

25 December 2026 · [Issues #14–#26](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/labels/Wave%202)

The 13 GitHub assignments and their acceptance criteria matched the [implementation review](wave-2.md). The follow-up rechecked the delivered workflows on isolated databases with the production Angular bundle. The [redacted results](wave-2-qa-results.json) identify the code revision, individual tests, additional cases, branch coverage, startup times, browser versions, fixture digest, split comparisons and feed timeline.

## Findings and retests

| Issues | Reproduction | Fix and regression evidence |
| --- | --- | --- |
| #16, #17 | Submit a reading with a nested Boolean flag, then the same signal and time with a numeric 1 instead of true. The original import treated the second row as a duplicate. A numeric value could also satisfy a Boolean operating condition. | Context comparison distinguishes Boolean flags from numbers recursively. Reordered object keys and equivalent numbers retain their meaning. The [import test](../backend/tests/test_assets.py) checks both one batch and a subsequent import, the review flag and the original stored observation. |
| #21–#23 | Start two jobs on the same asset. Simultaneous starts produced duplicate required status changes and a 409 on acknowledgement. With staggered jobs the first completion could restore service while another job was still active. | The generator and server now use the same work timeline. Starts and completions at the same instant count together. Availability changes once per transition. Shared downtime stops usage, and replacement resets only the affected component. [Generator tests](../backend/tests/test_simulation.py) cover simultaneous, staggered, back-to-back and split intervals. [API tests](../backend/tests/test_simulator_api.py) reconcile each batch with exactly one published status transition. |
| #14, #15, #18, #21 | Adding equipment and a signal outside the frozen fixture could change the set of channels used to validate a reservation. | Slot validation checks all active channels of the bound parents against the frozen manifest. Independent master equipment remains visible to its authorized users. The integration test rejects an extra component on a bound parent and verifies 118 readings plus two gaps on the first June 1× batch. |
| #15, #19, #25 | Admin changes emitted master resource names while operational screens subscribed to the parent asset. A planner could keep seeing the old list until manual refresh. | The audit retains the original resource. A scoped change event identifies the affected parent. The [browser test](../frontend/e2e/equipment.spec.ts) creates and renames an asset in an independent admin session. In each browser the planner saw both updates within five seconds per save while retaining an unsubmitted filter. |

## Workflow checks

- **Fixtures and controls.** Each of June, land-extra, factory, air and marine was checked with authorized API calls and the actual simulator client logic against the protected test service. At 1×, 2× and 4× the run advanced by two, four and eight hours. Each committed sequence matched the worker checkpoint. The test verified pause after reconnect, channel counts, expected gaps, rebuilt state, integrity and foreign keys.
- **Measured scenarios.** The [standalone scenario drill](../scripts/verify_scenarios.py) builds a fresh June manifest. For S01–S14 it compares three speeds against 72 continuous hours with additional manual and work boundaries. All 42 comparisons matched the ordered readings, gaps and status changes. For S02–S05 it checked the crossing and preceding operating-hour sample at all five durations and four severity settings, covering 80 combinations. A second run using an earlier June seed produced the same report.
- **Permissions and recovery.** The suite retested scoped lists, profile revision and role restrictions, denied direct requests, replay keys and version conflicts, cursor catch-up, hidden tabs, reload failures, staged data, lease expiry, crash boundaries, temporary storage errors, CLI and browser resets, archive integrity and old-session rejection.
- **Regression check.** The earlier 195 Python, 27 Angular and 51 browser cases were matched by name to the new JUnit records. Both Node checks ran again. The 11 new Python cases and an additional case per browser bring the total to 289. The suite passed the contract, production bundle, traceability and calculation coverage checks. The assessment module exercised all 20 branches.
- **Final database.** Each browser confirmed one reset on the disposable test home. After shutdown, all three backups verified and the fourth distinct run was paused at the June origin. The database held 12 assets, 24 components, 60 signal channels, 84,960 observations, 12 projected states and zero pending tasks. SQLite integrity and foreign-key checks passed.

## Live feed and timing

The standalone feed run reached readiness in 15.576 seconds. It committed 20 two-hour batches within 60 seconds, exceeding the minimum of 18. During a deliberate feed interruption the API still returned the authorized asset list and the loss-of-contact indicator crossed ten real seconds. Pause kept the clock fixed. Reopening took 4.779 seconds and retained the run identity and checkpoint. After resume, 21 contiguous batches reconciled with 2,478 new observations, 42 explicit gaps and 21 completed worker tasks. Each valid reading retained its own hourly receipt boundary.

The integrated CLI checks recorded 20.448 seconds for a fresh start and 9.226 seconds on reopening. The browser home was ready in 20.534 seconds. These observations supplement the [earlier measurements under concurrent load](wave-2.md#integration-and-recovery-observations). They do not establish a release performance baseline.

## Reproduce

Run on a prepared Windows checkout. Use a different unused loopback port if needed. The verification runner supplies its own disposable home for the reset tests. Run the cadence drill separately so the build and browser workload cannot affect its timing.

```powershell
.\.venv\Scripts\python.exe scripts/verify.py --port 18774
.\.venv\Scripts\python.exe scripts/verify_scenarios.py
.\.venv\Scripts\python.exe scripts/verify_feed.py
```

## Limits of the evidence

The [host](runtime.json) has two physical cores and 8 GB RAM. The packages ran offline while the network adapter remained enabled. The Firefox run used Playwright's browser. Independent human acceptance, Firefox ESR, physical disconnection and the release performance round on the specified hardware remain separate checks. Later phases supply live anomaly and forecast decisions, production job commands and end-to-end journey outcomes. These are tracked in the [original matrix](wave-2.md#boundaries).
