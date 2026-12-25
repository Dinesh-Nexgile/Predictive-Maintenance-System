# Wave 3 verification and release boundaries

This record covers GitHub #27–40 and the P4 and P5 handoff in tracker #87. The synthetic equipment catalogue remains at revision 1. The database remains at schema version 3. The application uses the existing model, result, anomaly, forecast, audit and usage tables. No database migration or model training runs during startup.

## Requirements and evidence

| Issues | Delivered behavior | Main automated evidence |
| --- | --- | --- |
| #27 | Context selection, current directional limits, comparable windows, 4/5 or paired 3/5 persistence, severity, onset, original detector, history, independent drivers and clearance | `test_forecasting.py`, `test_forecast_pipeline.py` |
| #28 | Independent 20–72 point Theil–Sen trends, signed gaps and confidence bounds, earliest complete triple, observed zero and explicit abstentions | `test_forecasting.py`, `test_ml_offline.py` |
| #29 | Local-date mapping, reliable and exhausted plans, preparation lead, earlier deadlines, overdue obligations, version history and planner authorization | `test_forecasting.py`, `test_forecast_pipeline.py`, `analysis.spec.ts` |
| #30 | Per-slice worker sweep, manual and delayed reassessment, epoch isolation, run and input fences, atomic publication, changed-only versions, backpressure and recovery | `test_forecast_pipeline.py`, `test_simulator_api.py`, `scripts/verify_feed.py` |
| #31 | Scoped timeline, forecast comparison, original readings, draft protection and usage planning | `wave3.spec.ts`, `analysis.spec.ts` |
| #32 | Seeded, disjoint equipment partitions, bounded windows, short follow-up, all durations, stress cohorts, locked caches and checksums | `test_ml_offline.py`, two full CLI cohorts |
| #33 | The shared 42-column contract, original units, both clocks, service epochs, aligned slots, paired products, chronological deduplication and support checks | `test_ml_features.py`, `test_ml_offline.py` |
| #34–35 | Exactly three fitted CPU estimators, separate eligibility masks, frozen validation selection and independently bound pooled conformal calibration | `test_ml_offline.py`, `test_model_serving.py`, approved reload probes |
| #36 | Limits and statistics on every sample, three-checkpoint confirmation, joint novelty, contradicted evidence, retained issuance and independent RUL fallback | `test_model_serving.py`, `test_ml_offline.py`, `test_forecast_pipeline.py` |
| #37 | Locked parent outcomes, matched first and later estimates, misses, censoring, classification and per-revision and shared gates | `test_ml_offline.py`, stored evaluation report and outcomes digest |
| #38 | Verified local artifact loading, restricted aggregate metadata, atomic selection, digest concurrency, replay, audit and rollback | `test_model_serving.py`, opt-in administrator browser test |
| #39 | Scoped evidence, feature values and provenance, signed signal substitution, independent rankings, unavailable effects and measured formula bounds | `test_model_serving.py`, five-duration replay in `test_ml_offline.py` and `scripts/verify_models.py` |
| #40 | Model status and accuracy, selection, failed gates and refresh, permission-specific actions, mixed methods and signed effects | `wave3.spec.ts`, `analysis.spec.ts`, opt-in administrator browser test |

The [forecasting guide](forecasting.md) describes the statistical and scheduling calculations. The [operator guide](training.md) gives the generation and evaluation commands. The [screen guide](ui.md) covers navigation, keyboard behavior, authorization and separate administrator checks. All runs use isolated local directories. The application ships without trained test artifacts or sample predictions.

## Trust and decision flow

The stopped CLI fits the model objects, records a local candidate pin outside the bundle directory and verifies the exact serialized bytes against that pin before evaluation. The registered version binds the manifest, artifact and report hashes. A fixed local path, exact environment, class order, schema, profile revisions, calibration and signed-off outcomes are checked before loading the persisted bytes. A deterministic validation probe checks predicted labels and compares numerical outputs to absolute tolerance 1e−9. The service caches one loaded bundle and rechecks identities on disk. Registry refreshes reuse successful smoke checks only when all database pins and artifact file identities still match. Each row is validated against the registered outcome on every request. Activation and inference use the fully verified loader. Access to the database, local pins and model directories belongs to the trusted operator. Keep all three private. A database-only restore requires the matching separately preserved local artifacts for trained operation.

Activation verifies the candidate outside the write transaction. The commit checks the permission, expected active digest, selected rows and file identities. A mixed selection or missing comparison cannot partially activate. Retired versions remain available for rollback. Fixture replacement preserves registrations tied to the same installed revision and digest. Replacing a fixture invalidates sessions and resets operational evidence. A lost artifact degrades health and preserves the independent formula. The Models page reports runtime failures and the worker records an audit notice without exposing asset readings.

The worker prepares scoring on a read snapshot and checks the active version, prior result and file identity at publication. First evidence and confirmation are distinct. Statistical warnings persist independently. A model issue keeps its original hours, issue time and usage until reassessment. Consumed hours are shown separately. A tighter statistical bound triggers review. Model results and forecast versions retain their own evidence. Sensitivities measure the original output minus the output after replacing one signal history with a load-matched healthy reference. Rankings use absolute magnitude and signal code for ties. Effects overlap and do not establish causality.

## Qualification and independent replay

Each run used 4,800 training, 800 validation, 800 calibration, 1,600 test and 800 additional stress histories. The first complete generation and evaluation were repeated with identical data, model and evaluation digests. An early reduced development sample shared some L01 and L03 stream coordinates with that first cohort. Development streams and identifiers are now isolated. Seed 731905 supplied a fresh full qualification after that change.

| Cohort seed | Qualified revisions | Blocked | Calibration parents and ordered rank | Pooled radius | Paired test estimates | Inclusive coverage |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| 731904 | L02, M01, M04 | 17 | 442 and 355 | 61.489 h | 858 | 77.62% |
| 731905 | A02, L02, M03 | 17 | 443 and 356 | 65.734 h | 859 | 80.68% |

Qualification applies only to the exact candidate and profile revision. Only L02 passed in both runs. Combining passing rows across the two releases is prohibited. The second run recorded 960 true positives, 22 false positives and no missed eligible faults. There were 25 unavailable paired estimates and 76 censored histories. Its pooled false-episode rate was 0.116 per 1,000 healthy hours. Qualification uses per-profile rates and all additional checks.

The fresh challenge confirmed 5 unknowns among 200 joint-pattern histories, with 200 healthy controls. It measured 35 unknown episodes versus 45 forest episodes over 448,607 healthy hours. This meets the specified shared novelty gate. The separate stress classification recorded 383 unknown-to-known assignments, following 382 on the first seed. Treat any assigned fault as provisional. These synthetic results do not establish dependable recognition of unfamiliar patterns or fleet-wide readiness.

The following read-only checks use additional seeds after the operator has generated, trained and evaluated both candidates in the same isolated home.

```powershell
python scripts/verify_outcomes.py --home <home> --seed 731904
python scripts/verify_outcomes.py --home <home> --seed 731905
python scripts/verify_models.py --home <home> --seed 731904 --replay-seed 831904
python scripts/verify_models.py --home <home> --seed 731905 --replay-seed 831905
```

The [outcome checker](../scripts/verify_outcomes.py) independently recomputed the detection counts, precision, recall, F1, false episodes, matched lead times, error statistics, inclusive coverage, tolerance and profile decisions from 2,400 recorded test and stress outcomes per run. It checked split sizes, unique parents, the outcome digest and joint novelty controls. It uses the locked evaluation’s shared calibration and integrity decisions. Both CLI evaluations verified their original locks, retained the original results and left 40 registered versions. In disposable copies, the checker rejected a reversed qualification, an inflated coverage value and a modified outcome file.

Each replay used the registered candidates for both supported drivers and all 7, 14, 30, 60 and 90 day histories, one independent clean example per combination. Both produced 30 confirmed cases and 30 selected calibrated forecasts. The checker independently rebuilds live inputs, compares scores with batch inference, runs the trend comparison, applies method selection and checks sensitivity outputs. These positive controls are separate from qualification. They do not upgrade blocked profiles.

## Remaining integration boundaries

The P4 worker exposes ordered hooks for later recommendations, urgency, schedule review and service verification. Operational alert closure and approved work integration require P6 and subsequent services. The P10 report-format reconciliation remains with reporting. No failed gate was relaxed. The required all-profile trained demonstration is blocked while any profile lacks qualifying evidence.


## Local verification procedure

Use the locked project environment and npm cache on Windows. Run from the repository root after setup. The checks here used a separate `.venv-qa` with the same locked dependencies.

```powershell
.\.venv\Scripts\python.exe scripts/verify.py --port 18774
.\.venv\Scripts\python.exe scripts/verify_feed.py
```

The first command creates a disposable demo, runs the numerical and SQLite checks, verifies the generated contract, rebuilds the application, runs the unit suites with branch coverage and exercises the standard browser scenarios. The second runs the feed on a separate temporary home and checks the database after a forced producer outage and restart. Never point a reset or opt-in browser suite at an operator’s working home.

The real-release integration check used an isolated SQLite snapshot and a copy of the two verified model directories. A platform administrator activated the three eligible rows from seed 731904, switched to the three eligible rows from seed 731905 and rolled back to the first selection. June and factory resets preserved the 40 registered versions, the active digest and healthy files. The worker deferred ML during startup and recorded 12 L02, one M01 and one M04 trained assessments on steady data. All were preliminary. Both databases passed their foreign-key checks.

The separate opt-in browser scenario used controlled registrations first and the two evaluated releases on rerun. It exercised blocked-profile details, reason validation, selection across versions and rollback in Chrome 159, Edge 159 and Playwright Firefox 162 without requesting individual asset or feed data. This scenario verifies access and controls independently of measured model quality. The standard suite used 1366 × 768, keyboard navigation and additional narrow and reflow scenarios. Playwright Firefox is the test engine used here. A separately installed Firefox ESR was not tested.

## Follow-up regression checks

| Issue | Reproduction and fix | Verification |
| --- | --- | --- |
| #27, #36 | One healthy group could clear a multi-signal novelty warning. Every affected group must now recover before clearance. A gap preserves the last adverse evidence. | [Anomaly pipeline regression](../backend/tests/test_forecast_pipeline.py) |
| #30, #36 | A late observation at hour 79 after a confirmed checkpoint at hour 88 could replace the checkpoint. The historical decision uses only its own statistical evidence. The next current observation retains the original issuance and counts one consumed hour at hour 89. | [Delayed observation and prepared worker replay](../backend/tests/test_model_serving.py) |
| #33 | Duplicate rows and readings outside the cutoff or service epoch could displace eligible samples. Both clocks, epoch, revision and operating state are filtered before taking 72 distinct timestamps. | [Live input regression](../backend/tests/test_model_serving.py) compares all 42 feature values and evidence IDs and exercises an empty channel. |
| #38, #40 | Repeat registry reads reloaded unchanged model files four times per refresh and included large per-driver and per-duration tables in every row. The tables remain available on version detail. | With 40 versions, the response fell from 2,195,826 to 567,944 bytes. Two warm reads took 0.177 and 0.173 seconds, previously 0.785 and 0.753 seconds. [Registry test](../backend/tests/test_model_serving.py) also corrupts one artifact and checks both bundles’ status. |
| #29 | An end-of-calendar plan can run out of dates while the early crossing is still valid. | [Calendar regression](../backend/tests/test_forecasting.py) checks rounding beyond year 9999, exhausted hours and the last available act-by date. |
| #31 | The acknowledgement button in the usage editor disappeared with keyboard focus after a concurrent update. A Chrome run timed out before saving. The editor now moves focus to the first date in the retained draft. | [Angular focus assertion](../frontend/src/app/pm/wave3.spec.ts) and [browser workflow](../frontend/e2e/analysis.spec.ts) check the zero-hour draft, focus, enabled state, HTTP 201 and persisted values. |

The first three regressions failed before the fixes and passed on rerun. The scoped API check also confirms that hidden and nonexistent components return the same 404 response for forecasts and prediction evidence.

## Automated results

The full backend run passed 260 tests. After adding the final calendar boundary case, all 10 forecasting tests passed on rerun, bringing the backend suite to 261 unique tests. The production rebuild passed contract validation, lint, offline bundle and fixture checks, two Node tests and 38 Angular tests. The first browser pass found the keyboard issue above. After the fix, all 63 standard scenarios passed on a fresh database in 6.4 minutes, with 21 each in Chrome, Edge and Firefox. Six additional runs used an isolated copy of the two evaluated releases. All three browsers accepted the planner’s zero-hour draft and verified activation, cancellation, switching and rollback with exact version IDs. Counting each planner scenario once gives 367 distinct automated checks including the three administrator cases.

| Calculation | Covered branches | Total |
| --- | ---: | ---: |
| Component assessment | 20 | 20 |
| Detection | 18 | 18 |
| Forecasting | 36 | 36 |
| Usage calendar | 34 | 34 |
| Live input binding | 16 | 16 |
| Feature calculation | 48 | 48 |
| Hybrid confirmation | 12 | 12 |
| Explanation | 10 | 10 |

The quality script checked each calculation module separately against its 90% threshold. The project traceability register contains 115 planned cases, including later waves.

The standalone feed run committed 20 batches in 60 seconds against the minimum of 18. It verified the paused synthetic clock, detected a stopped producer, reopened the same run and processed the next reservation. Across 21 verified batches the database held 2,478 observations and 42 explicit gaps. SQLite integrity returned `ok` with zero foreign-key violations. The isolated home took 14.057 seconds to start and 4.865 seconds to reopen.
