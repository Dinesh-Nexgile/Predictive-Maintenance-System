# V3.2 release decision · 26 December 2026

**HOLD** for both the full demonstration and the formula-only rehearsal. This is an engineering decision under [#86](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/86). No product approval, independent retest or presenter signature is recorded. The evidence is synthetic and covers decision support. It cannot establish real equipment performance or authorize automatic maintenance changes.

The working tree extends `b10b250`. See the [delivery order](delivery.md) for all 86 tasks, [criteria](acceptance.json) for the 440 individual checks and [source requirements](traceability.json) for the PM, demo and extension IDs. The tracker showed #1–40 closed and #41–87 open at collection. The tracker was left unchanged. Prior-build measurements and development reruns remain separate from a frozen acceptance round.

## Handoff snapshot

The [current diagnostic record](evidence/final-round.json) covers the packaged build. Its 76 Angular tests and two tooling checks passed. At the requested cutoff the last automated round was still running. Its full backend and browser results were pending. The last completed suite passed 440 backend cases, including all 26 automated PM examples, 76 Angular cases and 143 of 144 browser cases. The one contrast issue was fixed and the focused test passed in all three browsers. These numbers refer to distinct runs. Check the final diagnostic seal before attributing a complete pass to the packaged build.

## Current release blockers

The packaged source and compiled client have build ID `aa752319bee75273dfd4f0e50685a89e5a74d9af189f8a94a4c53e6a71931570`. Verification used a separate copy to prevent simultaneous edits to the login screen and two browser tests from changing the tested files. Subsequent login edits remain in the shared workspace. This package uses the previously frozen sign-in screen, with the synthetic label visible there. A fresh install starts with formula forecasting. The package contains no trained estimator, account file or runtime database.

| Decision area | Evidence and reason for the hold |
| --- | --- |
| Trained coverage | Only M01 qualified in campaign 731906. The other 19 profiles and 133 trained rows remain blocked. J1, J3 and J4 each need two qualifying trained runs. The full path requires all 20 active, eligible revisions in one campaign. |
| Performance [#82](benchmark.md) | The host has two physical cores and 8,379,490,304 bytes of RAM. The packaged build's short check began with 9,669,943,296 bytes free. The minimum is four physical cores, 16 GB RAM and 10 GB free. The earlier sustained test also missed timing and continuity limits. Repeat on a qualifying, isolated target with a witness. |
| Recovery [#83](recovery.md) | The current build passed 48 service tests covering ten fault cases. The Chrome journey recorded 136 requests, all on the local origin. Restore returned 84,960 readings, zero sessions, a clean integrity check and no foreign-key errors. Physical network isolation and an independent witness are still missing. |
| Review [#84](release-round.md) and [#85](presenter.md) | Firefox testing uses the Playwright engine. Firefox ESR, manual UI and PM examples, role feedback, independent retests and presenter walkthroughs remain outstanding. The formula sheet has 349 review entries. The full sheet has 805. |
| Approval [#86](release-round.md) | The earlier hardware and journey records belong to another build. The final suite is diagnostic. Formal acceptance requires one clean ordered round and decisions from QA, maintenance, the presenter, engineering and product. |

### Performance and journey record

The [sustained run](evidence/extended-timing.json) used `921d80c9f306c332b9565290ecee5025a189f9f743045965b294f0c7c391ea41`. All five starts and five resets were within budget. The slowest took 18.39 and 13.46 seconds respectively. Twenty exports contained 1,000 verified rows each. Nearest-rank p95 was 1.71 seconds and the slowest took 6.53 seconds. The ledger reconciled 2,867 intervals and 1,376,160 signal slots. All five sessions ran for 1,800 real seconds at 4?. Only sessions three and five met all per-session gates.

| Session | Intervals | Worker p95 (s) | Slowest refresh (s) | Observed result |
| --- | ---: | ---: | ---: | --- |
| 1 | 496 | 5.49 | 10.33 | Missed heartbeat, worker and refresh limits. Incomplete memory and queue sampling. |
| 2 | 581 | 2.21 | 5.53 | Missed heartbeat and refresh limits. |
| 3 | 600 | 1.61 | 4.02 | Passed session checks. |
| 4 | 591 | 1.75 | 9.06 | Missed heartbeat and refresh limits. Incomplete memory and queue sampling. |
| 5 | 599 | 1.75 | 3.46 | Passed session checks. |

Treat the continuity failures as a high-priority unresolved performance finding. To reproduce, use the five-session command in the [timing guide](benchmark.md). Compare each heartbeat gap, sampling interval and rendered assessment with the corresponding commit. The longest observed gaps in sessions one, two and four were 11.11, 16.51 and 11.44 seconds. The measurements do not establish a unique cause. Free disk space fell to 9.09 GB during the fifth session. The subsequent packaged build has only a short probe, with a 7.17-second start, an 11.42-second reset and one 1.32-second export.

All eight formula cases on the earlier build passed. J2 first warned by formula, selected a trained forecast at approval and reached verified closure twice in 107.69 and 107.88 seconds. It recorded both detectors, five verification samples and readiness of 4/5 during work and 5/5 afterward. Each run generated a separate report. Six trained cases remained blocked. These observations retain their original build IDs.

### Changes after the sustained run

A clean directory exposed a Ruff import-order error because the first launch creates a folder named runtime. The project now explicitly identifies the local runtime module for import sorting. On the next build 440 backend and 76 Angular tests passed. The browser run recorded 143 passes and one failure. Chrome reported a contrast failure on the Continuity toolbar during import lookup. Holding the request open reproduced 60% opacity on disabled actions. The correction uses opaque foreground and background colors. All three focused browser retests passed with the accessibility scan enabled. See the [before and after record](evidence/contrast-retest.json). Independent retesting remains open.

## Evidence by handoff

| Wave and issues | Implementation and observed scope | Remaining verification |
| --- | --- | --- |
| 1–2 · #1–26 | [Foundation and feed audit](wave-1-5-audit.md) covers authentication, scoped grants, migrations, audit history, equipment, sensor ingestion, run control and reset. The later restore regressions include the playback and report tables. | Repeat the prepared installation and upgrade path on the disconnected target. Check supported browser versions, including Firefox ESR. |
| 3 · #27–40 | [Forecasting and qualification](wave-3.md) and the [report comparison](reports.md) preserve the frozen evaluation and stress sets for two independent seeds. | On seed 731905 only A02, L02 and M03 qualified. The other 17 and all four primary journey models remain blocked on that campaign. Seed 731904 qualified L02, M01 and M04. Never pool the seeds to claim coverage. |
| 4–5 · #41–63 | [Operations and scheduling](wave-4-5.md) and [handoff checks](wave-1-5-audit.md) cover decisions, work, stock and crew, approvals, evidence, readiness and costs. | Repeat the equipment, duration, speed and untreated controls on the release build and inspect the dependent reports. |
| 6 · #66–68, #64, #69, #65 | [Scoped report snapshots, PDF and CSV](reports.md) feed the [supervised journeys](playback.md). All 13 providers have paired format tests. The two locked campaigns each reconciled 1,600 test parents and 800 separate stress parents to a 20-profile CSV and a 206-page PDF. | Repeat the four journey pairs per applicable method with an independent presenter. Retain missing trained runs as blocked. |
| 7 · #70–81 | [Plan and resource comparisons](options.md), [review, recurrence and continuity](operator.md), [site exchange](site-exchange.md), [five-asset evidence](evidence/exchange.json) and [route inventory](route-matrix.md). Tests use scoped sessions, invalid payloads, replay, stale proposals, competing versions and on-disk SQLite. | Recheck the whole workflow with each role in the independent review. Include stale and recovered groups, historical values and report scope. |
| 8 · #85, #82–84, #86 | [Operator](operator.md) and [presenter](presenter.md) procedures, [23 decisions, 13 risks and 12 reduced controls](demo-limits.md), [timing](benchmark.md), [recovery](recovery.md) and the [release procedure](release-round.md). | Qualifying target measurements, witnessed physical isolation, uncoached guide trials, manual screen and requirement review, independent defect retests and dated owner decisions are outstanding. |

## Follow-up on 26 December

The [issue review](evidence/issue-checks.json) lists the ordered dependencies, related test files and guides for each of the 86 tasks. The 440 published acceptance entries matched the local checklist. Tracker #87 adds five coordination checks. Issues #9 and #84 share a further eight feature exit checks. A test file reference identifies where to look for coverage. It cannot certify a manual observation.

The [prospective evaluation](evidence/qualification-731906.json) used 8,800 new synthetic parents. Validation now respects onset and the time an alert becomes visible. Perturbations are balanced across roles in the main partitions. Registration and loading recheck the gates and paired comparisons. The two contradictory registration examples failed before the fix. All 21 focused checks passed afterward. Copies of the two older registrations retained their original 40 decisions. The [automated peer review](evidence/independent-automated-retest.json) and [archived journey review](evidence/playback-retest.json) are separate from human sign-off.

Only **M01** qualified on seed 731906. All ten combinations of driver and duration selected a trained result in the separate 831906 replay. The 140-row trained matrix recorded seven passes and 133 blocks. No other profile in this campaign is authorized for activation. The CSV and 206-page PDF reconciled against the independently recomputed outcomes. Keep the old campaigns separate.

The factory run with M01 originally selected a formula at the first warning. At that checkpoint there were only two distinct supporting observations. The supervised driver now checks one further interval if a third observation is pending, urgency and timing allow it and there is no gap. The first regression attempt still missed warnings that occurred inside the just-published batch. The follow-up checks the whole interval and limits this comparison to a single transition. High urgency, overdue dates and insufficient lead leave the existing decision path intact. This is a medium-severity presentation issue. The detector thresholds and confirmation requirement did not change.

The first Chrome recovery test for the reviewer encountered a response from a previous screen while loading the next screen. The test now releases that document before waiting for a fresh response. The focused Chrome rerun passed all eight tests. A relative model home also caused the journey harness to fail its artifact path checks. The runner now expands relative paths while retaining symlink checks. Both findings affected test execution. They did not grant access to protected records.

## Earlier development results

Build `663f93eb9325fd015b82343d066d23196a9a6d07a3d24b1c479db3a171057673` has 400 files in its manifest. The [automated results](evidence/wave-8.json) retain suite checksums and the matching tests for every named PM example. The [trial record](evidence/trials.json) separates interim builds, failed attempts, retests and blocked controls. The [journey matrix](evidence/playbacks.json) covers each fixture, seed, digest, method, run, report and outcome. Raw logs, requests and databases stay in the private working directory.

* The complete backend rerun passed 427 tests with branch collection. All 26 named PM examples passed across 29 test functions. Manual review is open for each. Scheduling covered 46 of 48 branches. The other ten required calculation modules covered every branch. The OpenAPI comparison, production Angular build, local asset check, two tooling tests, 76 Angular tests, Ruff and strict type checks on the Wave 6–8 browser specs passed.
* The three browser engines passed 120 workflow tests and 21 screen tests. Each screen test checks 24 PM and administration routes for one of seven roles, including denied navigation, cold data failures, protected content, synthetic labeling and browser storage. The default viewport was 1366 × 768. Chromium tests used installed Chrome 159 and Edge 159. Firefox used Playwright 162. The [browser fixture](../frontend/e2e/fixture.ts) checks for external requests, unexpected HTTP failures, console errors and page exceptions. The keyboard path starts with username, Tab, password and Enter. Playback uses Space to consent and Enter to start and download.
* The 1× baseline took 360.19 seconds for ten simulated days, with 120 commits and 120 processed intervals. The separate feed process committed 20 batches in the first minute. After interruption and restart it reconciled 21 batches, 2,478 readings and 42 explicit gaps. The paused clock, integrity and foreign keys passed. Dropping a successful booking response and removing technician assignment paused the factory trial. Fresh checks following reassignment allowed exactly one completion. The automated replay matched.

| Presentation | First run (s) | Repeat (s) | Expected and observed |
| --- | ---: | ---: | --- |
| June Quick at 4× | 179.52 | 179.72 | Both within 144–216 |
| June Standard at 2× | 300.36 | 299.66 | Both within 240–360 |
| June Technical at 1× | 900.27 | 900.30 | Both within 720–1,080 |
| Factory Standard | 107.76 | 107.63 | 4/5 during work, 5/5 after |
| Air Standard | 138.16 | 138.22 | 2/3 during work, 3/3 after |
| Marine Standard | 88.75 | 88.95 | 2/3 during work, 3/3 after |

Each June pair ran in Chrome on its own disposable home. Each run reset the fixture, required fresh credentials and consent, reached 9/10 after 8/10 during service and verified the PDF digest. Setup took 10.05–14.02 seconds per reset. Active time excludes setup. The separate matrix checks deterministic replay through the API with a real worker and SQLite. Its June pair was accelerated. The other three pairs used real-time feed intervals. The eight formula rows passed with five verification samples each. Eight trained rows are blocked. Presenter review is pending for every applicable row.

That build?s **15-second diagnostic** had one prepared start of 7.14 seconds, one reset of 9.62 seconds and one verified 1,000-row export of 0.87 seconds. Five 4× batches reconciled all 2,400 slots. The measured batch p95 was 1.23 seconds. The slowest visible refresh took 1.82 seconds. Peak resident memory was 1,144,655,872 bytes. Queue depth peaked at one and returned to zero. This sample is too short for #82.

That build?s #83 drill passed 48 service tests, including ten fault scenarios, and the Chrome journey. Its 137 observed browser requests stayed on the local origin. The restored database had 84,960 readings, a new run ID, zero sessions, no foreign-key violations and the original fixture and history digests. A clean rebuild check passed. The physical isolation check remains blocked. The full browser rerun passed 47 cases on each of the three engines. The focused tests and earlier suites overlap. Do not add their counts to the final suite totals.

The development checks ran separately from the formal #82 → #83 → #84 sequence. The decision tool correctly withheld approval. The unfilled review sheet and missing formal suite evidence remain visible in the local decision record. Running the automated suites outside that sequence cannot supply a signed release round.

## Findings and retests

The following fixes have automated coverage. Independent retests remain open. Retain original failures with their follow-up checks.

| Severity | Reproduction and impact | Fix and regression |
| --- | --- | --- |
| High | Restore with a worker lease on a committed batch or a frozen report. The pending work could disappear. | Preserve committed work and clear stale claims. See [lease and revision tests](../backend/tests/test_release_recovery.py). |
| High | Restore while a producer has reserved an interval without publication. The pending reservation could block the run. | Discard the unpublished stage and queued control. Verify the published boundary and a usable paused source in the [restore tests](../backend/tests/test_release_recovery.py). |
| High | Restore a snapshot with active playback. The script could appear to retain its authority after sessions were invalidated. | Pause at restore and require renewed consent. The [recovery cases](../backend/tests/test_release_recovery.py) check the run and sessions. |
| High | Change booking dates on the same booking, release required stock or substitute an override for verification. | Re-read booking, crew, stock and completion evidence at the action. Verify [playback boundaries](../backend/tests/test_playback_fences.py). |
| High | Revoke the report requester's scope during file verification. | Recheck current authorization before delivery. Exercise [report ownership and integrity](../backend/tests/test_reports.py). |
| Medium | Interrupt a site upload response and retry. A retry could be treated as a new submission. | Retain the command key for an unchanged submission. Check [upload and retry](../frontend/e2e/insights.spec.ts) and [stored observations](../backend/tests/test_insights.py). |
| Medium | Read the export host before its data arrives or submit a future fault timestamp in a test. | Wait for the host and current form state, assert the invalid timestamp rejection and advance the synthetic clock before submission. See [reports](../frontend/e2e/reports.spec.ts) and [insights](../backend/tests/test_insights.py). |
| Medium | Start a 4× feed immediately after cold launch. The first batch took 5.16 seconds while loading SciPy. | Load the trend estimator before the initial worker pulse. The [first-claim regression](../backend/tests/test_worker.py) failed before the fix and passed after it. The repeat probe gave 1.45 seconds p95, then 1.23 on the latest build. |
| Medium | Repeat timed presentations after accumulating archives. The default 15-second action timeout interrupted resets of 17.18 and 19.45 seconds. The first timing series had two passes and four setup failures. | Use the 20-second reset budget and record each reset. Read security and model metadata from one snapshot. Skip retention scans until eviction is possible. [Retention tests](../backend/tests/test_db_maintenance.py) check verification before eviction. All six [timed tests](../frontend/e2e/playback.spec.ts) passed on rerun. |
| Medium | Run coverage and browser suites concurrently on this host. CLI startup timed out once in a run with 407 passes. | Isolate the [launcher tests](../backend/tests/test_demo.py) without changing the timeout. All three passed. The complete serial backend repeat passed, including startup and reopening. |

## Release conditions for the earlier development build

The development machine reports two physical cores and 8,379,490,304 bytes of RAM. The stated minimum is four physical cores, 16 GB of RAM and 10 GB of free space. A short probe does not establish any of the five sustained 30-minute results or the 20-export percentile. Earlier [timing failures](playback.md#verification-record-for-this-checkout) remain in the record. A loopback-only browser trace cannot attest to physical disconnection.

There is no waiver for the missing evidence. Freeze a new reviewed build after changes. Use the [ordered round](release-round.md) and retain the failures. Record a separate manual outcome for every PM example. Require a clean complete repeat, independent retests and the named signatories. Keep the tracker open through the final product decision.
