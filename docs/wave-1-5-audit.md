# Waves 1–5 handoff review

26 December 2026 · V3.2 · Windows development checkout based on `b10b250`

The [tracker](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/87) and [wave order](../Documentation/WAVE_EXECUTION_GUIDE.md) put P0–P9 before playback. The issue snapshot showed #1–40 closed and #41–63 open. This review compared their acceptance lists with the linked evidence and tests. The earlier measurements belong to their original builds. No tracker status or reviewer decisions were changed.

## Earlier dependencies

| Wave | Issue evidence | Handoff and limits |
| --- | --- | --- |
| 1 | [#1–13 by criterion](wave-1.md), [follow-up and retests](wave-1-qa.md) | #1 locks the offline environment. #2–4 supply schema, backup and upgrades. #5–7 cover HTTP, leased work and launcher. #8–9 cover UI and quality checks. #10–13 secure accounts, scoped roles, audited edits and screens. The earlier round passed 174 automated checks. The release still needs physical network isolation, target hardware, ESR and independent review. Recheck restore with pending work after #21, #24, #64 and #66. |
| 2 | [#14–26 by criterion](wave-2.md), [follow-up and retests](wave-2-qa.md) | #14–19 bind the catalogue, equipment, ingestion, conditions, June and history screens. #20–26 add run controls, ledger, deterministic generation, producer, reset and live updates. #21 counts 118 observations and two explicit gaps for June at 1×. Recheck effective service events with #51 and use #83 for the process and archive failures. |
| 3 | [#27–40 evidence and qualification](wave-3.md) | #27–31 supply statistical alerts, life, dates, reassessment and evidence. #32–39 cover split isolation, 42 inputs, three fits, interval calibration, hybrid evidence, evaluation, activation and explanation. #40 presents the results. Seed 731905 qualified A02, L02 and M03. The other 17 remain blocked for trained claims. Reconcile the rendered report in #67–68 and preserve blocked rows in #86. |

## Maintenance and operational views

The [implementation record](wave-4-5.md) identifies the original run, defects and branch counts. The handoffs below identify the service tests and browser checks for a repeat on the candidate.

| Issue | Check after prerequisites | Evidence |
| --- | --- | --- |
| #41 | Use scoped status, seed and forecast inputs to distinguish current from projected losses. North has 9 of 10 available and a minimum of 8. The two proposals leave 7 and 8 respectively. | [Capacity examples and properties](../backend/tests/test_operations.py) |
| #42 | Rank from #41. Confirm both detection orders on one episode. Preserve first alert, overdue obligation, original decision and recurrence. | [Alert states and ranking](../backend/tests/test_alerts.py) |
| #43 | Recheck evidence, action and version from #42. Stale, unauthorized and failed inserts cannot leave extra approvals or jobs. | [Recommendation and rollback checks](../backend/tests/test_alerts.py) |
| #44 | Review chart links, filters, version changes, keyboard and denied actions. | [Component cases](../frontend/src/app/pm/wave4.spec.ts), [browser cases](../frontend/e2e/maintenance.spec.ts) |
| #45 | Race #43 jobs for the last part or skill minutes. Require one winner, no partial allocation, replay stability and review on a late delivery. | [PM-F12.A1](../backend/tests/test_scheduling.py), [demand follow-up](../backend/tests/test_demand.py) |
| #46 | Evaluate all three windows using #29, #41 and #45. Check provisional and unresolved work and no allocation from a hypothetical proposal. | [PM-F06.A1 and ranking properties](../backend/tests/test_scheduling.py) |
| #47 | Confirm a current evaluation. Shorten the forecast, preserve the date until approval and retain old and new revisions. Verify shared-stop rollback. | [PM-F06.A2](../backend/tests/test_scheduling.py) |
| #48 | Check scheduling, assignment, input validation and conflict recovery with #49 available. | [Calendar and planning controls](maintenance-ui.md), [browser cases](../frontend/e2e/maintenance.spec.ts) |
| #49 | Only the assigned technician may start or complete. Compare actual and recorded time, omitted costs, immutable corrections and replay. | [PM-F07.A1](../backend/tests/test_jobs.py) |
| #50 | Bind M03/M04 proof to the right completion. Keep A04/N05 status independent and return unknown for expired evidence. | [Checks and cutoff tests](../backend/tests/test_jobs.py) |
| #51 | Verify the feed against actual work. Hold for missing proof or four healthy observations. Check inspection follow-up and five-sample corrective resolution. | [PM-F07.A2 and verification](../backend/tests/test_jobs.py) |
| #52 | Exercise manual work, before/after evidence and corrections with the assigned actor. | [Work forms](../frontend/src/app/pm/wave4.spec.ts), [June browser procedure](maintenance-ui.md) |
| #53 | Compare 7 available, 2 unavailable, 1 unknown against asset search. Move one of two jobs on the same parent and compare each day's outage list to the unchanged current counts. | [PM-F08.A1](../backend/tests/test_operations.py), [PM-F08.A2](../backend/tests/test_scheduling.py) |
| #54 | Compare 120 observed minutes with 480 assumed, then change the hourly rate. Keep one shared stop, preserve prior costs and expose missing inputs. | [PM-F09.A1–A2](../backend/tests/test_operations.py), [cost substitutions](../backend/tests/test_cost_inputs.py) |
| #55 | Reconcile leader counts, empty groups and subsystem evidence with #53. | [Component cases](../frontend/src/app/pm/wave5.spec.ts), [browser cases](../frontend/e2e/operations.spec.ts) |
| #56 | Verify partial and negative comparisons, roles, old versions and labels with #54. | [Comparison cases](../frontend/e2e/operations.spec.ts) |
| #57 | Use a reviewer to find the original and revised dates, actor and reason. Deny writes, filter unrelated assets and preserve correction history. | [PM-F15.A2](../backend/tests/test_scheduling.py), [scope and pagination](../backend/tests/test_operations.py) |
| #58 | Rehearse the 13 June steps from equivalent starts. Compare corrective and inspection outcomes, dates, observed and estimated hours. | [June trials](evidence/june.json), [presenter procedure](june-rehearsal.md) |
| #59 | Separate four land parents and eight hourly slots. Distinguish supported altitude from unknown context. | [Domain trial log](evidence/domains.json) |
| #60 | Reject committed factory time. Verify 4/5 during service and preserve calibration and quality evidence. Revisit the three-site exchange in #79. | [Factory rehearsal](domain-rehearsal.md), [exchange tests](../backend/tests/test_insights.py) |
| #61 | Keep aircraft at 2/3 during work and ground units outside the denominator. Distinguish inspection and corrective service. | [Air rehearsal](domain-rehearsal.md), [domain trial log](evidence/domains.json) |
| #62 | Count the vessel once and record a four-hour stop once. Keep N01/N03 and independent N05 status traceable. | [Marine rehearsal](domain-rehearsal.md), [domain trial log](evidence/domains.json) |
| #63 | Preserve 100 functional, 40 driver and 300 untreated formula runs. Reconcile 20 qualification rows, 100 trained functional cases and 20 independent demonstrations separately. | [Matrix](evidence/wave-4-5-matrix.jsonl) has 461 passing and 119 blocked rows. The origins of the two runs are documented in [the verification record](wave-4-5.md). |

## Focused retest

Run from the prepared root against disposable databases.

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests/test_scheduling.py backend/tests/test_operations.py backend/tests/test_cost_inputs.py -q --tb=short --junitxml=.artifacts/prior-focused-retest.xml
```

The 26 December rerun passed **39 tests** in 147.80 seconds. The first run had one test assertion error in the new reviewer check. The server correctly returned HTTP 403 and `PERMISSION_DENIED`. The assertion had expected `FORBIDDEN`. Correcting the expected code preserved the established API contract. Ruff formatting and checks passed on both edited test modules.

**Release remains on hold.** The original records do not supply a frozen-build rerun or independent retest. The presenters must independently repeat the applicable journeys, the maintenance reviewer must verify the catalogue and matrix, and QA must reconcile #81–84 before #86. The four primary profiles L01, M01, A04 and N03 lack trained qualification for seed 731905. Formula outcomes cannot fill those trained entries.
