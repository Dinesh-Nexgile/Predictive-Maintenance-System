# Predictive Maintenance System · Wave execution guide

**V3.2 · 8 waves · 13 phases · 86 implementation issues**

[Master tracker #87](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/87) · [Published merge order and dependencies](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/87#issuecomment-8066086342) · [Implementation plan](IMPLEMENTATION_PLAN_Predictive_Maintenance_V3.2_FINAL.md) · [Equipment catalogue](PIMS_V3.2_Equipment_Catalogue.json)

## Find an issue

Select a wave to open its checklist. The label link opens the corresponding issues on GitHub. Issue #87 coordinates all waves and stays separate from the 86 implementation tasks.

| Wave | Scope | Phases | Issue numbers | Count |
|---|---|---|---|---:|
| [Wave 1](#wave-1) | Platform, security and access control | P0, P1 | #1–#13 | 13 |
| [Wave 2](#wave-2) | Equipment, ingestion and simulation | P2, P3 | #14–#26 | 13 |
| [Wave 3](#wave-3) | Anomaly detection, forecasting and machine learning | P4, P5 | #27–#40 | 14 |
| [Wave 4](#wave-4) | Alerts, scheduling and maintenance execution | P6, P7 | #41–#52 | 12 |
| [Wave 5](#wave-5) | Fleet readiness, costs and domain journeys | P8, P9 | #53–#63 | 11 |
| [Wave 6](#wave-6) | Supervised playback, reporting and exports | P10 | #64–#69 | 6 |
| [Wave 7](#wave-7) | Advanced planning, resource management and analytics | P11 | #70–#81 | 12 |
| [Wave 8](#wave-8) | Documentation, performance, recovery and release validation | P12 | #82–#86 | 5 |

## How to run a wave

1. Start with issue #1 to establish a shared Git base. Give each issue its own branch and use separate databases, fixtures and browser sessions for concurrent tests.
2. Follow each checklist from top to bottom. Work on issues marked **Parallel** at the same time. Use a single owner for any shared file. If a required interface is unfinished, use a test fixture for development and verify the real integration later.
3. Merge one pull request at a time in the listed order. Rebase onto the latest approved version and rerun affected tests before each merge. Complete the phase check before integrating the next phase.
4. Tick an issue only after verifying its acceptance criteria. Record deferred checks with their target phase. This local checklist does not change GitHub issue status.

[Copy the execution and testing prompts](#reusable-prompts)

## Wave 1

**Platform, security and access control** · 13 issues · [GitHub label](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/labels/Wave%201)

### P0 · Foundation

- [ ] [#1](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/1) **Platform** · Lock the offline Windows toolchain and define package boundaries

**Parallel group · 2 issues**

- [ ] [#2](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/2) **Database** · Install the complete strict schema and enforce atomic SQLite writes
- [ ] [#9](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/9) **QA** · Set up repeatable acceptance tests and the phase feedback process

**Parallel group · 2 issues**

- [ ] [#3](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/3) **Database** · Create verified local backups and recover interrupted maintenance
- [ ] [#5](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/5) **API** · Standardize time, API contracts, concurrency and error handling

**Parallel group · 3 issues**

- [ ] [#4](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/4) **Database** · Upgrade V2 and reopen V3 or V3.1 files without rewriting history
- [ ] [#6](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/6) **Platform** · Run leased background tasks and expose health and structured logs
- [ ] [#8](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/8) **UI** · Build the Angular shell, generated client and accessible shared components

**Continue in order**

- [ ] [#7](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/7) **Platform** · Start and stop the laptop demo with one command

**Phase check** · Start the offline shell and time the health check. Verify fresh installation, V2 migration, V3.1 compatibility, backup integrity and atomic rollback.

### P1 · Identity and scope

- [ ] [#10](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/10) **Identity** · Implement local authentication, session expiry and account administration
- [ ] [#11](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/11) **Identity** · Enforce the seven-role permission matrix before every scoped read or write
- [ ] [#12](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/12) **API** · Write immutable decision history and expose audit and settings APIs
- [ ] [#13](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/13) **UI** · Deliver sign-in, password, account, settings and audit screens

**Phase check** · Test login, session revocation, role changes, group isolation and decision history. Repeat access checks as routes are added.

[Back to wave index](#find-an-issue)

## Wave 2

**Equipment, ingestion and simulation** · 13 issues · [GitHub label](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/labels/Wave%202)

### P2 · Equipment and ingestion

- [ ] [#14](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/14) **Data** · Validate and freeze the 20-profile catalogue and five fixture mappings
- [ ] [#15](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/15) **API** · Manage equipment master data and query authorized assets and sensor history
- [ ] [#16](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/16) **API** · Ingest readings and operational status through one validated import path

**Parallel group · 2 issues**

- [ ] [#17](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/17) **Backend** · Compute freshness, last-known severity and rebuildable condition projections
- [ ] [#18](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/18) **Fixtures** · Seed the June fleet, warm-up history and planning inputs

**Continue in order**

- [ ] [#19](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/19) **UI** · Build equipment administration, asset search and synchronized history views

**Phase check** · Verify 20 profiles, 40 diagnostic mappings, 41 signal definitions and five fixture counts. Load only June and check sensor units and missing readings. Repeat anomaly-dependent checks in P4.

### P3 · Simulation

**Parallel group · 3 issues**

- [ ] [#20](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/20) **API** · Manage run and scenario lifecycles with scoped commands and events
- [ ] [#22](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/22) **Simulation** · Generate deterministic hourly signals and implement S01–S14 scenarios
- [ ] [#25](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/25) **UI** · Refresh visible operational data without disrupting edits or selections

**Continue in order**

- [ ] [#21](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/21) **Backend** · Reserve, stage and acknowledge complete feed batches exactly once

**Parallel group · 2 issues**

- [ ] [#23](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/23) **Simulation** · Run the separate API-only feed and control its cadence and pause points
- [ ] [#24](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/24) **Platform** · Reset or switch fixtures safely with archive verification and run fencing

**Continue in order**

- [ ] [#26](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/26) **UI** · Add scoped feed controls, fixture selection and reset confirmation

**Phase check** · Verify batch reservations, pause, restart, replay and reset. An uninterrupted June 1× batch accounts for 118 valid and two missing readings. Complete service feedback checks in P7.

[Back to wave index](#find-an-issue)

## Wave 3

**Anomaly detection, forecasting and machine learning** · 14 issues · [GitHub label](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/labels/Wave%203)

### P4 · Statistical detection and forecasts

- [ ] [#27](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/27) **Backend** · Detect persistent changes in comparable operating conditions
- [ ] [#28](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/28) **Backend** · Estimate directional remaining life with independent Theil–Sen bounds
- [ ] [#29](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/29) **API** · Map remaining hours to deadlines and retain immutable forecast versions

**Parallel group · 2 issues**

- [ ] [#30](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/30) **Backend** · Process reassessments and time sweeps in observation order
- [ ] [#31](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/31) **UI** · Show anomaly timelines, forecast history and usage-plan editing

**Phase check** · Run PM-F01 through PM-F03 on the statistical path. Test rising and falling limits, stale evidence, insufficient history and calendar boundaries.

### P5 · Model qualification

- [ ] [#32](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/32) **ML** · Generate 8,800 independent synthetic histories and lock the data splits
- [ ] [#33](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/33) **ML** · Share one causal 42-feature vector across training, inference and replay
- [ ] [#34](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/34) **ML** · Fit exactly three shared estimators and freeze the validation policy
- [ ] [#35](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/35) **ML** · Calibrate one pooled 80% remaining-life interval and validate its binding
- [ ] [#36](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/36) **ML** · Combine statistical, known-pattern and novelty evidence at runtime
- [ ] [#37](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/37) **ML** · Evaluate locked candidates and record 20 separate qualification decisions
- [ ] [#38](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/38) **API** · Verify one local model bundle and activate eligible revisions atomically
- [ ] [#39](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/39) **ML** · Persist decision provenance and reproduce signed signal explanations
- [ ] [#40](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/40) **UI** · Show model qualification, activation and per-decision explanations

**Phase check** · Run DR-04.T1 through T14 at service level and record qualification or a reason for each of the 20 profiles. Keep blocked trained results visible while continuing with the statistical fallback. Reconcile exports in P10.

[Back to wave index](#find-an-issue)

## Wave 4

**Alerts, scheduling and maintenance execution** · 12 issues · [GitHub label](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/labels/Wave%204)

### P6 · Recommendations and alerts

- [ ] [#41](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/41) **Backend** · Share daily capacity calculations across urgency, scheduling and readiness
- [ ] [#42](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/42) **API** · Rank persistent alerts and manage ownership, follow-up and closure
- [ ] [#43](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/43) **API** · Explain provisional diagnoses and approve a versioned action into a planned job
- [ ] [#44](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/44) **UI** · Deliver the alert queue, evidence timeline and approval workflow

**Phase check** · Exercise both warning orders. Verify a single alert, the original timestamp and the approved recommendation snapshot. Check the planned alert after booking in P7.

### P7 · Resources and work

- [ ] [#45](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/45) **API** · Reserve parts and crew atomically and invalidate affected bookings
- [ ] [#46](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/46) **Backend** · Evaluate service windows and explain feasible, provisional or unresolved plans
- [ ] [#47](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/47) **API** · Confirm, reschedule and review bookings and compatible shared stops
- [ ] [#49](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/49) **API** · Assign work and record immutable technician completions and corrections

**Parallel group · 2 issues**

- [ ] [#48](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/48) **UI** · Build the service calendar, planning inputs and booking review worklist
- [ ] [#50](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/50) **API** · Record profile-specific checks and independent subsystem status

**Continue in order**

- [ ] [#51](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/51) **Backend** · Verify post-service evidence and reflect actual work in the feed
- [ ] [#52](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/52) **UI** · Build assigned job lists, completion forms and before/after verification

**Phase check** · Test PM-F05.A2 and PM-F06 through PM-F07. Race two reservations for the last kit and confirm only one succeeds. Check inspection, replacement, corrected evidence and independent subsystem status.

[Back to wave index](#find-an-issue)

## Wave 5

**Fleet readiness, costs and domain journeys** · 11 issues · [GitHub label](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/labels/Wave%205)

### P8 · Readiness, costs and June

**Parallel group · 3 issues**

- [ ] [#53](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/53) **API** · Project scoped fleet readiness, forecast exposure and shortfall contributors
- [ ] [#54](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/54) **API** · Compare planned work with breakdown or fixed-interval maintenance
- [ ] [#57](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/57) **UI** · Trace maintenance decisions and corrections in scoped history

**Parallel group · 2 issues**

- [ ] [#55](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/55) **UI** · Present current and projected readiness with traceable asset counts
- [ ] [#56](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/56) **UI** · Explain downtime, savings assumptions and missing cost inputs

**Continue in order**

- [ ] [#58](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/58) **QA** · Automate the 13-step June journey and rehearse both alert orders and endings

**Phase check** · Reconcile distinct parent assets, actual outages and costs. Repeat the June journey (J1) in the browser and by hand on each available method. Check three observed hours and seven estimated hours avoided in the target fixture.

### P9 · Domain fixtures and matrix

**Parallel group · 4 issues**

- [ ] [#59](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/59) **Fixtures** · Exercise the supplementary land fixture and high-altitude context
- [ ] [#60](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/60) **Fixtures** · Run J2 factory scheduling, calibration and quality evidence cases
- [ ] [#61](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/61) **Fixtures** · Run J3 avionics inspection and corrective branches with separate support counts
- [ ] [#62](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/62) **Fixtures** · Run J4 propulsion service and verify distinct vessel and subsystem totals

**Continue in order**

- [ ] [#63](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/63) **QA** · Run the full profile, driver, duration and speed replay matrix

**Phase check** · Run the factory, aviation and naval journeys (J2–J4) plus supplementary land cases. Check S01–S14, 100 functional cases per path, 40 driver cases and 300 untreated duration/speed runs. Complete facility exchange in P11.

[Back to wave index](#find-an-issue)

## Wave 6

**Supervised playback, reporting and exports** · 6 issues · [GitHub label](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/labels/Wave%206)

### P10 · Playback and reports

- [ ] [#66](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/66) **API** · Freeze authorized report snapshots and protect status and download routes
- [ ] [#67](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/67) **Backend** · Map all 13 report kinds to scoped data and reconcile model metrics
- [ ] [#68](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/68) **Reports** · Render offline PDF and safe UTF-8 CSV for all 26 report combinations

**Parallel group · 2 issues**

- [ ] [#64](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/64) **Backend** · Orchestrate consented playback through real actor sessions and checkpoints
- [ ] [#69](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/69) **UI** · Request, track and download scoped reports from operational pages

**Continue in order**

- [ ] [#65](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/65) **UI** · Present checkpointed journeys and time the three June playback modes

**Phase check** · Test actor consent, interruption and retry, all three timed June modes and all 13 report kinds in both PDF and CSV. Reconcile model metrics under DR-04.T15.

[Back to wave index](#find-an-issue)

## Wave 7

**Advanced planning, resource management and analytics** · 12 issues · [GitHub label](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/labels/Wave%207)

### P11 · Advanced analysis and access

**Parallel group · 5 issues**

- [ ] [#70](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/70) **API** · Evaluate isolated what-if plans and apply job changes atomically
- [ ] [#72](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/72) **API** · Find shared patterns among comparable assets and retain evidence
- [ ] [#74](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/74) **API** · Calculate resource demand, shortage dates and feasible resolutions
- [ ] [#76](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/76) **API** · Review warning accuracy and verify lifetime only at observed crossings
- [ ] [#78](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/78) **API** · Import delayed site records and reassess gaps without moving bookings

**Parallel group · 5 issues**

- [ ] [#71](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/71) **UI** · Compare alternatives and require explicit approval before applying dates
- [ ] [#73](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/73) **UI** · Review comparable groups, evidence and shared follow-up
- [ ] [#75](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/75) **UI** · Compare supply and demand and resolve part or crew conflicts
- [ ] [#77](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/77) **UI** · Separate warning confirmation, missed faults and lifetime review on screen
- [ ] [#79](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/79) **Fixtures** · Validate the three fictional factory exchanges and correction cases

**Parallel group · 2 issues**

- [ ] [#80](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/80) **UI** · Show reporting gaps, delayed imports and their operational effects
- [ ] [#81](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/81) **QA** · Enforce the full route, role, scope and concurrent-command matrix

**Phase check** · Run the advanced June cases in §6.3, delayed facility imports, all 26 baseline acceptance criteria, outcome reports and the full role and API matrix.

[Back to wave index](#find-an-issue)

## Wave 8

**Documentation, performance, recovery and release validation** · 5 issues · [GitHub label](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/labels/Wave%208)

### P12 · Release review

- [ ] [#85](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/85) **Docs** · Deliver the offline operator guide, four presenter scripts and limitations
- [ ] [#82](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/82) **QA** · Measure startup, reset, 4× playback and export budgets on the target laptop
- [ ] [#83](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/83) **QA** · Prove offline operation, restart safety and verified recovery under failure
- [ ] [#84](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/84) **QA** · Run the complete screen, feature and reviewer feedback round
- [ ] [#86](https://github.com/Dinesh-Nexgile/Predictive-Maintenance-System/issues/86) **Release** · Decide formula rehearsal or full demonstration from one frozen evidence set

**Phase check** · Use the same frozen build for performance, recovery and review. Run exclusive laptop measurements without competing workloads. Record measured results, defects, limitations, independent review and the release decision under §§10.6 and 15.5.

[Back to wave index](#find-an-issue)

## Reusable prompts

Replace `<N>` with the wave number. Use the execution prompt in the project workspace, then run the review prompt against the integrated changes.

### Implement a wave

```text
Implement Wave <N> using Documentation/WAVE_EXECUTION_GUIDE.md, GitHub tracker #87, the linked issues and the V3.2 plan.
Check the live Wave <N> label and previous phase evidence before starting. Report any mismatch.
Read each issue’s dependencies, scope and acceptance criteria. Use separate agents and branches for the listed parallel groups when available. Assign each shared file to one owner.
Implement the features and their tests. Integrate one change at a time and run each phase check. Verify the actual services before claiming integration success.
Report changed files, tests run, results, deferred checks and blockers by issue. Provide local startup and manual verification steps.
Stop after this wave. Leave GitHub updates and publication for a separate request.
```

### Test a wave

```text
Independently review Wave <N> against its GitHub issues, the V3.2 plan and the phase checks in Documentation/WAVE_EXECUTION_GUIDE.md.
Run applicable unit, database, API, access, browser and regression tests on the integrated build. Exercise normal, invalid, missing, duplicate and concurrent inputs where relevant.
For every available user workflow, give the role, setup, actions, expected result and actual result. Include evidence and reproducible steps for failures.
Record each criterion as passed, failed, blocked or not run. Identify deferred checks and the phase that must repeat them. Do not claim unperformed tests or human approval.
Summarize what works and whether the next phase can begin. Leave issues and remote branches unchanged.
```

### Evidence record

Copy one row per check. Keep the build, fixture digest, run ID, method and reviewer with the evidence.

| Issue | Check | Expected | Observed | Result | Evidence or blocker |
|---|---|---|---|---|---|
| #… | … | … | … | Not run | … |

**Final review** · Reconcile #9, #63, #81 and #82–#86 in tracker #87. A formula-only rehearsal keeps its own designation. A full demonstration requires all 20 current profiles qualified and active, both paths across the four journeys, the documented release checks and independent sign-off.
