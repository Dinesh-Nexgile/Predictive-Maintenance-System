# Scheduling and domain rehearsal

These are synthetic V3.2 workflows. The [journey runner](../backend/tests/domain_journey.py) uses the same [feed and worker harness](../backend/tests/june_journey.py) as June. Each case starts with a separate copy of an isolated demo database. A platform administrator requests a fixture reset. The reset signs out that session. The planner, leader, technician and ingest service then sign in through the protected API. The ingest service submits generated readings over the API and the worker processes them in order.

## Run the checks

Use the pinned Python environment in the repository root. Each invocation needs a new output directory. Keep accounts, archives and database files private. The commands below use the checkout's QA environment.

```powershell
$env:PYTHONPATH = "backend"
.\.venv-qa\Scripts\python.exe -m pytest -q backend/tests/test_scheduling.py backend/tests/test_fixtures.py --cov=aimi.pm --cov-branch --cov-report=json:.artifacts/scheduling-coverage.json
.\.venv-qa\Scripts\python.exe backend/tests/domain_journey.py .artifacts/domain-rehearsal --cases M01 A04 N03 --repeat 2 --untreated
.\.venv-qa\Scripts\python.exe backend/tests/domain_journey.py .artifacts/domain-secondary --cases L03 L04 L05 M03 M04 A04-inspect A03 A05 N04
```

The default template has no active models. To exercise a qualified release, use `--template` with the absolute path to a stopped, disposable demo home containing its registered models and demo credentials. The runner validates the pinned active bundles and copies them to the trial directory. Check each actual method in the results. An installed bundle alone does not establish use of the model.

Each trial writes `<case>-<repeat>/evidence.jsonl` with the opening snapshot, installer and profile digests, intervention decisions, observations and verification history. The corresponding `result.json` records a pass, failure or blocked branch. The top-level `results.json` collects the trials. A missing safe window or unsupported recommendation leaves the intervention blocked with its reason. Repeated trials have separate run IDs. An untreated branch uses its own run ID with the same fixture digest. The `--untreated` option writes `paired-results.json` for completed pairs. Use `--controls-only` for a separate run of the untreated branches.

## Calendar and resource checks

1. Check the [fixture](../backend/tests/test_fixtures.py) and its profile digest. The clock opens at 06:00 India time on 1 June 2026 after 60 historical days. Land has four parents and eight hourly signals. Factory, aviation and marine each have ten hourly signals. Factory maps M-01 and M-02 to DPSU-A, M-03 and M-04 to DPSU-B and M-05 to DPSU-C.
2. Use the primary directional driver with a 30-day nominal duration and severity 1. Start at the untouched opening instant. The joining day counts as fixture day 1. Days alternate across month boundaries. The runner uses the actual recommendation and compares the next odd and even 08:00 windows after at least 24 hours of preparation.
3. Review each check before confirming. A job must fit the interval and finish by the conservative crossing. Missing timing or supply leaves the plan provisional. A planner can record a reason for a timing, minimum or commitment exception. Missing stock, inadequate crew, a past start or an undersized window cannot be overridden. The rehearsal never supplies an exception to obtain a booking.
4. The planner approves, assigns, reserves supplies and confirms. Each service uses a site-specific shift and kit. Inspection requires one hour and no kit. The assigned technician records the actual start and completion. The leader checks distinct parents during the outage and on recorded return. Five comparable healthy observations and the applicable check must support corrective resolution. Inspection preserves the existing epoch.

The [SQLite and Hypothesis suite](../backend/tests/test_scheduling.py) checked contested stock and crew, optimistic versions, replay, hidden constraints, exact timing boundaries, a multi-day job, unresolved work, deferred deliveries, forecast review, immutable revisions and rollback of a shared stop. A reviewer queried the changed booking by job code and asset tag, then compared its planner, reasons and dates to the saved revision. The calendar test includes 121 service windows and 61 existing outages. All 19 scheduling and seven fixture tests passed in the backend run. The measured branch counts were 45/48 in `scheduling.py`, 62/68 in `bookings.py`, 89/94 in `resources.py` and 85/86 in `planning.py`.

## Measured service evidence

The following runs used seed 20260601 and the formula method. Timestamps in the table use India time. The first warning records were dated 3 June at 12:00 for M01 and N03 and 11:00 for A04. The planner could see those warnings when the batch finished at 14:00. The assessments continued to update. Times below come from the approved and recorded intervals.

| Case | Run ID | Observed result |
| --- | --- | --- |
| L03 engines | `56141eba-f402-4356-8c56-0c4e5ec0af91` | Passed. LT-02 used the same revision as LT-01 with both bands and both limits raised by 2. The standard and high-altitude checks were healthy. An unsupported context returned “No matching operating profile”. Returning to altitude was healthy. Sustained drift opened one issue on LT-02. LT-01 stayed healthy. |
| L04 transmission | `cb12f355-8676-4d6a-8602-b56be16bafd1` | Passed. A one-hour inspection at 08:00 on 6 June retained epoch 1 and required follow-up. A second job on the same alert on 8 June 08:00–12:00 left 3/4 available. Five healthy samples in epoch 2 supported resolution. |
| L05 replacement | `a28ccdfd-8ce4-4869-aa73-50cae9e723e9` | Passed. Replacement on 8 June 08:00–11:00 changed only LG-01 to epoch 2. The other three histories stayed in epoch 1. A subsequent June reset restored 12 parents in run `ebc212ff-73a7-417e-be08-1dbaf241a431`. |
| M01 factory | `46c58d5e-ab92-4a1a-aa25-179083b91537` | Passed. Production blocked the odd day. Bearing service on 6 June 08:00–12:00 left 4/5 available. Five healthy readings in epoch 2 supported resolution. |
| M03 calibration | `58d89ebb-c81f-4fe1-9018-9c32862e6494` | Passed. On 6 June 08:00–10:00 the station was serviced. The first completion awaited evidence. A linked correction recorded reference JOB-EC2681F6, the technician and deviation 6.344 before and 4.073 after service. Five readings supported resolution. |
| M04 quality | `5b62e666-cd2d-47cc-b8ad-c4567b67b863` | Passed. Service on 5 June 08:00–11:00 preserved the original completion. The correction accepted sample JOB-95490BFD with observed Q of 1.697. Resolution followed five readings. |
| A03 engine | `ff8e143d-f25a-46e2-a2d0-af435e8851d5` | Passed on rerun. An active-shift forecast supported a decision on 6 June. Work on 8 June 08:00–12:00 left 2/3 aircraft available. Five healthy samples in epoch 2 supported resolution. |
| A04 aircraft | `029c2eec-4349-4dd8-9cac-d6df56c1accc` | Passed. A booking with an exception still failed on the zero-minute electrician shift. The free 6 June 08:00–11:00 stop left 2/3 aircraft available. A new self-test and five samples supported resolution. Expiry changed subsystem status to unknown while the parent remained available. |
| A04 inspection | `0059014f-2ba9-4dfd-8f8d-e61dc6cefac3` | Passed. Inspection on 6 June 08:00–09:00 retained epoch 1. Abnormal evidence required follow-up. |
| A05 transmission | `301c8d22-e2a3-4a8c-aed7-4826775ad0e7` | Passed. The alert appeared on 3 June at 11:00. Inspection on 8 June 08:00–09:00 retained epoch 1 and required follow-up. Support profiles A01 and A02 each retained pressure and temperature evidence. |
| N03 vessel | `ccc489d4-fb4d-415d-b903-8f9b4fce9b98` | Passed. Existing downtime on 5 June 08:00–12:00 covered the job without extra outage. Readiness was 2/3. N03 recovered in epoch 2 while N01 remained in epoch 1. N05 was unknown after expiry and N-02 retained its own availability. |
| N04 thermal index | `a4d89851-4331-48a8-a5e0-9d651b188de6` | Passed. Turbine service on 6 June 08:00–13:00 left 2/3 available. Five healthy readings supported resolution in epoch 2. The N02 generator history remained in epoch 1. |

| Fixture | Installed manifest SHA-256 |
| --- | --- |
| Land extra | `613cc7715d084b4729488eb85843b83147d7e38a909ea37547fdd2b1fa5220f0` |
| Factory | `c43151c30059e8183ea564e94851f3c43d47b8c831f8d4550c2c40f1095c6381` |
| Air | `2087474cdc68f6deee80a21bda919a9ac0c614a030f9f6660f945279f411648a` |
| Marine | `59411fdd8375b669e132f9f567bef1dc6fb54126a71b9446655be40f773e232a` |

### Repeated interventions

The second trial for each primary case had a distinct run ID. Each matched the first trial's fixture, profile and script digests, seed, formula method, warning and visibility times, action, booking interval, outage counts, verification outcome, epoch and healthy sample count.

| Case | Second run ID | Observed minutes | Projected minutes |
| --- | --- | ---: | ---: |
| M01 | `ee9dd296-cf1b-4675-ae10-e3fb03281350` | 240 | 0 |
| A04 | `4dffaecd-bb92-47a1-bc30-6212f9a4e4da` | 180 | 0 |
| N03 | `b0d973eb-ce0b-4da8-aa13-6a199e6969b4` | 240 | 0 |

The leader's comparison report covered one parent on the service day. In particular N-01 had one observed four-hour outage including the existing stop. The ten-hour breakdown alternative was a synthetic assumption. Missing monetary inputs left the totals partial. Companion history snapshots captured the M02 motor current and temperature, M05 pump pressure and vibration, A01 and A02 support readings, N01 pump and N02 generator alongside the target profiles.

### Untreated comparisons

For each pair the untreated trial used a separate run with the same seed, method, fixture, script and profile digests as its intervention. The alert record and first user-visible batch times both matched. The crossing is the first observed primary reading at or beyond the applicable limit. Usable lead starts when the batch finishes, on 3 June at 14:00 in every pair. Applying that measured lead to the matching serviced asset is an estimate.

| Trial | Untreated run ID | Observed crossing | Hours since alert timestamp | Usable lead in hours |
| --- | --- | --- | ---: | ---: |
| M01 first | `9b249d82-13ee-4342-875e-478ca6229dce` | 1 July 06:00 | 666 | 664 |
| M01 second | `15817a69-79a3-430d-81a4-4350d456a627` | 1 July 06:00 | 666 | 664 |
| A04 first | `ec65c556-5f71-469f-b71e-73c2ec068bb8` | 1 July 06:00 | 667 | 664 |
| A04 second | `dab2860c-0e65-4411-b8af-5ee0de8ed31b` | 1 July 06:00 | 667 | 664 |
| N03 first | `1972aeb7-fe51-42b2-a7b2-65ceb0f7df72` | 1 July 06:00 | 666 | 664 |
| N03 second | `0084eced-7dd2-4377-962f-9440c85cceb2` | 1 July 06:00 | 666 | 664 |

### Discrepancy and remaining evidence

The initial lead calculation used the alert's `visible_at` timestamp in an eight-hour batch. This overstated usable lead by two or three hours. We corrected this medium-severity measurement issue by taking the recorded clock from the first warning checkpoint. The paired results were recalculated from both trials' original evidence. The runner now retains both intervals and gives no lead credit when the batch finishes at or after crossing.

The first A04 rehearsal (`1e21f644-6f26-495e-b026-1d8acb881ab8`) failed its final assertion. With eight-hour batches the worker recorded resolution at 09:00 on 7 June, then recorded the self-test expiry before the runner sampled the next checkpoint. This was a medium-severity timing error in the rehearsal. The runner now switches to two-hour batches after recorded return and checks both resolution and expiry. The new A04 run above passed. Independent review is still pending.

The first A03 trial (`3312cfe6-8615-4236-a0ba-674d3622417e`) was blocked through day 32. The runner sampled a six-hour operating shift in eight-hour steps. Forecasts stored while the engine was running had deadlines, but the first checkpoint after each shift reported that the engine had stopped. This was a medium-severity timing error in the rehearsal. After a warning without a deadline the runner now checks every four synthetic hours for a supported recommendation. It still requires a valid deadline before booking.

These are backend integration checks. Browser acceptance, independent retesting, model qualification, scoped report export and facility exchange require separate evidence. No lead-time comparison is claimed without a completed control.
