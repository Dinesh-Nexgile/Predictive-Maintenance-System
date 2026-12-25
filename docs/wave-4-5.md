# Wave 4 and Wave 5 verification record

These changes extend the Windows V3.2 synthetic demonstration from the Wave 3 baseline `607571b`. All rehearsal databases, accounts, archives and model files stay outside Git. The replay programme distinguishes the statistical path from the registered trained release. These checks do not establish readiness for real equipment.

## Traceability

| Ticket | Implementation and verification |
| --- | --- |
| [#41](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/41) | The pure capacity functions in `pm.readiness` and input queries in `pm.capacity` handle local day boundaries, returns, unknowns, dated minima, scoped overlays and distinct parents. `test_operations.py` checks North at 9/10 and the 7 versus 8 proposals. |
| #42 | `pm.alerts` manages priority, ownership, acknowledgement, planned work, duplicate handling, refinement and closure. `test_alerts.py` checks independent drivers, both statistical and model arrival orders, preserved initial evidence, review deadlines and replay. |
| #43 | `pm.recommendations` links observed evidence and immutable versions to an approval or override. `test_alerts.py` exercises a changed recommendation, invalid override, competing decisions and forced rollback during job creation. |
| #44 | The alert queue, detail, charts and comparison editor keep the decision snapshot and changes visible. `wave4.spec.ts` and `maintenance.spec.ts` cover allowed roles, failures and live editing. |
| #45 | `pm.resources` handles crew, stock, deliveries and reservation release. `test_scheduling.py` races the last unit and crew slot, checks hidden competitors and verifies late receipt reactions. |
| #46 | `pm.scheduling` and `pm.planning` evaluate overlapping stops, preparation, finish deadlines, unknown inputs, service windows and minima without reserving a hypothetical plan. The scheduling tests cover deterministic ranking and multi-day constraints. |
| #47 | `pm.bookings` confirms, flags and revises bookings with physical supply checks under the same write lock. The scheduling tests cover concurrent submissions, shared stops, history, exceptions and transaction failures. |
| #48 | Planning inputs, candidate comparison, calendars and conflict review consume the generated contract. See the [maintenance screen guide](maintenance-ui.md), `wave4.spec.ts` and `maintenance.spec.ts`. |
| #49 | `pm.jobs` enforces assignment and work transitions. Job completion records findings, service interval, check and optional costs atomically. `test_jobs.py` checks effective versus recorded instants, immutable prior rows, unknown costs and retries. |
| #50 | `pm.subsystems` records independent status and as-of corrections. The job tests cover expiry, mismatched self-test references, profile-specific evidence, calibration checks and quality dispositions. |
| #51 | `pm.verification` evaluates evidence by service epoch. Job and pipeline tests cover the first four samples, the fifth eligible sample, mismatched operating conditions, continuing warnings, inspection follow-up and stale backfills. |
| #52 | Technician editors retain drafts across version conflicts and display current checks and earlier corrections. The [June guide](june-rehearsal.md) documents the service and review flow. |
| #53 | Scoped summary and projection endpoints expose current, dated and per-component evidence. The operations and job tests verify 70% with a 7/2/1 split, partial scope, distinct parents, separate confirmed work, outstanding issues and observed downtime. |
| #54 | `pm.finance` and `pm.costs` price a common scope using immutable versions, recorded charges, projected substitutions and interval unions. Operations and cost input tests cover a 120/480 minute example, negative and partial differences, currency, recorded zero, nulls, conflicting edits and replay after revocation. |
| #55 | The readiness page separates actual status from daily availability, exposed parents and subsystem evidence. `wave5.spec.ts` and `operations.spec.ts` exercise the denominator, keyboard navigation and failed refreshes. |
| #56 | The comparison page provides scoped assumptions, calculation and version-pinned snapshots. The same suites cover field errors, authorized writes, reader restrictions, negative benefit and unavailable lines. |
| #57 | The PM history resolver joins scoped identifiers to the generic audit store. Operations, scheduling and job tests exercise revoked access, totals, cursors, original and revised dates, approver, reason and correction versions. See the [operations guide](operations.md). |
| #58 | `june_journey.py`, `june_compare.py` and the opt-in June browser scenario exercise the primary flow, delayed entry and follow-up. See [evidence and independent presenter checklist](june-rehearsal.md). |
| #59–62 | `domain_journey.py` covers supplementary land, factory, aviation and marine installations. See [case IDs, inputs, rejected choices, service outcomes and controls](domain-rehearsal.md). |
| #63 | `verify_matrix.py`, `verify_trained_matrix.py`, `matrix_report.py`, `verify_scenarios.py` and `test_matrix.py` cover catalogue binding, application-service replays, qualification and evidence reconciliation. |

## Installation and contracts

The existing maintenance migration already defines bookings, revisions, work, costs, model decisions and audit data. The implementation uses those tables and existing append-only records. Updated fixture inputs apply on fresh installation or an authorized fixture reset. Back up any existing run before following the reset guide. No script in this verification procedure resets an operator's home.

Regenerate the checked-in [OpenAPI description](../backend/openapi.json) using `python scripts/openapi.py`, then run `npm.cmd run generate` in `frontend`. The [root instructions](../README.md) describe the pinned Windows preparation. Use the project's Python interpreter for all commands. The standalone verification checks require disposable, previously unused output paths.

## Repeating the evidence

```powershell
python scripts/verify.py --port 18791
python scripts/verify_scenarios.py
python scripts/verify_feed.py
python scripts/verify_matrix.py .artifacts/formula.jsonl
python scripts/verify_trained_matrix.py .artifacts/registered.jsonl --home <stopped-model-home> --seed 731905 --replay-seed 831905
python scripts/matrix_report.py .artifacts/review.jsonl .artifacts/formula.jsonl .artifacts/registered.jsonl
```

Run the physical feed timing test alone. The replay matrix instead advances synthetic time in two-, four- and eight-hour steps. The runner creates temporary seeded databases, isolates cases with transaction rollback, checks both clocks on imported evidence and computes every hourly frame. Formula replays persist production decisions at transitions. Trained functional replays run the registered production policy at every step. Full worker, API, approval, job and reset checks are separate journey runs. A matrix run identifier identifies a single isolated trial. It is distinct from the fixture's database run identifier.

The matrix reports first confirmation, actual threshold observation and the end of the batch when a user could first see the warning. A first visible warning at or beyond crossing counts as a miss and has no credited lead. The measurement and decision digests omit generated row IDs. For each duration they must agree across all three speeds. Use `--profile L01 M01` or `--category directional` to split the formula work. Never combine duplicate partitions, differing revisions or model campaigns.

The trained runner checks the registered manifest and evaluation report, copies only that candidate into a temporary model directory and enables only qualified versions inside that temporary database. The independent replay checks both drivers at all durations against a distinct seed. A normal healthy model assessment and a missing-input abstention are functional tests. Only an actual supported confirmation with a selected model forecast counts as a successful independent trained demonstration. Exit status 2 indicates outstanding blocked cases or review. Status 1 denotes a failure.

## Remaining release checks

The release evaluated with seed 731905 qualified A02, L02 and M03. All three demonstrated an independent known confirmation and a selected regressor on seed 831905. Fifteen eligible functional checks passed. The remaining 17 qualification rows, 17 independent demonstrations and 85 trained functional cases are blocked. This includes L01, M01, A04 and N03, so trained journey repetitions cannot be credited. Keep the failed gates and model policy intact. A different campaign requires independent evaluation and a separate report.

An independent presenter must repeat the June walkthrough twice. A maintenance reviewer must review the fixture results, discrepancy retests, catalogue digest and matrix. The automated operator is not a signatory. The facility exchange, delayed supply demand review, scoped report exports and release rerun remain assigned to the subsequent phases specified in the issues.


## Recorded replays

The [compact synthetic matrix](evidence/wave-4-5-matrix.jsonl) contains 580 distinct case IDs and 580 distinct trial IDs. It retains the transition count and digest for each executed case. Reproduce it with the report command above and `--compact`. The formula run was launched from the development working tree based on `607571b`, before an implementation commit. Its build field identifies that base. The later trained run also records a hash of the Python sources. Re-run on the actual release commit for sign-off.

| Path | Cases passed | Blocked | What was checked |
| --- | ---: | ---: | --- |
| Formula functional | 100 | 0 | Healthy, disconnected, progressive, inspection and corrective service |
| Directional | 40 | 0 | Primary and alternate for each revision |
| Untreated duration | 300 | 0 | Five horizons per profile at 1×, 2× and 4×. All 100 speed groups matched. No missed warning. |
| Registered functional | 15 | 85 | Five cases each for A02, L02 and M03 |
| Qualification | 3 | 17 | Frozen gates applied separately to 20 profiles |
| Independent trained demonstration | 3 | 17 | Confirmation and genuine model selection on separate inputs |
| **Total** | **461** | **119** | **No failed or omitted rows. Independent review remains open.** |

The [domain trial record](evidence/domains.json) contains twelve distinct passing intervention and ownership cases and six matched intervention and untreated pairs. Each M01, A04 and N03 pair had its first user-visible batch at 14:00 India time on 3 June and an observed crossing at 06:00 on 1 July. This gives 664 calendar hours of usable warning. The earlier event times alone would give 666 or 667 hours. The report preserves the two clocks separately. The initial A03 rehearsal remained blocked until its observation schedule was corrected. Its original record remains alongside the retest.

The [June comparison](evidence/june.json) includes run and checkpoint IDs, an evidence digest for each branch and the matched observations from two service-level runs. In Chrome 159.0.8154.113 a separate three-context browser replay started from the prepared decision point. Planner, technician and leader verified availability of 9/10, 8/10 and 9/10, a single 125,000 paise parts line, 180 observed minutes, 600 assumed minutes and 420 estimated minutes avoided. The incomplete cash difference remained unavailable. The corrected finding and its predecessor were linked. SQLite integrity and foreign keys were checked after completion. That browser replay does not supply an independent presenter's signature.

The release blocks L01 on precision and false warnings, M01 on paired lead, A04 on paired lead and the upper coverage bound, and N03 on the lower coverage bound. A02, L02 and M03 produced genuine model forecasts in the primary progressive runs. The remaining profiles use the documented fallback where applicable. The release matrix records the individual blocked reasons.

### Scenario coverage

The standalone S01–S14 comparison uses 72 hours, all three speeds, forced boundaries, 60 signals and threshold samples at each duration and four severities. `test_matrix.py` independently runs S01–05, S07–09 and S14 through ingestion and decisions, including the falling-pressure bounds, separate overlapping faults and an explicit review action with 19 steady points. The missing-channel mask, 118 accepted readings plus two gaps, unit validation, replay and overlapping-writer rejection are covered by the simulator, ingestion and ledger suites. The remaining scenarios use recorded work events, the two June outcomes, overdue forecast checks and service epoch tests.

### Defects and retest record

- A booking for an auxiliary unit suppressed exposure on an unbooked component. The readiness calculation now checks each early forecast and includes completed outages on the relevant dates. See `test_operations.py` and `test_pm_f07_a1_assignment_effective_interval_replay_and_costs`.
- Unknown charges could suppress projected substitutions. The cost calculation keeps measured effort and zeros, uses a supplied projection for an unknown amount, and leaves unavailable rates partial. Nine cost input regressions exercise that distinction.
- Restoring a comparison could leave the editor on another version. The selection, period and checked parents now come from the snapshot. A comparison cannot be reopened mid-save. Decision history discards a cursor when filters change and displays previous command fields for corrections.
- A planner could compare windows against the previous assignment version while the refresh was pending. The assignment response now supersedes older reads. The browser rehearsal also encountered a real correction conflict during reassessment and preserved the entered values for review.
- The initial shell route count and the generated traceability list were stale. The role test now checks both history URLs and the reviewed route register includes the new page. An early browser fault injection raced the initial data load. It now waits for the cost library before simulating the refresh failure.
- Concurrent replay and build jobs exceeded the local demo startup budget. The initial regression run recorded the timeout. The normal startup limit is unchanged. The diagnostic browser run used a separate disposable home with a longer startup allowance. Hardware timing and the normal verification suite are measured separately.


### Automated verification on Windows

- The clean production build and 59 Angular tests passed. The backend passed all 330 collected tests with the normal demo startup limit. The readiness calculation exercised 22/22 branches, scheduling 45/48 and cost arithmetic 40/40. CLI startup and reopening took 34.389 and 12.025 seconds on that run. The separate route register check reconciled 115 entries.
- A later focused property run found a medium-severity interval union bug at the Unix epoch. The three intervals in minutes relative to zero were [−1, 0), [−2, −1) and [−3, 0). A previously merged endpoint of zero was treated as missing. That yielded four minutes for a three-minute outage. The fix treats only a missing endpoint as uninitialized. A permanent Hypothesis example and a separate check of all 91,389 multisets of one to four positive-length intervals with integer endpoints from −4 through 4 matched independent minute sets.
- After that fix the 29 affected job, operations and cost input tests passed with strengthened permission and subsystem assertions. Branches exercised were 34/36 in capacity, 21/22 in finance, 22/22 in readiness and 40/40 in costs. The full 330-test run preceded that final localized change.
- A standalone physical feed run committed 19 batches in the first minute against the minimum of 18. It verified 21 batches through interruption and resume, 2,478 observations and 42 explicit gaps. First startup took 31.619 seconds and reopening took 5.834 seconds. The feed loss and paused-clock checks passed. SQLite reported `ok` with zero foreign-key violations.
- In the first browser sweep the keyboard test navigated back before the service calendar had been entered. Three engines returned to the account page. Firefox also sent a refresh while the reviewer view was settling. The tests now wait for the calendar heading before navigating back, check the enabled refresh button, and observe the failed request when injecting a network outage. The diagnostic run preserved the original production bundle so separate local login-screen edits do not change the release under test.


The final full Playwright rerun passed all 78 tests, 26 per browser, in 8.8 minutes. The production build was exercised in Chrome 159.0.8154.113, Edge 159.0.4402.78 and Firefox 162.0.1. The combined quality check passed for all three JUnit reports, the coverage file and the 115-case register. This validates automated coverage. The separate model and independent review gates above still apply.
