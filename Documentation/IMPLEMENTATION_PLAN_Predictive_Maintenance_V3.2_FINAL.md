# AIMI Labs Predictive Intelligent Maintenance System

## Implementation plan for the offline demonstration

| Decision | V3.2 · final plan · 25 December 2026 |
|---|---|
| Scope | One laptop running Angular, FastAPI, SQLite and local inference on synthetic data |
| Product coverage | 20 equipment profiles across four domains, with a guided maintenance decision in each |
| Delivery | Start P0. Release the full demonstration only with the evidence in §§10.6 and 15.5. |
| Forecasting | One shared bundle of three estimators, one calibration radius and a statistical fallback. Each profile must pass its own evaluation. |
| Status | Ready for implementation. Model training, measured performance and presenter acceptance remain open. |

### What the presenter will show

A planner opens a warning, inspects the measurements behind it, compares possible service dates and approves work. A technician records the actual action. The software then uses fresh readings to determine whether the issue was resolved. A leader sees the effect on availability, recorded downtime and estimated savings.

| Journey | Decision to demonstrate | Where to start |
|---|---|---|
| Vehicle fleet | Can a logistics vehicle be serviced while eight vehicles remain available? | [June walkthrough](#61-setting-and-starting-data) |
| Defence manufacturing | Can a CNC spindle be serviced without interrupting a committed production window? | [Factory, air and naval walkthroughs](#65-four-domain-journeys) |
| Combat aviation | Does a simulated avionics alert justify inspection, and what evidence permits closure? | [Air journey](#65-four-domain-journeys) |
| Naval platforms | Can a mock propulsion service share a stop while auxiliary equipment stays visible? | [Naval journey](#65-four-domain-journeys) |

### What changed since V3.1

- The [catalogue](#518-scenario-engine-and-replay) retains the eight existing profiles and adds twelve. It covers each application example on the [AIMI Labs product page](https://aimilabs.in/products/predictive-maintenance/). Platform names identify reference examples. All values, histories and service decisions are fictional.
- All 20 profiles enter model development and independent evaluation. Each forecast records its actual method. Operators can inspect unavailable predictions and the reason for any fallback.
- The first valid warning stays visible regardless of which method detected it. The June script now distinguishes early vibration evidence from later temperature changes.
- Administrators can read model metadata and activate qualified versions without access to fleet data. Sections 3, 5, 8 and 12 use a single PM API prefix, time convention and delivery sequence.
- The 15 PM features, 46 PM requirements, 26 PM acceptance criteria and ten DR requirements remain in scope. Section 15 adds explicit checks for these changes.

### Demonstration rules

The feed sends readings through the API. The worker calculates every displayed result. No screen or script supplies a forecast, diagnosis or outcome. Every page, including sign-in, displays **SYNTHETIC DATA · DEMONSTRATION**. The API, database and exports carry the same origin as described in §3.4. Service decisions require an authorized planner. A supervised script uses named synthetic actors and the same permissions.

The plan includes all configuration tables. The accompanying [PIMS_V3.2_Equipment_Catalogue.json](PIMS_V3.2_Equipment_Catalogue.json) mirrors §5.18 for fixture preparation. It contains configuration and expected checks only. Keep the two aligned under AT-13.

## Contents

**Quick links** · [Forecasting](#53-pm-f03--remaining-useful-life-and-intervention-timing) · [Machine learning](#517-offline-learning-and-hybrid-decisions-dr-04) · [Equipment](#518-scenario-engine-and-replay) · [Journeys](#65-four-domain-journeys) · [Test matrix](#108-equipment-acceptance-matrix) · [Application coverage](#application-coverage-against-the-product-page)

1. [Basis of this plan](#1-basis-of-this-plan)
2. [Architecture](#2-architecture)
3. [Engineering conventions](#3-engineering-conventions)
4. [Identity, access and security](#4-identity-access-and-security)
5. [Predictive Maintenance features](#5-predictive-maintenance-features)
6. [Demo story](#6-demo-story)
7. [Database](#7-database)
8. [Angular application](#8-angular-application)
9. [Errors, logging and decision history](#9-errors-logging-and-decision-history)
10. [Testing, feedback and bug fixing](#10-testing-feedback-and-bug-fixing)
11. [Backup and maintenance](#11-backup-and-maintenance)
12. [Dependencies, sequence and phases](#12-dependencies-sequence-and-phases)
13. [Limitations, risks and reductions](#13-limitations-risks-and-reductions)
14. [Open questions and demo answers](#14-open-questions-and-demo-answers)
15. [Traceability and completeness check](#15-traceability-and-completeness-check)

---

## 1. Basis of this plan

### 1.1 Scope and version history

V2 established the requirement identifiers and June fleet. V3.1 introduced hybrid detection, one lifetime regressor, reproducible playback and exports. V3.2 expands component coverage, corrects the walkthrough and assigns acceptance evidence to each phase. The public product page informs the application list. Section 5.18 defines the fictional equipment. The test criteria here apply only to the offline demonstration.

### 1.2 How to read references

Requirements carry the prefix `PM-`. `PM-F04.2` is requirement F04.2 of the specification, and `PM-F04.A1` is acceptance criterion F04.A1.

A companion plan covers AIMI Digital Twin, whose specification also numbers its features from F01. Decision (ED) and open-question (UR) numbers mean the same thing in both plans, so the numbering here has gaps where an item concerns only the other product.

### 1.3 Where each statement comes from

| Marker | Meaning |
| --- | --- |
| `PM-…` | Required by the source specification. |
| **DR-nn** | Required by the demo brief (1.5). |
| **ED-nn** | Engineering decision made here because the specification says what is needed but not how. It can change without changing the product. |
| **UR-nn** | A question the specification leaves open. The demo uses the answer in Section 14. A named party must answer it before real-world use. |

Authentication, security controls, testing and backup are required by the project brief. The specification says little about them, so their details are engineering decisions unless marked otherwise.

### 1.4 Scope boundaries

- **Decision support only.** The system recommends, and a planner approves. No maintenance date is ever moved automatically.
- **Equipment coverage.** Seed all twenty profile definitions in P2. Start the live journey with a 12-vehicle fleet. P9 exercises the remaining assets in separate domain fixtures. The June fleet remains unchanged when those fixtures are installed.
- **Crew availability and job-level allocation** are described in the specification as proposed application requirements rather than published vendor capabilities. They are built as specified (PM-F12).
- **No exchange with Digital Twin.** Neither specification describes an integration, so none is built (UR-04).
- **Shared platform.** Accounts, permissions, audit, tasks and the `core_` tables follow the same design in both plans. If one project builds both products, build this part once and give role assignments both kinds of scope.
- **Deployment is excluded**, as instructed. Once prepared, the demo starts on the laptop with one command (§2.6). Server installation, release packaging and rollout are not planned.

### 1.5 Demo requirements

These come from the demo brief and are added to the specification. None replaces a specification requirement.

| ID | Requirement | Where |
| --- | --- | --- |
| DR-01 | Runs on one laptop with synthetic data, as real working software with the full process | Purpose, 2, 10.5 |
| DR-02 | Automatic feed of synthetic sensor readings every few seconds through the existing APIs, with start, pause, speed and reset | 5.16 |
| DR-03 | Screens refresh every few seconds | 2.2, 8.4 |
| DR-04 | One offline bundle for all twenty profiles with individual qualification, calibrated remaining life and an independent statistical fallback | 5.2–5.4, 5.17 |
| DR-05 | Four reproducible journeys with evidence, approval, work, verification and fleet impact | 6, 10, 15 |
| DR-06 | Lighter security, backup and performance testing; login, roles and decision history kept; reductions listed | 4, 11, 13.2 |
| DR-07 | Default answers used for open questions, so development is not blocked | 14 |
| DR-08 | Essential features and the demo story first, Advanced features after; no deployment phase | 12 |
| DR-09 | Test, feedback and fix cycle covers every screen and feature, the feed, the model and the demo story | 10 |
| DR-10 | All data labelled as synthetic | Purpose, 3.4, 7 |

---

## 2. Architecture

### 2.1 Overview

```mermaid
flowchart LR
  F["Feed program<br/>synthetic readings"] -->|"POST /readings"| A
  B["Browser<br/>Angular application"] <-->|"this laptop only"| A["API process<br/>FastAPI, also serves the screens"]
  A --> D[("aimi.db<br/>SQLite, WAL")]
  W["Worker process<br/>assessment, model, forecasts"] --> D
  M["Verified Joblib bundle and manifest"] --> W
  P["Playback worker"] --> A
  D --> R["Scoped snapshot renderer"]
  R --> D
```

Everything runs on one laptop and accepts connections only from that laptop (`127.0.0.1`). No internet connection is used at any time, including by the trained model. The feed is a separate program with its own account. It uses the API and never opens the database.

### 2.2 Engineering decisions

| ID | Decision | Reason |
| --- | --- | --- |
| ED-01 | Two Python packages, `core` for the platform and `pm` for the product, plus `ml` for training. `pm` may import `core`, never the reverse. `feed` is a separate program that uses only the HTTP API. | Keeps identity, history and task code independent, and proves the feed uses the same path as any other source. |
| ED-02 | One SQLite file for all tables. | A history entry must commit with the change it describes. In WAL mode, SQLite transactions across attached files are atomic per file, not across the set. |
| ED-03 | FastAPI, Pydantic v2, SQLAlchemy 2 Core with explicit repositories, and Alembic migrations. | Typed contracts and a generated OpenAPI document. Explicit SQL keeps scope filters reviewable. |
| ED-04 | Angular 22 with standalone components and signals, Angular Material/CDK, and Apache ECharts for time series. All are bundled locally. | Angular 20 left support on 28 November 2026 and Angular 21 leaves on 19 May 2027. |
| ED-05 | Server-side sessions in an `HttpOnly` cookie, not browser-held JWTs. | A session can be revoked at once, and page scripts cannot read the credential. |
| ED-06 | Run one API, one worker and one feed process. The worker schedules playback and rendering as tasks. | SQLite permits one writer at a time. Workers release the write lock before slower operations. |
| ED-07 | Each visible operational page with asset access polls `GET /api/v1/pm/updates` every three seconds. | Refreshes only changed data within the caller’s scope using `core_change_event`. |
| ED-08 | Keep generation, learning, inference and explanation offline. | CPU-only execution supports the disconnected demo. |
| ED-23 | The feed is a separate program with its own account. It uses the same API as any other source and has no database access. | The demo exercises the real path from end to end. |
| ED-24 | All product times come from a synthetic clock that moves forward batch by batch. | Weeks of wear can be shown in minutes, and the same story gives the same figures. |
| ED-25 | Reset saves the current database, then restores the starting one. | A clean restart that keeps earlier decision history readable. |
| ED-26 | One shared Isolation Forest, one HistGradientBoostingClassifier and one HistGradientBoostingRegressor. Use SciPy Theil–Sen alongside them. | Separates novelty, known faults, lifetime and trend estimation. |
| ED-27 | The model is used only when it can be trusted; otherwise the formula is used and the reason is shown. | A missing or doubtful model never stops the process. |
| ED-28 | A result is explained by replacing each signal with normal values and running the model again. | Easy to understand, repeatable, and needs no extra library. |

Decisions that concern a single feature are stated where they apply in Sections 4 to 9.

### 2.3 Pinned technology

| Item | Version rule |
| --- | --- |
| Python | 3.14.x (security support to October 2030) |
| SQLite | **3.51.3 or later, excluding 3.52.0.** Earlier versions contain a WAL-reset race that can corrupt a database when a write and a checkpoint coincide, and this design has two writing processes. 3.52.0 was withdrawn. Startup fails if `sqlite3.sqlite_version` is not acceptable. |
| Angular | 22.x, moving to the next supported major before support ends |
| Model and numerical libraries | scikit-learn, NumPy, SciPy and joblib, in releases that provide Windows packages for the chosen Python version. This is confirmed in Phase 0; if one is missing, Python 3.13 is used. Exact versions are stored with every trained model. |
| Other backend libraries | `uvicorn`, `argon2-cffi`, `structlog`, `tzdata` (site time zones) |
| Laptop | 4 processor cores, 16 GB memory, 10 GB free disk, and a current Chrome, Edge or Firefox. Starting assumption, confirmed in Phase 0. |

Exact versions are fixed in lock files during Phase 0, after checking that every library installs on the demo laptop. The SQLite library shipped with a Python build varies by platform, so the project pins a known build rather than relying on the host.

### 2.4 Repository layout

```text
backend/
  aimi/
    core/     auth, permissions, history, tasks, imports, settings, db, clock, errors, feed control
    feed/     the synthetic data feed program
    ml/       data generation, inputs, training, evaluation, model register, explanations
    pm/       assets, readings, assessment, detection, forecasting, recommendations, alerts,
              scheduling, jobs, readiness, costs, plans, recurring, resources, reviews, continuity, history
                                                        (each: router, service, repository, schemas)
    worker/   task loop, reassessment, schedules
    cli/      migrate, seed, create-admin, backup, rebuild-projections, demo, model
  migrations/
  tests/      unit, integration, acceptance, access, feed, model
frontend/
  src/app/    core, shared, pm, admin                     (Section 8)
  e2e/
docs/         demo guide, user guide, test round reports
models/       trained model files and accuracy reports
fixtures/     profiles, site examples, journey manifests, negative cases and replay scenarios
```

### 2.5 Request and write path

1. The API accepts connections from this laptop only and enforces body-size limits.
2. Middleware assigns a correlation ID, loads the session, and checks the CSRF token on every state-changing request.
3. The router validates the body with Pydantic and calls `require(permission)`.
4. The service receives an `AccessScope` holding the caller's permitted asset groups. Every repository method takes this object as a required argument, so an unscoped query cannot be written by omission.
5. A write opens `BEGIN IMMEDIATE`, checks the current state, writes the change, its version or revision row, the decision-history entry, any follow-on task and the change event, then commits all of them together.
6. Slow work never runs inside a write transaction. The worker computes first, then writes results in one short transaction.

### 2.6 Running the demo

This is a convenience for the laptop, not a deployment process.

| Command | What it does |
| --- | --- |
| `aimi demo start` | Creates the database and starting data if missing, starts the API, worker and feed, and shows the address to open. The feed starts paused. |
| `aimi demo stop` | Stops all three programs. Data is kept. |
| `aimi demo reset` | Same confirmation, archive and fresh run as the screen |
| `aimi demo validate-catalogue <file>` | Dry-run the §5.18 checks, return profile counts, field errors and a canonical digest without inserting anything |
| `aimi demo prepare --fixture <name>` | Prepare the selected fixture through the reset protocol in §5.16 after confirmation. Reject a switch while another command owns a batch. |

---

## 3. Engineering conventions

### 3.1 Time

| Kind | Column suffix | Storage | Used for |
| --- | --- | --- | --- |
| Point in time | `_at` | INTEGER, Unix milliseconds, UTC | Observations, receipts, bookings, completions, audit, sessions |
| Calendar date | `_date` | TEXT, `YYYY-MM-DD` | Act-by dates, due dates, crew days, in the site's time zone (`pm_site.timezone`) |

All JSON instants, including `as_of`, use ISO 8601 with an explicit UTC offset. Emit UTC with `Z` and millisecond precision, for example `2026-06-01T00:30:00.000Z`. Reject bare local instants and numeric timestamps on the wire. Store instants as UTC milliseconds. Date-only fields remain site-local `YYYY-MM-DD`. The example is 06:00 in `Asia/Kolkata`, the site zone of all demonstration fixtures. The interface labels that zone.

**Synthetic clock.** Observations, assessments, forecasts, bookings, downtime and act-by dates all use the synthetic clock, which moves forward with each feed batch (5.16). "Now" and "in the future" always mean synthetic time. Sessions use real time, and decision history stores both. Screens label it "Synthetic time".

Observation time and receipt time are always stored separately and shown together when they differ.

### 3.2 Quantities

- Durations and labour are INTEGER **minutes**. Remaining life is REAL in the asset's usage unit, such as operating hours.
- Money is INTEGER minor units with a currency code. Missing cost is `NULL`, never zero.
- Sensor values are REAL and always displayed with the unit from `pm_signal_type`.

### 3.3 Identifiers and versions

- Primary keys are UUID text, so records from site imports cannot collide. High-volume and ordered tables (`pm_observation`, `core_audit_event`) use integer keys.
- Mutable rows carry `version`. The API returns it as an `ETag`, and updates must send `If-Match`. A mismatch returns `409 VERSION_CONFLICT` with the current version, so two people cannot overwrite each other silently.
- Forecasts, recommendations, approvals, booking revisions and completions are never updated. A correction is a new row that references the earlier one.

### 3.4 Labels for recorded and estimated values

Every API value that could be mistaken for the other kind carries `basis`:

| `basis` | Label shown |
| --- | --- |
| `recorded` | Observed |
| `projected` | Forecast |
| `assumed` | Assumption |
| `estimated` | Estimate |

The shared Angular component `BasisLabelComponent` renders these. A lint rule for templates forbids printing a forecast, downtime or cost value without it.

**Synthetic label (DR-10).** Separately from `basis`, every API response carries `data_origin: "synthetic"`, and the main data tables have a `data_origin` column that accepts no other value.

### 3.5 API conventions

- The root is `/api/v1`. Section 4 paths are relative to this root. All PM paths in §5, including §5.21, are relative to `/api/v1/pm`. For example, `GET /updates` resolves to `GET /api/v1/pm/updates`. Section 8.2 lists browser routes.
- Lists return `{ items, next_cursor, total }` using keyset pagination, with 50 items by default and 200 at most.
- Require `Idempotency-Key` on PM commands. Construct the stored key from the authenticated user, HTTP method, canonical route, run UUID and client key. Use a separate bootstrap namespace when creating a run. Authorize before replay. Repeat an identical request with its original result and reject changed content with `409 IDEMPOTENCY_MISMATCH`. Keep ordinary replies for 24 real hours. Recover committed batches and script actions from their permanent run records.
- Every import is recorded in `core_import_batch` with its checksum, row counts and list of problems.
- Errors use `application/problem+json` (Section 9.1).
- `null` means not known. The interface shows it as "Unknown", "Unspecified" or "Not recorded", whichever the feature defines, and never as zero or blank.

---

## 4. Identity, access and security

### 4.1 Authentication

The specification requires roles but does not name an identity source, so local accounts are the default because they work without any external service (UR-06).

| Topic | Implementation |
| --- | --- |
| Passwords | Argon2id through `argon2-cffi`. Minimum 10 characters (UR-07). |
| Sign-in | `POST /auth/login`. The same message and similar timing are used for an unknown user and a wrong password. |
| Lockout | Five failures lock the account for one minute (UR-07). |
| Session | 256-bit random token. Only its SHA-256 hash is stored. The cookie is `HttpOnly` and `SameSite=Strict`. Idle limit 60 minutes, absolute limit 12 hours (UR-07). |
| CSRF | Token issued at sign-in and required in `X-CSRF-Token` on every state-changing request. |
| Revocation | Password change, account disablement or a role change ends all of that user's sessions in the same transaction. |
| Demo accounts | `aimi demo start` creates one account for each role with random passwords, written to `demo-accounts.txt` on the laptop. No fixed password is built in. |
| Second factor | Not built for the demo (UR-06). The sign-in flow has a defined step between password check and session creation, so a factor can be added without reworking sessions. |

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `POST /auth/login`, `POST /auth/logout` | none / signed in | Start and end a session |
| `GET /auth/me` | signed in | Current user, permissions and scopes for the interface |
| `POST /auth/password` | signed in | Change own password; requires the current one |
| `GET, POST /admin/users`, `PATCH /admin/users/{id}` | `core.user.manage` | Create, edit and disable accounts |
| `POST /admin/users/{id}/role-assignments` | `core.role.manage` | Grant a role for a scope |
| `POST /admin/role-assignments/{id}/revoke` | `core.role.manage` | Revoke a grant; a reason is required |
| `GET, PUT /admin/settings/{key}` | `core.config.manage` | Validated operating settings |
| `GET /admin/audit` | `core.audit.read` | Search the full decision history |

Accounts are stored in `core_user`, sessions in `core_session` and role grants in `core_role_assignment`. Operating settings are in `core_setting`. The screens are `UserAdminPageComponent` with `RoleAssignmentDialogComponent`, `SettingsPageComponent` and `AuditPageComponent`.

### 4.2 Roles

| Role | Origin | Scope | Responsibility |
| --- | --- | --- | --- |
| `PM_LEADER` | PM-F15.1 | Asset groups | Reviews authorised groups |
| `PM_PLANNER` | PM-F15.1 | Asset groups | Assigns and approves work in scope |
| `PM_TECHNICIAN` | PM-F15.1 | Asset groups, and only assigned jobs for writing | Records findings on assigned jobs |
| `PM_REVIEWER` | PM-F15.1 | Asset groups | Read access within scope |
| `PLATFORM_ADMIN` | ED-21 | Global | Manage accounts, master data and model releases. No access to fleet readings or maintenance decisions through this role. |
| `SECURITY_AUDITOR` | ED-21: administrators should not be the only people able to read the full history | Global | Reads the full decision history |
| `INGEST_SERVICE` | ED-21 | Asset groups | Reserve and acknowledge batches, submit readings and recorded availability |

A user may hold several roles, each for its own scope. Permissions are evaluated per scope: being a planner in group A grants nothing in group B.

### 4.3 Permission matrix

| Permission | Granted to |
| --- | --- |
| `core.user.manage`, `core.role.manage`, `core.config.manage` | `PLATFORM_ADMIN` |
| `core.audit.read` | `SECURITY_AUDITOR` |
| `pm.asset.read` | All `PM_` roles |
| `pm.master.manage` | `PLATFORM_ADMIN` |
| `pm.reading.ingest` | `INGEST_SERVICE`, `PM_PLANNER` |
| `pm.availability.record` | `PM_PLANNER`, `INGEST_SERVICE` |
| `pm.alert.manage`, `pm.action.approve`, `pm.schedule.confirm` | `PM_PLANNER` |
| `pm.planning.manage` (usage plans, windows, minimums, commitments, parts, crew) | `PM_PLANNER` |
| `pm.job.execute` | `PM_TECHNICIAN`, assigned jobs only |
| `pm.cost.adjust` | `PM_PLANNER` (UR-20) |
| `pm.plan.edit`, `pm.finding.manage`, `pm.review.record` | `PM_PLANNER` |
| `pm.history.read` | All `PM_` roles, within scope |
| `pm.feed.control` | `PM_PLANNER`, within assigned groups. A whole-run change requires all affected groups. |
| `pm.feed.reset` | `PLATFORM_ADMIN` for administrative reset only. A planner with control of the complete run may also reset. |
| `pm.feed.run` | `INGEST_SERVICE` |
| `pm.model.read` | `PLATFORM_ADMIN` and all four `PM_` roles. Aggregate metadata only. |
| `pm.model.activate` | `PLATFORM_ADMIN` |

Seed these grants through the P1 permission migration. Remove the earlier unrestricted admin `pm.feed.control` grant. Keep administrative reset separate. A planner may operate a scoped script only if its actor, assets, groups and all mutations are authorized.

**Model access test.** Sign in as an administrator with no PM role. Open Models, inspect evaluation totals and activate an eligible version with a reason. Require a matching audit event. Deny asset lists, individual results, decision entry, PM reports and cross-group playback. Repeat as a reviewer. Permit metadata and authorized readings, deny activation. Return `409 MODEL_TARGETS_MISSED` for a failed attempt even when the caller has activation rights. The Models page must load without calls to asset or feed endpoints.

### 4.4 How scope is enforced (PM-F15.1, PM-F15.2)

- Every asset belongs to exactly one access group, `pm_asset.asset_group_id`. Site, fleet and equipment type are reporting dimensions and do not grant access.
- Scope is applied in SQL, inside the innermost asset query, before any count, sum, forecast or history lookup. Totals are therefore calculated only from assets the user may see. No total is calculated first and filtered afterwards.
- A record outside scope returns `404`, the same as one that does not exist, so its existence is not disclosed.
- When a schedule conflict, stock conflict or shared finding involves an asset outside the caller's scope, the response states only that a constraint outside the user's scope applies. It contains no identifier or count.
- A parametrised security test calls every list, total, detail, export and history endpoint as a user with one of two groups, and asserts that nothing from the other group appears. The test reads the route table, so a new endpoint without scope coverage fails the build.

### 4.5 Security controls for the demo

| Area | Control |
| --- | --- |
| Network | The API listens on `127.0.0.1` only, so no other computer can reach it |
| Browser | Content Security Policy limited to `'self'`; no third-party origins, fonts or scripts |
| Input | Pydantic models reject unknown fields. All SQL is parameterised. `innerHTML` and `bypassSecurityTrust*` are banned by lint. |
| Uploads | Size limit, checksum, strict row checks, and no archive formats accepted |
| Model file | Loaded only if its checksum and library versions match the register (5.17) |
| Decision history | Append-only tables; every important change is recorded with actor, time and reason |
| Separation of duties | Administrators cannot record operational decisions. One planner may approve and schedule the same work (UR-32). |
| Data | Synthetic only. The main data tables refuse any other origin. |

Section 13.2 lists the controls left out of the demo.

---

## 5. Predictive Maintenance features

Section 5 lists PM routes relative to `/api/v1/pm`. A blank permission cell requires `pm.asset.read` for the requested asset groups. An explicit permission replaces that default. Model metadata and administrative reset use the dedicated grants in §4.3. Authorize each asset behind operational requests.

### 5.0 Shared PM rules

**Condition roll-up (PM shared rules, PM-F01.A2)**

```python
HEALTHY, WATCH, CRITICAL, UNASSESSED = "healthy", "watch", "critical", "unassessed"
rank = {HEALTHY: 0, WATCH: 1, CRITICAL: 2}

def component_condition(signals, last_known):
    valid = [s.condition for s in signals
             if s.freshness == "current" and s.condition in rank]
    incomplete = any(s.required and
                     (s.freshness != "current" or s.condition not in rank)
                     for s in signals)
    worst = max(valid, key=rank.get, default=None)
    if incomplete and last_known in (WATCH, CRITICAL):
        if rank[last_known] > rank.get(worst, -1):
            return last_known, "last_known", True
    if worst in (WATCH, CRITICAL):
        return worst, "current", incomplete
    if incomplete or worst is None:
        return UNASSESSED, "current", True
    return HEALTHY, "current", False

def asset_condition(components):
    incomplete = any(c.required and (c.incomplete or c.condition not in rank)
                     for c in components)
    worst = max((c.condition for c in components if c.condition in rank),
                key=rank.get, default=None)
    if worst in (WATCH, CRITICAL):
        return worst, incomplete
    if incomplete or worst is None:
        return UNASSESSED, True
    return HEALTHY, False
```

Use an explicit severity order. A stale Critical must remain visible when the only fresh evidence is Watch. A Healthy result cannot survive missing required evidence. Reset last-known state at a new service epoch. Apply confirmed statistical and model warnings as adverse evidence at the component level even when raw channels remain within band.

**Availability** (`known_available`, `known_unavailable`, `unknown`) comes only from recorded operational status. Condition never changes it.

**Recorded against estimated.** Readings, findings and recorded downtime are Observed. Remaining life, future availability, baseline cost and benefits are Forecast or Estimate.

**Reassessment pipeline.** New readings, delayed reports, usage changes and completed work all start the same worker task, `pm.reassess_component`:

```text
readings → freshness → assessment → detection → forecast → recommendation → alert urgency → schedule review
```

Each step writes a new version only when its result changes. One pipeline means a delayed site report (PM-F14) is processed exactly like a live one. The `pm.sweep` task repeats the time-dependent steps after every feed batch, because evidence goes stale and act-by dates approach without new data.

### 5.1 PM-F01 · Equipment condition from multiple sensors

**Data.** `pm_site`, `pm_fleet`, `pm_equipment_type`, `pm_asset_group`, `pm_asset`, `pm_component_type`, `pm_component`, `pm_signal_type`, `pm_component_signal`, `pm_freshness_rule`, `pm_observation`, `pm_assessment`, `pm_asset_state`, `pm_availability_record`.

**Backend logic (`pm.assets`, `pm.readings`, `pm.assessment`)**

1. **Find (PM-F01.1).** Filter by group, site and equipment type, and search by asset tag. Return the condition, the component driving it and the latest assessment time. If components tie, the one with the greater deviation drives.
2. **History (PM-F01.2).** Return readings per signal with unit, observation time, operating condition and the expected range for that condition where known. Alerts, inspections and repairs are returned as events on the same time axis. Periods over 5,000 points per signal are reduced to minimum, maximum and last value per interval, so peaks are kept, and the response says it was reduced.
3. **Freshness (PM-F01.3).** A signal with no reading is **missing**; one older than its limit is **stale**. The most specific rule applies: reading type with asset class, then reading type, then asset class. The assessment lists each missing or stale signal and which signals could still be assessed.
4. **Ingest.** Accept JSON or CSV batches of up to 5,000 rows. The same signal and observation time with the same value is ignored; with a different value it is rejected as a conflict. The synthetic feed uses this same endpoint. Real sensor protocols are not specified (UR-12).

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /assets`; `GET /assets/{aid}` | | Find assets; components, condition and coverage |
| `GET /components/{cid}/history?from=&to=` | | Related readings, ranges and events |
| `POST /readings` | `pm.reading.ingest` | Submit readings |
| `POST /assets/{aid}/availability` | `pm.availability.record` | Record operational status |
| `GET, POST, PATCH /master/{resource}` | `pm.master.manage` | Sites, fleets, types, assets, components, rules, thresholds |

**Angular.** `AssetListPageComponent`, `AssetDetailPageComponent`, `ConditionBadgeComponent`, `CoverageNoticeComponent` ("Incomplete: temperature stale since…"), and `SignalHistoryChartComponent` with stacked charts on one time axis, expected bands and event markers. Different units are never drawn on one shared axis. A table view of the same data is available. Service: `PmAssetService`.

**Validation.** Reject unknown signals, wrong units, non-finite values and observation times more than five minutes in the future.

**Acceptance**
- `PM-F01.A1`: two signals on one component display over the same period. A late signal keeps its original observation time and shows Stale.
- `PM-F01.A2`: Critical plus missing gives Critical with incomplete coverage. Healthy plus a missing required component gives Unassessed.

### 5.2 PM-F02 · Early detection of abnormal behaviour

**Data.** `pm_operating_condition`, `pm_expected_profile`, `pm_anomaly`, `pm_anomaly_history`, `pm_model_result`.

**Backend logic (`pm.detection`)**

Apply steps 1–7 continuously for statistical detection. At each eligible ML boundary apply §5.17.5 jointly with this evidence. ML may add an early Watch. It cannot suppress a statistical warning, reduce severity or turn a novel pattern into a confirmed diagnosis.

1. **Context (PM-F02.1).** Classify each reading's operating condition from its context values (state, load, operating temperature) using ordered rules. If no expected profile exists for that condition, the reading is stored and shown but not judged, and coverage says so.
2. **Deviation.** `d = distance outside the expected range ÷ width of the range`, and zero inside it. Startup readings are compared with the startup profile, so a normal startup increase scores zero.
3. **Persistence.** Use the last five readings under comparable conditions. A signal is abnormal if at least four are outside range. If two or more signals in the same issue group deviate, three of five is enough for each, which allows earlier detection across sensors.
4. **Severity.** Watch if the median deviation is below 0.5. Critical if it is 0.5 or more, or if the maintenance threshold has been reached.
5. **Record (PM-F02.2).** Store the asset, component, start of the change (first reading of the unbroken run), detection time, affected signals and severity.
6. **Group (PM-F02.3, ED-13).** Signals on a component type are assigned to an issue group, such as the pump’s primary vibration trend with temperature as supporting evidence. A partial unique index allows one unresolved anomaly for each component and issue group. Further deviation updates it.
7. **Follow (PM-F02.3).** Worsening, improvement, inactivity (five consecutive readings in range and all contributing ML evidence clear) and reactivation each add a history row. `change_began_at` and `detected_at` never change. An anomaly is resolved only when its alert is closed.

The figures five, four, three and 0.5 are starting settings for the synthetic fleet and need engineering approval before use on real equipment (UR-14).

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /anomalies/{id}` | | Anomaly with full history and evidence |

**Angular.** `AnomalyTimelineComponent` within the asset and alert pages.

**Acceptance**
- `PM-F02.A1`: a startup fixture creates no alert. Sustained vibration and temperature deviation in steady operation creates one.
- `PM-F02.A2`: further deterioration changes the severity on the same anomaly and keeps its first-identified time.

### 5.3 PM-F03 · Remaining useful life and intervention timing

**Data.** `pm_maintenance_threshold`, `pm_usage_plan`, `pm_forecast`, `pm_model_result`.

**Backend logic (`pm.forecasting`, ED-14)**

For confirmed, supported degradation, use the single regressor's point and split conformal range under §5.17. Steps 2–3 compute the independent Theil–Sen comparison and fallback. Steps 1 and 4–7 apply to both. Store method and provenance for each assessment.

1. **Eligibility.** Check current valid signals against their directional thresholds immediately. A breach is Critical even with one reading. For trend estimation require 20 distinct comparable readings in the current service epoch, increasing operating usage and a configured limit. Reject nonfinite inputs, duplicate usage without aggregation, stale evidence and incompatible units. A repair starts a new epoch. An inspection preserves the old one.
2. **Trend.** Use the median of the latest five comparable values as level L. Estimate the Theil–Sen slope and its 80% confidence bounds against cumulative usage. Normalize each channel so positive velocity means movement toward failure.
3. **Range.** Run this function per eligible channel. Set epsilon from the profile in signal units per operating hour. Classify an observed crossing before fitting.

```python
def bounds(level, threshold, direction, slopes, epsilon):
    sign = 1 if direction == "above" else -1  # enum validated on input
    gap = sign * (threshold - level)
    if gap <= 0:
        return (0, 0, 0)
    slow, mid, fast = sorted(sign * s for s in slopes)
    if slow <= epsilon:
        return None
    return gap / fast, gap / mid, gap / slow
```

4. **Selection.** A current breach forces zero remaining life for that limit and immediate inspection. Otherwise use a qualified model per §5.17 or the eligible formula with earliest lower time bound, breaking ties by component signal ID. Retain the entire winning triple and list other drivers. Flag missing coverage even if another channel has a forecast. Reject invalid triples and require finite 0 ≤ early ≤ expected ≤ late. With no candidate store Unavailable, reason and next inspection. Slope uncertainty yields a sensitivity range. Only independently calibrated and evaluated ranges may carry prediction coverage.
5. **Calendar.** Accumulate reliable planned usage from issue time, skipping zero-use days. Interpolate within scheduled use. Round early down, expected to nearest day and late up. Leave dates beyond the plan null with reason. A zero-only or unreliable plan retains hours only. For incomplete date ranges, use a known early bound conservatively.
6. **Timing.** Act-by = early date minus preparation lead (§14, UR-23). Require planned start by act-by and planned finish by the conservative crossing boundary. Check preparation can actually finish before start. A missing boundary is unconfirmed. A breach requires immediate review. Preserve previous overdue obligations until explicitly resolved.
7. **Versioning.** Append immutable forecasts with evidence IDs, method, threshold version, uncertainty, usage plan and change cause. A late record creates a new assessment in its own epoch and cannot rewrite an approval.

*Worked example, from 1 March with 5 days of lead time and 120–180 operating hours:*

| Planned use | Early date | Late date | Act-by date |
| --- | --- | --- | --- |
| 8 h/day | 16 March (15 days) | 24 March (22.5, rounded up to 23) | 11 March |
| 16 h/day | 8 March (7.5, rounded down to 7) | 13 March (11.25, rounded up to 12) | 3 March |

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /components/{cid}/forecasts` | | Current and earlier forecasts, with what changed |
| `POST /assets/{aid}/usage-plans` | `pm.planning.manage` | Planned daily usage and whether it is reliable |

**Angular.** `ForecastPanelComponent` (range in usage units and dates, threshold, assumptions, uncertainty), `ForecastHistoryComponent`, `UsagePlanDialogComponent`. Service: `PmForecastService`.

**Validation.** Daily usage is 0 to 24 when the unit is hours. Usage plans for the same asset must not overlap.

**Acceptance**
- `PM-F03.A1`: doubling daily use keeps 120–180 hours and moves the dates earlier, as shown above.
- `PM-F03.A2`: a component with too little history shows Forecast Unavailable and a review action. A past act-by date is shown as overdue.

**Boundary tests V3-01.** For levels 80→100 with slopes (2,3,4) and 100→80 with (−4,−3,−2), expect (5,6.667,10) h within 0.001 h. A second driver with (3,8,12) wins intact. A slow bound of zero, ε/2 or negative makes the formula unavailable. A breached signal gives (0,0,0). Reject negative, reversed, infinite and partly empty triples. Test 19 versus 20 readings, stale evidence, a plan of [0,4,4] hours for a 10 h forecast, mid-run changes of utilization and replacement followed by one sample. Keep hours but no late date for an exhausted plan. Reject a job starting on time but ending past the boundary unless an explicit timing exception is audited.

### 5.4 PM-F04 · Explainable recommendations

**Data.** `pm_failure_mode`, `pm_action_option`, `pm_recommendation`, `pm_recommendation_evidence`, `pm_action_decision`.

**Backend logic (`pm.recommendations`)**

1. **What changed (PM-F04.1).** Built from the anomaly: signals, start time, expected range, observed value and operating condition. The readings used are linked, so the user can open them in the history chart. When the model was used, its explanation (5.17) shows which signals mattered most.
2. **Suspected condition (PM-F04.2).** Match the abnormal signals to the failure-mode library for the component type. A match gives a suspected condition, labelled **Provisional**, and the check that would confirm it. No match gives "No suspected condition: evidence does not match a known pattern". Missing or stale signals are listed as evidence gaps. For novelty alone, retain an unclassified finding and request inspection. Only name a classifier-proposed fault when persistence and catalog evidence agree. Preserve conflicting signals and alternative hypotheses for review.
3. **Action (PM-F04.3).** Recommend an action and explain its timing from the act-by date. When several actions are feasible, show the expected interruption and implications of each.
4. **Versions.** A new version is created only when the content changes. Versions are never edited.
5. **Approve.** `pm_action_decision` references one recommendation version and stores a snapshot of it. Choosing a different action from the one recommended is an override and requires a reason. Approval creates a job in Planned status.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /alerts/{id}/recommendations` | | All versions, marking the one behind the decision |
| `POST /recommendations/{id}/decisions` | `pm.action.approve` | Approve an action, or override with a reason |

If a newer version exists when the planner approves, the API returns `409 RECOMMENDATION_SUPERSEDED` and the interface shows what changed before asking again.

**Angular.** `RecommendationPanelComponent`, `EvidenceLinkComponent` (opens the chart at the relevant period), `ActionOptionsComponent`, `RecommendationCompareComponent`. Service: `PmRecommendationService`.

**Acceptance**
- `PM-F04.A1`: a pump inspection recommendation links to its vibration and temperature readings and shows the suspected cause and confirmation check.
- `PM-F04.A2`: after later evidence changes the action, both the revised recommendation and the one behind the decision are visible.

### 5.5 PM-F05 · Alert prioritisation and ownership

**Data.** `pm_alert`, `pm_alert_history`.

**Urgency (PM-F05.1, ED-15).** Three factors, each stored with its reason:

| Factor | Values |
| --- | --- |
| **T**: time to act | 4 overdue or threshold reached; 3 within 7 days; 2 within 30 days; 1 later. With no date: 3 if Critical, 2 if Watch. |
| **A**: effect on availability | 3 loss puts the group below its minimum; 2 leaves the group exactly at its minimum; 1 leaves a margin; 0 asset already unavailable |
| **I**: operational importance | 1 to 4, set on the asset; 4 is a critical asset |

`score = 3T + 2A + I`. The level is **Urgent** if T is 4 or the score is at least 16, **High** from 12, **Medium** from 8, otherwise **Low**. Ties are ordered by act-by date, importance, then first-identified time.

- For a critical asset with stale or missing evidence, T is at least 3 and the next action is "Prompt inspection".
- Forecast confidence is displayed but is not an input, so low confidence cannot reduce urgency.
- Weights and level boundaries are settings that need operational approval (UR-28).

**States (PM-F05.2)**

```mermaid
stateDiagram-v2
  [*] --> Open
  Open --> Acknowledged
  Open --> Planned
  Acknowledged --> Planned
  Planned --> Acknowledged: follow-up required
  Open --> Closed: reason
  Acknowledged --> Closed: reason
  Planned --> Closed: reason
```

Confirming a booking moves the alert to Planned. Closing requires a reason: confirmed resolution, expected behaviour, duplicate, or other with a note. A duplicate must link to a different alert that is not itself a duplicate. Closing also resolves the anomaly. If the behaviour returns, a new alert links to the previous one.

**Follow-up (PM-F05.3).** Flag a passed review date, a passed act-by date, and any rise in level. Acknowledged and planned alerts stay in the default list until closed. Deterioration updates the existing alert; a unique index on the unresolved anomaly prevents a duplicate.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /alerts?group=&urgency=&owner=&state=` | | Ranked worklist |
| `GET /alerts/{id}` | | Alert with reasons, history, jobs and recommendations |
| `PATCH /alerts/{id}` | `pm.alert.manage` | State, owner, next action, review date |
| `POST /alerts/{id}/close` | `pm.alert.manage` | Close with a reason |

**Angular.** `AlertWorklistPageComponent`, `AlertDetailPageComponent`, `UrgencyReasonComponent`, `AlertAssignDialogComponent`, `AlertCloseDialogComponent`. The owner list contains only users with access to the asset's group. Service: `PmAlertService`.

**Acceptance**
- `PM-F05.A1`: two alerts with T=2 and I=2 and availability effects of 3 and 1 score 14 (High) and 10 (Medium). The first ranks higher and shows its reason, owner and review date.
- `PM-F05.A2`: a planned alert stays in the list. Deterioration raises its level, and the alert count does not change.

### 5.6 PM-F06 · Condition-based maintenance scheduling

**Data.** `pm_job`, `pm_service_window`, `pm_downtime`, `pm_minimum_requirement`, `pm_commitment`, `pm_schedule_evaluation`, `pm_booking`, `pm_booking_revision`, `pm_shared_stop`.

**Backend logic (`pm.scheduling`)**

1. **Candidates (PM-F06.1).** Entered service windows and existing planned downtime for the asset.
2. **Checks (PM-F06.1).** Each returns pass, conflict or **unconfirmed**, with the values compared:

| Check | Pass when |
| --- | --- |
| Act-by date | Start by act-by after preparation and finish by the early boundary (§5.3). If either cannot be confirmed, mark unconfirmed. |
| Duration | The job fits in the window |
| Minimum availability | Projected available assets stay at or above the stated minimum on every affected day |
| Commitments | The asset is not committed during the window, and enough assets remain for commitments made against its group |
| Crew | Remaining capacity covers each required skill |
| Parts | Stock or a delivery due before the start covers each part |

3. **Preference (PM-F06.2).** Among windows with no conflict and nothing unconfirmed, prefer existing downtime, then the least added downtime, then the largest availability margin, then the earliest. The reason is stated, and each rejected window lists its conflicts.
4. **Unconfirmed data (PM-F06.2).** Missing crew or parts information is never treated as available. If only such windows remain, the best is offered as provisional, naming what must be confirmed.
5. **No feasible window (PM-F06.2).** Store the result as an unresolved plan with every conflict and show it in the planning worklist. An exception never creates unavailable parts or overbooks crew. A missing resource keeps the reservation provisional. Recheck recommendation version before approval and return 409 on supersession.
6. **Confirm or reschedule (PM-F06.3).** Checks run again inside the write transaction. A window with a conflict can be confirmed only with an exception reason. Every change adds a revision with old and new dates, planner, time and reason.
7. **Later changes (PM-F06.3).** If a forecast, delivery, crew, minimum or commitment changes, affected bookings are re-evaluated. A new conflict sets `review_required` with the cause. The approved date is never moved automatically.
8. **Shared stop (PM-F06.4).** Offer jobs on the same asset whose actions share a compatibility group, when one window meets the *earliest* act-by date and every confirmed constraint.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `POST /jobs/{jid}/schedule-evaluations` | `pm.schedule.confirm` | Evaluate and explain windows |
| `POST /jobs/{jid}/booking` | `pm.schedule.confirm` | Confirm a window |
| `POST /bookings/{bid}/reschedule` | `pm.schedule.confirm` | Reschedule; a reason is required |
| `GET /bookings?review_required=true` | | Bookings needing review |
| `GET /assets/{aid}/shared-stop-options` | | Compatible work |
| `POST /shared-stops` | `pm.schedule.confirm` | Confirm a shared stop |
| `GET, POST, PATCH /planning/{resource}` | `pm.planning.manage` | Windows, downtime, minimums, commitments |

**Angular.** `SchedulePageComponent` (calendar by asset), `WindowComparisonComponent`, `BookingDialogComponent`, `BookingReviewListComponent`, `SharedStopComponent`, `UnresolvedPlansComponent`, `PlanningInputsPageComponent`. Service: `PmScheduleService`.

**Acceptance**
- `PM-F06.A1`: of three windows, the feasible one is recommended; the others show the capacity conflict and the act-by conflict.
- `PM-F06.A2`: a shorter forecast leaves the booking in place and flags it. A reschedule records the planner and reason.

### 5.7 PM-F07 · Maintenance completion and outcome verification

**Data.** `pm_job`, `pm_job_completion`, `pm_cost_line`, `pm_outcome`.

**Backend logic (`pm.jobs`)**

1. **Track (PM-F07.1).** Planned → In Progress → Completed. A job always links to its asset, component, alert, owner and approved action. The specification has no cancelled state (UR-19).
2. **Complete (PM-F07.2).** The assigned technician records the finding, the work performed, downtime start and end, and any cost details. The finding is one of: suspected condition confirmed, different condition, no issue found, could not be verified. Blank cost stays "Not recorded".
3. **Correct.** A correction is a new completion row with a reason. The earlier one remains (PM-F15.3).
4. **Verify (PM-F07.3).** Compare readings after the work with those before it, under comparable operating conditions, using the PM-F02 functions:

| Readings after the work | Outcome |
| --- | --- |
| Five or more comparable healthy samples, all required checks passed, no current warning | Resolved |
| New abnormal evidence or a failed check, even before the fifth sample | Follow-up Required |
| Missing checks, insufficient evidence or pending confirmation | Awaiting Evidence |

5. **Follow up.** The outcome is re-evaluated as readings arrive. Follow-up Required returns the alert to Acknowledged, and further jobs link to the same alert. Resolved suggests closure, and a planner closes the alert. A planner may override an outcome with a reason. A new abnormal reading takes precedence over the five-reading wait. A current model warning prevents automatic resolution. The feed emits explicit availability changes at actual start and return to service. A recording delay preserves effective downtime and receipt time separately. Reconcile overlapping stops by interval union.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /jobs?assigned=me`; `GET /jobs/{jid}` | | Work list and detail |
| `PATCH /jobs/{jid}` | `pm.schedule.confirm` | Assign the owner and technician |
| `POST /jobs/{jid}/start`, `POST /jobs/{jid}/complete` | `pm.job.execute` | Technician workflow |
| `POST /jobs/{jid}/completion-corrections` | `pm.job.execute` | Correct a finding |
| `POST /jobs/{jid}/outcome-overrides` | `pm.schedule.confirm` | Override with a reason |

**Angular.** `MyJobsPageComponent`, `JobDetailPageComponent`, `CompletionFormComponent`, `BeforeAfterChartComponent`, `OutcomeBadgeComponent`. Service: `PmJobService`.

**Validation.** Downtime end must be after start and not in the future. Finding and work performed are required. A user who is not the assigned technician receives `403 NOT_ASSIGNED`.

**Acceptance**
- `PM-F07.A1`: a completed job returns its warning, decision, actual downtime and finding.
- `PM-F07.A2`: abnormal readings after work give Follow-up Required; none give Awaiting Evidence.

### 5.8 PM-F08 · Fleet readiness and near-term exposure

**Data.** `pm_asset_state`, `pm_booking`, `pm_downtime`, `pm_forecast`, `pm_commitment`, `pm_minimum_requirement`.

**Backend logic (`pm.readiness`)**

1. **Now (PM-F08.1).** Count available, unavailable and unknown assets. `availability = available ÷ all in-scope assets`. An empty group returns `null`, shown as "No assets in this group".
2. **Condition (PM-F08.2).** Counted separately, including Unassessed. Every count carries its filter and the oldest and newest timestamps behind it.
3. **Period (PM-F08.3).** Calculated for each site-local day, always over distinct assets:

| Value | Definition |
| --- | --- |
| Confirmed outages | Assets with a confirmed booking or planned downtime that day |
| Projected available | Assets available now with no confirmed outage that day, plus assets now unavailable whose recorded outage ends before that day (ED-17) |
| Forecast exposure | Projected-available assets whose early forecast date falls on or before that day with no confirmed work |
| Known commitments | Assets required by commitments that day; shown, not subtracted |
| Unknown | Assets with unknown availability; never counted as available |
| Confirmed shortfall | `max(0, minimum − projected available)` |
| Shortfall including exposure | `max(0, minimum − (projected available − forecast exposure))` |

An unavailable asset with no recorded end date is projected as unavailable for the whole period.

4. **Need for action (PM-F08.3).** Distinct assets expected to need intervention, those with confirmed work, and those still needing a plan.
5. **Contributors (PM-F08.4).** For each shortfall day, list the assets and jobs that reduce availability, once per asset, ordered by the number of shortfall days each causes.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /readiness?by=site\|fleet\|type\|group` | | Current availability and condition |
| `GET /readiness/projection?from=&to=` | | Daily projection, shortfalls, contributors |

**Angular.** `ReadinessPageComponent` with `AvailabilitySummaryComponent`, `CapacityProjectionChartComponent` (minimum line, confirmed and forecast parts distinguished by pattern as well as colour), `ShortfallContributorsComponent` and `ActionNeededComponent`. Service: `PmReadinessService`.

**Acceptance**
- `PM-F08.A1`: 7, 2 and 1 give 70% and one unknown, and the counts reconcile with the asset list.
- `PM-F08.A2`: an asset with two jobs counts once. Moving a job changes the projection only.

### 5.9 PM-F09 · Downtime and cost impact

**Data.** `pm_cost_assumption_set`, `pm_cost_comparison`, `pm_cost_line`, `pm_job_completion`.

**Backend logic (`pm.costs`)**

1. **Set up (PM-F09.1).** Choose assets, a period and an alternative: repair after breakdown, or fixed-interval servicing. Both sides use the same assets and period. All assumptions are listed: downtime, labour, parts, hourly downtime cost and other costs.
2. **Planned side (PM-F09.2).** Use recorded downtime and cost where available, otherwise projected values. Each line states which.
3. **Downtime per asset (PM-F09.3).** Merge overlapping stop intervals before summing, so a shared stop counts once. A cost recorded against a shared stop is attached to the stop, not to each job.
4. **Difference.** `alternative − planned`, for downtime and cost separately. Avoided values are labelled Estimate. A negative result is shown as negative, with "The alternative is estimated to be better".
5. **Missing inputs (PM-F09.3).** A missing cost makes that line "Not available" and the total "Partial", with the missing inputs listed.
6. **Adjust (PM-F09.3).** Changing an assumption creates a new version of the set and requires a reason. Saved comparisons keep the version they used.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET, POST /cost-assumptions` | `pm.cost.adjust` to save | Versioned assumption sets |
| `GET, POST /cost-comparisons` | | Calculate; saving needs `pm.cost.adjust` |

**Angular.** `CostImpactPageComponent`, `AssumptionFormComponent`, `CostBreakdownComponent`. Service: `PmCostService`.

**Validation.** Amounts and durations are zero or more. Currency must match across the set (UR-20).

**Acceptance**
- `PM-F09.A1`: 2 hours recorded against 8 hours assumed gives 6 hours avoided, with the values labelled Observed and Estimate.
- `PM-F09.A2`: changing the hourly cost changes cost and not downtime. Two jobs in one two-hour stop count two hours.

### 5.10 PM-F10 · What-if maintenance planning

**Data.** `pm_plan_option`.

**Backend logic (`pm.plans`)**

1. **Define (PM-F10.1).** An option is a scope, a period and a list of changes. Four change types exist: job date, minimum availability, equipment commitment, crew capacity.
2. **Evaluate (PM-F10.2).** Apply the changes as an in-memory overlay, then call the *same* PM-F06, F08 and F09 functions used for the approved plan. Return projected available assets by period, shortfalls, work beyond recommended dates, planned downtime and estimated cost. Deliberate differences are listed.
3. **Isolation.** Evaluation has no write access to bookings, so the approved plan stays in force.
4. **Apply (PM-F10.3).** For each changed job, apply calls the PM-F06 reschedule function, with current constraints checked in the transaction. It succeeds for all jobs or none. Changes to minimums, commitments or crew are assumptions; they are not applied and must be made in planning inputs.
5. **Outdated results.** The option stores a hash of the inputs it used. If they have changed, it is marked "Out of date" and must be evaluated again before it can be applied.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET, POST /plan-options`; `GET, PATCH /plan-options/{id}` | `pm.plan.edit` to save | Save options for review |
| `POST /plan-options/{id}/evaluate` | `pm.plan.edit` | Compare with the approved plan |
| `POST /plan-options/{id}/apply` | `pm.schedule.confirm` | Apply through PM-F06 |

**Angular.** `WhatIfPageComponent`, `ChangeEditorComponent`, `PlanComparisonComponent`. Service: `PmPlanService`.

**Acceptance**
- `PM-F10.A1`: the earlier stop shows a near-term shortfall, the later stop shows work beyond its act-by date, and bookings are unchanged after both evaluations.

### 5.11 PM-F11 · Recurring issues across comparable assets

**Data.** `pm_comparison_group`, `pm_shared_finding`, `pm_shared_finding_asset`, `pm_group_followup`.

**Backend logic (`pm.recurring`)**

1. **Group (PM-F11.1).** Choose the component type, and optionally the operating condition and parts batch, with a period.
2. **Count (PM-F11.1).** An asset is assessed if it has enough comparable readings in the period for PM-F02 to judge. Return affected, assessed, unassessed and group size. Affected is always stated against assessed.
3. **Pattern (PM-F11.2).** Assets match if they have anomalies in the same issue group with the same signals deviating in the same direction. A pattern is listed when at least two assets share it (UR-31).
4. **Finding (PM-F11.2).** Saved with status "To be checked" and worded as a *potential* link. It stores each asset's evidence at that time.
5. **Follow-up (PM-F11.2).** A planner creates one follow-up with an action, owner and due date covering the affected assets. Work on each asset still goes through PM-F04 and PM-F06.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET, POST /comparison-groups` | `pm.finding.manage` to save | Define a group and period |
| `GET /comparison-groups/{id}/patterns` | | Patterns with counts |
| `GET, POST /shared-findings`; `GET /shared-findings/{id}` | `pm.finding.manage` to save | Findings and evidence by asset |
| `POST /shared-findings/{id}/follow-ups` | `pm.finding.manage` | Create a group follow-up |

**Angular.** `RecurringIssuesPageComponent`, `ComparisonGroupFormComponent`, `SharedFindingPageComponent`, `GroupFollowUpDialogComponent`. Service: `PmRecurringService`.

**Acceptance**
- `PM-F11.A1`: a group of ten pumps with eight assessed and three affected shows 3, 8 and 2, and the finding lists the three pumps and their signals.

### 5.12 PM-F12 · Parts and crew readiness

The specification notes that crew availability and job-level allocation are proposed application requirements rather than published vendor capabilities. They are built as specified.

**Data.** `pm_part`, `pm_part_stock`, `pm_part_delivery`, `pm_skill`, `pm_crew_capacity`, `pm_job_part`, `pm_job_skill`, `pm_part_allocation`, `pm_crew_allocation`.

**Backend logic (`pm.resources`)**

1. **Demand (PM-F12.1).** Approved jobs are *confirmed* demand. Forecasts within the period with no job are *potential* demand, using the recommended action's usual parts and skills. The two are never added together.
2. **Supply (PM-F12.1).** `available = on hand − confirmed allocations`, plus expected deliveries by date and crew minutes by skill and day.
3. **Conflicts (PM-F12.2).** For each part and site, walk through dates comparing cumulative supply with confirmed demand. Jobs competing for the shortage are listed together. Crew uses the same method by day.
4. **Latest date (PM-F12.2).** `latest order date = job start − lead time`, only where the lead time is marked reliable. Otherwise "Lead time not reliable" is shown.
5. **Resolutions (PM-F12.2).** Offer only options that pass the PM-F06 checks: move a job to its earliest feasible window, use an expected delivery, or reallocate from a less urgent job.
6. **Allocate (PM-F12.3).** The availability check and the insert share one `BEGIN IMMEDIATE` transaction, so two planners cannot both take the last spare.
7. **Changes (PM-F12.3).** A changed delivery or crew record re-evaluates dependent jobs, flags affected bookings for review and shows the earliest feasible window if there is one.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /resources/demand?from=&to=` | | Confirmed and potential demand with supply |
| `GET /resources/conflicts` | | Competing jobs and feasible resolutions |
| `POST /jobs/{jid}/allocations`; `POST /allocations/{id}/release` | `pm.planning.manage` | Confirm or release coverage |
| `GET, POST, PATCH /resources/{resource}` | `pm.planning.manage` | Parts, stock, deliveries, skills, crew capacity |

**Angular.** `ResourcesPageComponent`, `DemandTableComponent`, `ResourceConflictComponent`, `AllocationDialogComponent`, `DeliveryEditDialogComponent`. Service: `PmResourceService`.

**Acceptance**
- `PM-F12.A1`: with one spare and two jobs, simultaneous allocation requests give one success and one `409 INSUFFICIENT_STOCK`. A delayed delivery flags the other job and shows its earliest feasible window.

### 5.13 PM-F13 · Forecast and warning review

**Data.** `pm_prediction_review`, `pm_independent_fault`, plus the unchanged `pm_alert`, `pm_forecast` and `pm_job_completion` rows.

**Backend logic (`pm.reviews`)**

1. **Preserve (PM-F13.1).** Alerts as issued are read from their first history row, and forecasts are never edited, so the original date, condition and range are always available.
2. **Link (PM-F13.1).** Completing a job creates a review row for its alert and forecast. Faults found without a warning are entered as independent faults. The system looks for an earlier warning on that component and records the result.
3. **Warnings (PM-F13.2).**

| Finding | Counted as |
| --- | --- |
| Suspected condition confirmed | Confirmed |
| Different condition, or no issue found | Different or absent |
| Could not be verified, or not yet inspected | Awaiting verification; excluded from the rate |
| Independent fault with no earlier warning | Missed warning; counted separately |

`confirmation rate = confirmed ÷ (confirmed + different or absent)`

4. **Remaining life (PM-F13.3).** A forecast is eligible only if the threshold crossing was observed. Compare the usage accumulated between issue and crossing with the range: below the early end is *before*, inside is *within*, above the late end is *after*. A component replaced or serviced with no observed crossing is *unverified* and excluded.
5. **By method.** Every result can be filtered by trained model version or statistical formula, so the two can be compared fairly. Break down outcomes by novelty, known-fault and statistical origin, selected RUL method, validation cohort and calibration version. A maintenance intervention without a crossing cannot verify lifetime accuracy.
6. **No data (PM-F13.A2).** If no forecast is eligible, show "0 eligible" and no percentage.

Several forecasts may precede one crossing. The one reviewed is the forecast in force when the related action was approved, or the latest one issued before the crossing if no action was approved (UR-22).

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /reviews/warnings`, `GET /reviews/forecasts`, `GET /reviews/missed` | | Summaries with underlying cases |
| `POST /independent-faults` | `pm.review.record` | Record a fault found without a warning |
| `POST /reviews/{id}/corrections` | `pm.review.record` | Correct a link; a reason is required |

**Angular.** `ForecastReviewPageComponent` with separate sections for warnings and remaining life, `MissedWarningsComponent`, `IndependentFaultDialogComponent`. Service: `PmReviewService`.

**Acceptance**
- `PM-F13.A1`: confirmed wear counts in warning confirmation. The same component, replaced before the threshold, is unverified and outside the remaining-life denominator.
- `PM-F13.A2`: a breakdown with no warning appears in missed warnings. A group with no eligible observations shows 0 and no percentage.

### 5.14 PM-F14 · Monitoring continuity during reporting gaps

**Data.** `pm_reporting_group`, `pm_local_record`, `pm_observation`, `core_import_batch`.

**Backend logic (`pm.continuity`)**

1. **Status (PM-F14.1).** For each reporting group, show last contact, latest observation and the assessments affected. Freshness uses the PM-F01 function, so there is no separate definition of a gap.
2. **Last known (PM-F14.1).** During a gap, the condition is shown as last known with its age.
3. **Import (PM-F14.2).** A site file carries readings, equipment warnings and local findings with their original times. The import adds `received_at` or `visible_at`. Both times are kept and shown as "Occurred" and "Visible centrally".
4. **Reassess (PM-F14.3).** Affected components go through the standard pipeline. Detection uses observation time, so the start of a change is correct even when reported late. A site warning with no matching central anomaly creates an alert whose origin is the site.
5. **Plans (PM-F14.3).** If the new evidence conflicts with an approved booking, it is flagged for review and not changed.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /reporting-groups` | | Contact, latest observation, affected assessments |
| `POST /site-imports`; `GET /site-imports/{id}` | `pm.reading.ingest` | Import delayed site records and see the effects |

How a site produces its file is not specified (UR-26). The default is a documented JSON format with a checksum.

**Angular.** `ContinuityPageComponent`, `SiteImportDialogComponent`, `ImportEffectComponent` (alerts and bookings changed by the import). Service: `PmContinuityService`.

**Acceptance**
- `PM-F14.A1`: a gap makes an assessment stale. A later import keeps both times, updates the alert and flags the affected booking.

### 5.15 PM-F15 · Role-based access and decision history

Build PM-F15 scope enforcement and decision history in P1 before any totals, deliver the history page in P8 and verify the full role matrix in P11.

1. **Roles and scope (PM-F15.1).** Section 4.2 to 4.4.
2. **Restrictions everywhere (PM-F15.2).** The same `AccessScope` applies to totals, forecasts, records and history. `core_audit_event.asset_group_id` allows history to be filtered without exposing other groups.
3. **History (PM-F15.3).** Alert closure, work approval, rescheduling, findings and overrides record the previous value, new value, actor, time and reason. The service raises `REASON_REQUIRED` if a required reason is missing, and corrections keep the earlier entry.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /history?asset=&job=&actor=&action=` | `pm.history.read` | Decision history within scope |

**Angular.** `HistoryPageComponent`, `ChangeEntryComponent` (previous and new values side by side), and `UserAdminPageComponent` with `RoleAssignmentDialogComponent` in the admin area. Service: `PmHistoryService`.

**Acceptance**
- `PM-F15.A1`: a technician records a finding on an assigned job. Assets outside scope are absent from every record and total returned to that user.
- `PM-F15.A2`: a reviewer sees a rescheduled job's original date, revised date, approver and reason.

### 5.16 Synthetic data feed and controls (DR-02, DR-03, DR-10)

**What is built.** The offline feed sends synthetic readings and status for the selected fixture every three seconds, signed in as `INGEST_SERVICE`. Use `POST /readings` and `POST /assets/{aid}/availability` under the same reservation.

**Data.** `core_feed`, and scenario files in `fixtures/scenarios/`.

**How it works (ED-23, ED-24)**
**Run consistency.** All changes, including manual actions, use the current run token.
1. **Scenario.** The fixture specifies equipment, operating times, hidden faults and pause points. A fixed seed gives reproducible readings. Store public profile configuration separately from the feed-only progression script.
2. **Batch.** Reserve an interval with `POST /feed/next`. The public clock stays at the previous commit. Compute expected slots by summing active component channel counts for each hourly slice, including stopped samples. In June, 12 vehicles × five hourly channels × two hours gives 120 slots. With LV-05 pump temperature silent, ingest 118 observations and account for two gaps. Always derive the count for the selected fixture, speed and any split at a boundary.
3. **Commit.** Stage readings via POST /readings with a run token and batch number. Acknowledge using §5.18 after validating the manifest. Publish the clock, batch, import and queued work atomically. Replay a lost acknowledgement from the permanent batch ledger. Wait for derived work before advancing.

4. **Feedback.** The feed reads effective work events from `/feed/next`. Record an outage at actual start and return to service at the effective end. Corrective work starts a fresh component epoch, while an inspection keeps the original trend. Never synthesize recovery until work has been recorded. Keep the result pending until §5.7 has enough comparable evidence.
5. **It waits for the worker.** The next period is given only after the readings of the last one have been processed, so the screens never fall behind the clock.
6. **If it stops.** With no call from the feed for ten seconds while running, the control bar shows "Feed not responding" and the last update time.

| Control | Effect |
| --- | --- |
| **Start** | Starts the synthetic clock and the feed together, or continues after a pause |
| **Pause** | Stops both after the current batch. All other work can continue while paused. |
| **Speed** | Each three-second reservation spans up to 2, 4 or 8 synthetic hours at 1×, 2× or 4×. Split at action boundaries. One uninterrupted day at 1× takes 36 seconds. |
| **Pause at story steps** | Pause once on the first alert for the selected item and at each required decision, booked start and completion. Resume evidence collection explicitly as described in §6.2. |
| **Reset** | After confirmation, saves a copy of the database in `archive/`, restores the starting data and signs everyone out. It resets the whole demo. The last five copies are kept. |

**Reset protocol (ED-25).** Take an exclusive application lock, return 503 DEMO_RESETTING on other requests, drain writers, invalidate outstanding leases, snapshot and verify the archive (§11). Prepare the seed in a temporary database, assign a fresh UUID and previous run_no + 1, clear sessions and pending tasks, record actor and archive reference, then close connections and install the verified file by atomic local replacement. On failure reopen the intact prior file or verified archive and remain paused. Every worker rechecks the run UUID and lease inside its commit transaction. A restored backup also gets a fresh token. Keep five archives. A mid-run restart retains the same token and resumes the last committed checkpoint.

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /feed` | `pm.asset.read` or `pm.feed.reset` | Scoped status for authorized PM users. Administrative reset view contains running/paused state only. |
| `POST /feed/start`, `POST /feed/pause` | `pm.feed.control` | Start or pause; repeating either is harmless |
| `PUT /feed/speed`, `PUT /feed/pause-points` | `pm.feed.control` | Set the speed; turn story pauses on or off |
| `POST /feed/reset` | `pm.feed.reset` or `pm.feed.control` for the complete run | Confirm, archive and restore. Administrative response contains no fleet details. |
| `POST /feed/next` | `pm.feed.run` | Used only by the feed program |
| `GET /updates?after=` | | What has changed since the last check, within the user's scope |

**Angular.** `FeedControlComponent` appears in signed-in PM operational views. Use control rights to show applicable actions. Administrative reset has a dedicated confirmation on Settings. Keep `SyntheticBannerComponent` on every page including sign-in. The Models page requests metadata only. Services are `FeedService` and `PmUpdateService`.

**Tests**
- `DR-02.T1`: running for 60 seconds sends at least 18 batches, and each reading is stored once, including when the feed is stopped and restarted during a batch.
- `DR-02.T2`: pause stops new data and the clock after the current batch, and start continues with no gap.
- `DR-02.T3` checks that uninterrupted requests cover 8 hours at 4× versus 2 at 1×. Split requests must reconcile to the same ordered slices and stop precisely at scheduled boundaries.
- `DR-02.T4` checks that reset restores the starting business state with a new UUID, increments the run counter, removes sessions and opens a verified archive. The same actions reproduce the same business values.
- `DR-02.T5`: recording an inspection without a repair keeps the fault going, and the outcome becomes Follow-up Required.
- `DR-03.T1`: the effect of a new batch appears on open pages within five seconds of being processed, without reloading, and does not disturb filters, selection or an open form.
- `DR-10.T1`: every page shows the banner, every API response is marked synthetic, and each table with a `data_origin` column refuses another value.

### 5.17 Offline learning and hybrid decisions (DR-04)

**One shared bundle and twenty qualification records.** Fit exactly three CPU estimators using the fixed channel roles in §5.18. Train across all twenty profile types and all five duration families. The detector flags unfamiliar combinations, the classifier identifies a pattern and the regressor estimates operating hours to the first observed limit. The catalogue translates a supported pattern into a provisional explanation. Calibrate one pooled radius. Theil–Sen remains independent and runs on every eligible channel.

Each profile progresses from **Pending** to **Qualified** or **Blocked** for a specific revision and artifact. Only the administrator can activate a qualified version. A failure in one profile keeps that profile on the statistical route with its reason. A bundle integrity failure disables the entire artifact. Display trained detection and the selected RUL method separately. A profile on fallback can complete a rehearsal, but cannot count towards full trained coverage.

**Clock and method selection.** Evaluate the formula and raw thresholds on every fresh sample. Score ML on its eight-hour boundary after the minimum history is present. Between boundaries retain the last eligible forecast with its original issue time and usage, and display consumed hours separately. A newly observed breach, invalidating gap, service epoch change, incompatible revision or earlier credible statistical deadline immediately forces reassessment. Do not relabel an earlier model issue as a new prediction. Keep a tighter independent statistical deadline visible for planner review when it precedes the calibrated forecast.

```mermaid
flowchart TD
    G[Offline synthetic histories] --> S[Split by independent equipment]
    S --> F[Shared causal features]
    F --> I[Healthy only · Isolation Forest]
    F --> C[Labelled · boosted classifier]
    F --> R[Observed crossings · one boosted regressor]
    R --> Q[Held-out absolute residuals]
    I --> B[Validate and register bundle]
    C --> B
    Q --> B
    B --> W[Python worker]
    O[Observed readings] --> X[Same feature function]
    X --> W
    O --> T[Thresholds and Theil–Sen]
    W --> H[Evidence fusion and method selection]
    T --> H
    H --> A[Alerts, forecasts, decisions and review]
```

#### 5.17.1 Algorithm choices and contracts

| Computation | Why it fits this demo | Inputs and fitting | Output and validation |
|---|---|---|---|
| [Isolation Forest](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html) | Random partitions can isolate unusual joint patterns in few splits without fault labels. Rare healthy states can also look unusual. | Fit only uncontaminated healthy training windows across normal loads and seasons. Score joint features, including sensor interactions. | A = −score_samples(X), larger means more unusual. Measure false episodes/1,000 healthy hours, novelty recall and precision–recall area against held-out unusual combinations. A is not a probability. |
| [HistGradientBoostingClassifier](https://scikit-learn.org/stable/modules/ensemble.html) | Learns recurring signal patterns across normalized channels. | Fit `normal`, `primary_drift` and `alternate_drift`. Use `classes_` to interpret columns. | Report class scores, precision, recall, F1, macro-F1, confusion matrix and log loss. Map a fault through the component profile only when evidence agrees. |
| [HistGradientBoostingRegressor](https://scikit-learn.org/stable/modules/ensemble.html) | Nonlinear wear rates depend on load and history. Absolute-error loss estimates a conditional median and limits the influence of extreme target errors. | Fit one estimator on eligible pre-crossing degradation windows with observed remaining hours. | One median estimate in operating hours. Add the held-out residual radius in §5.17.4. Measure absolute error, RMSE, bias, coverage, width and abstentions by horizon. |
| [Theil–Sen](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.theilslopes.html) | The median of pairwise slopes resists isolated sensor spikes. Long nonlinear changes can still bias a linear extrapolation. | At each eligible checkpoint use scipy.stats.theilslopes(values, usage_hours, alpha=0.80) on up to 72 recent comparable, distinct usage points since service. No saved fit. | Slope, lower and upper slope bounds, §5.3 ordered times or reason unavailable. Compare error, availability, lead time and empirical range inclusion on identical histories. |

#### 5.17.2 Generate and partition histories

Run `aimi model generate` offline. Use independent NumPy SeedSequence streams for equipment, sensor noise, load, wear and stress. Prepare the following **initial synthetic dataset**. Counts are design inputs. They do not imply passing performance.

| Partition | Per profile | All 20 profiles | Permitted use |
|---|---:|---:|---|
| Train | 240 | 4,800 | Learn references and fit exactly three estimators |
| Validation | 40 | 800 | Select and lock the decision policy and operating thresholds |
| Calibration | 40 | 800 | Compute one pooled residual radius |
| Test | 80 | 1,600 | Evaluate one locked candidate against the statistical route |
| Stress | 40 extra | 800 extra | Report novel combinations, drift, noise and changed wear rates separately |

Generate 400 independent main histories and 40 additional stress histories per profile, 8,800 in all. Split by parent equipment before window extraction. Each synthetic training parent belongs to a single profile cohort. Keep related epochs and augmented copies together. Exclude all presentation assets and their seeds. Reject shared IDs or duplicated trajectories across partitions. Record cohort, support, seed and exclusion counts. Never feed partition identity into the estimators.

- Use the five durations in every main partition. Allocate equal counts per duration. Within each profile and main partition target 40% healthy and 30% for each of the two driver patterns. Distribute integer remainders across durations so both patterns occur in every duration. Include valid context changes, high-load days, transient spikes, gaps and drift. Reserve unseen combinations for stress. Use both contexts for L03. Include representative long runs with sufficient observation time to record crossings even for the busiest 90-day profile.
- Generate a warm-up with at least 72 steady observations. Vary onset, utilization and severity. End at the first observed crossing, an earlier intervention or the recorded observation cutoff. For complete test cases use a cutoff long enough to observe the intended horizon. Keep a separate predeclared subset with short follow-up. Report censoring by profile and duration.
- Fit the forest on verified healthy, uncontaminated windows only. Label known single-driver degradation at or beyond 15% latent progress. Exclude ambiguous earlier wear from classifier fitting. Exclude unsupported or simultaneous patterns from known labels and test their review routing. For L01, primary means bearing wear and alternate means seal loss. Never label a novel combination as a known diagnosis just to fill a class.
- Regress on pre-crossing degradation windows with a known first observed crossing. Target = crossing usage minus prediction usage. Keep censored cases for detection and omit their unknown remaining life from regression and interval scoring. A repair ends the current epoch.
- Generate and score histories incrementally in bounded batches. Use recorded seeds to cap training windows per parent, sampling early, middle and late wear. Preserve all eligible validation and test checkpoints. Cache compact feature arrays to local disk, record peak memory, disk and elapsed time. Run preparation offline before the presentation. Report actual training time separately from the laptop playback budget.

#### 5.17.3 Shared feature pipeline and fitting

The same Python function builds a finite NumPy float64 vector for training, worker inference and explanation replay. Accept only readings observed and available by the decision cutoff. Sort by event time, remove duplicate keys, normalize units and steady load per §5.18, and isolate service epochs. Keep IDs, current raw thresholds and timestamps as audit metadata. Exclude scenario, horizon, actor decisions, generator seed, true wear, future maintenance, eventual crossing, asset ID and synthetic playback speed from X.

Use the ordered slots `primary`, `alternate` and `context` from the profile revision. For each applicable signal, let B be the matched healthy center, R its raw reading and L the limit. Form the dimensionless signed progress indicator `(R − B) / (L − B)`. Use the contemporaneous baseline and limit, and reject zero denominators. The same arithmetic handles a pressure decline and a temperature rise. Store raw readings and units separately for evidence. This observable indicator never uses latent progression.

For each slot include a structural presence bit, latest indicator, distance from 1, and mean, standard deviation and change per 100 operating hours over the last 5, 24 and 72 observations. Compute slopes by centered dot products. Encode a structurally absent third slot with its bit clear and zero-filled features. A missing measurement on a configured channel makes the ML input ineligible. Include the three 24-sample pairwise mean products, load, ambient temperature and usage since installation. Use zero for a structurally absent pair only. This gives 3 × 12 + 3 + 3 = **42 features**. Version their order, units and dtype. Reject inconsistent widths, unaligned observations, nonfinite values and unexpected gaps. Never treat a missing score as zero.

Assess threshold crossings on every valid sample. From 20 distinct comparable readings permit §5.3. Require 72 comparable readings on every required channel before ML, then evaluate once per eight operating hours. At 19, 20, 23, 24, 71 and 72 samples assert the two eligibility flags separately. Clear streaks on replacement, invalidating gaps, profile changes and version changes. An inspection alone preserves the epoch.

`aimi model train` fits these three objects only. Use fixed seeds, bounded CPU threads and early_stopping=False for the two boosted estimators to prevent internal random row splits. Suggested initial settings follow. Record preparation and fit time on the target laptop. Keep data generation, training and evaluation outside startup.

```python
from sklearn.ensemble import (
    IsolationForest, HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
)
forest = IsolationForest(n_estimators=100, max_samples="auto",
                         random_state=seed, n_jobs=1).fit(X_healthy)
fault = HistGradientBoostingClassifier(
    loss="log_loss", max_iter=100, early_stopping=False,
    random_state=seed).fit(X_labelled, fault_label)
life = HistGradientBoostingRegressor(
    loss="absolute_error", max_iter=100, early_stopping=False,
    random_state=seed).fit(X_degrading, hours_to_crossing)
```

Use validation histories to select the forest cutoff and known-fault score threshold jointly. Compare frozen candidates across healthy episode burden and known-fault recall. Break ties by longer median lead time. Preserve the operating point and rejected alternatives. Never refit on calibration or test records.

#### 5.17.4 Split conformal ranges with one regressor

Freeze the estimators, feature schema, eligibility policy and thresholds before calibration. Select the first confirmed, supported known-pattern checkpoint before crossing per eligible independent calibration parent. Apply exactly the same rule on test parents. Count missed, ineligible and censored cases separately. Pool a single absolute residual per eligible parent. Keep per-profile membership counts, including excluded cases. Require at least ten eligible calibration parents per profile for the full bundle. If that minimum is missing, block trained release and log the shortfall. Compute a single radius in operating hours. The individual profile checks in §5.17.6 test whether that radius is useful for each profile.

For nominal coverage 80%, set α = 0.20. Use absolute residuals and the finite-sample order statistic described in [Angelopoulos and Bates, §1](https://arxiv.org/abs/2107.07511). Store n, k, α, q in hours, eligible cohort digest, index rule and regressor checksum. No interpolated percentile, additional quantile estimators or fitted calibration model.

```python
import numpy as np

def conformal_radius(actual, predicted):
    y, p = (np.asarray(v, dtype=np.float64) for v in (actual, predicted))
    if y.ndim != 1 or y.shape != p.shape or not np.isfinite(y).all() or not np.isfinite(p).all():
        raise ValueError("invalid calibration arrays")
    if np.any(y < 0) or np.any(p < 0):
        raise ValueError("invalid remaining hours")
    n = len(y)
    k = (4 * (n + 1) + 4) // 5  # ceil(0.8 * (n + 1)), one-based
    if n < 10 or k > n:         # demo minimum, not a statistical guarantee
        raise ValueError("insufficient independent calibration parents")
    return float(np.partition(np.abs(y - p), k - 1)[k - 1])

def life_range(life, row, q):
    point = float(life.predict(row.reshape(1, -1))[0])
    if not np.isfinite([point, q, point + q]).all() or min(point, q) < 0:
        raise ValueError("unreliable prediction")
    return max(0.0, point - q), point, point + q
```

With ten residuals 1 through 10 hours, k=9 and q=9 h. A test input point of 6 h yields [0, 6, 15] h. This is a unit-test fixture only. Marginal coverage assumes exchangeable eligible calibration and future equipment at the selected checkpoint. It does not establish coverage for every asset, duration, repeated forecast or shifted distribution. Evaluate subsequent updates separately. Reject a missing or mismatched radius and use the statistical path. A zero lower bound requires timing review and does not prove an observed crossing.

#### 5.17.5 Hybrid decision policy (ED-27)

Always evaluate §5.2 independently. At an eligible boundary compute A = −forest.score_samples(X)[0] and the classifier vector. A known candidate requires a non-normal winning class above its frozen threshold. A novelty candidate requires A above its validated cutoff. Scores use different scales and must never be averaged. Apply the first applicable rule while retaining all evidence.

| Condition | Detection and action | Remaining life |
|---|---|---|
| Confirmed limit crossing | Immediate Critical, regardless of history or scores | Zero for the crossed limit, observed rule |
| Missing bundle, failed integrity, unusable inputs, unsupported profile or incompatible operating regime | Keep statistical rules and explicit reason. Do not infer normal from absence | Theil–Sen if eligible, otherwise unavailable |
| Same known candidate for three eligible boundaries | Provisional known fault. Record novelty and deviation as corroboration. If the profile contradicts the label, route to review | Use the single regressor and q only for a supported, consistent fault with eligible inputs |
| Novelty without a confirmed known type | Require three consecutive novelty scores and either persistent deviation under §5.2 or an outlying joint feature on at least two of those boundaries. Open one unclassified Watch with inspection request | Statistical estimate only if supported by a real trend |
| Statistical persistence alone | Preserve the original Watch or Critical. A preliminary score cannot suppress it | Theil–Sen or unavailable |
| No confirmation | Retain subthreshold scores for review. No new ML alert. | Use eligible statistical estimates. |

Define the joint-feature check from healthy training cross-products using frozen validation-selected lower and upper empirical cutoffs. This allows unusual combinations even if individual channels remain in-band. Distinguish plausible unusual combinations from invalid units, unsupported loads or physically impossible values. Score plausible novelty even when the RUL model is outside its supported feature envelope. Refuse regressor extrapolation beyond training support and record which feature failed.

Record onset at first evidence and confirmation at the third qualifying checkpoint. Score once per eight-hour boundary. Three checkpoints span 16 operating hours. A change of candidate resets the streak. Clear ML evidence after three eligible scores below the corresponding cutoff. A service epoch closes earlier streaks. After replacement verify new service evidence under §5.7 without waiting for 72 new ML samples. An inspection keeps the old epoch. Deactivate an issue when all contributing paths clear. Missing data holds the last known adverse state with its age. Closing an alert still requires §5.5.

**First warning wins its timestamp.** If statistical persistence comes first, create the alert immediately. If a classifier or novelty confirmation later describes the same component, service epoch and affected driver, append evidence and revise the recommendation on the existing alert. Preserve original origin, first detection time, prior approvals and audit rows. Apply the same rule when ML comes first. Make one unresolved record per issue group. For novelty use an unclassified group until supported. When a refinement collides with an existing known group, retain the older alert, link the duplicate and preserve both histories in one transaction. Separate independent faults remain separate. Replaying a boundary cannot create a duplicate.

#### 5.17.6 Independent evaluation and tracking

Run `aimi model evaluate` once per locked candidate on untouched parents. Compare the statistical path, forest, classifier and combined policy on the same histories. Count the first confirmed pre-crossing warning per parent. A missed eligible fault is FN. A healthy warned parent is FP. Report incorrect pattern and unknown-to-known errors separately. Precision = TP/(TP+FP), recall = TP/(TP+FN), F1 = 2TP/(2TP+FP+FN). Use healthy alert episodes × 1,000 / healthy operating hours. Measure lead from the first visible confirmation, including processing delay, to observed crossing. Compare paired lead on faults warned by both methods. Report misses alongside lead time.

For each method report eligible, issued, unavailable and censored counts. On matched checkpoints compute signed error e = median estimate − true remaining hours, mean and median absolute error, √mean(e²), bias, inclusive coverage and mean width. Report the fraction within max(10 hours, 10% of truth), counting missing predictions as misses for eligible crossings. Example errors −3 and +4 give MAE 3.5 and RMSE √12.5. Compare both methods at first confirmed known warning, and separately across all scheduled eligible updates. Use identical checkpoint IDs for paired comparisons and flag selection effects. Empty denominators are unavailable and block applicable gates.

**Per-profile activation targets.** Apply the following thresholds separately to each frozen profile revision. A pooled average cannot qualify a failing profile. Use the combined policy for alert metrics and matched regressor and formula estimates for the RUL comparison. Measure interval inclusion at the first eligible confirmed known-pattern checkpoint per independent test parent. Keep later updates separate. Stress results have their own report.

| Measure | Meaning | Needed for activation |
| --- | --- | --- |
| Faults found | Share of eligible test faults with a pre-crossing warning | At least 90% |
| Correct warnings | Share of warned test parents with a fault | At least 90% |
| False warnings | Episodes per 1,000 healthy operating hours | At most 0.1 |
| Warning time | Median operating hours between warning and threshold | Longer than the formulas |
| Remaining-life error | Median absolute error in operating hours | Smaller than the formulas |
| Range reliability | Share of true values inside the early-to-late range | 75% to 90% |

Before activation require at least ten independent eligible test crossings with paired forecasts per profile, positive healthy hours, at least one scored crossing at each duration and both drivers represented. Report every denominator. A missing comparison or failed threshold blocks the affected profile. A locked novelty challenge must include a confirmed unknown and a healthy joint-pattern control. Require no increase in false episodes against the unfiltered forest on identical healthy hours. A failed shared integrity, calibration or novelty check blocks the bundle.

Freeze decisions before opening the test data. A revised shared estimator or cut-off requires new independent evaluation data across all affected profiles. Do not tune the June scenario to the test results. Track the profile revision, class, detection origin, model version, calibration ID, predicted hours, abstentions, coverage and fallback reasons. Use observed outcomes only in PM-F13. Requalification is offline and explicit.

#### 5.17.7 Save, activate and load

1. Persist every evaluation report with its digest. A candidate satisfying the shared checks may be registered for each profile that also passes its own checks. Store exactly three fitted objects under `forest`, `fault` and `life` in a single Joblib file. Write a JSON manifest with all profile revisions, feature order, units, code and library versions, seeds, split checksums, classes, thresholds, calibration, evaluation results and artifact SHA-256. Verify reload parity before promotion. A failed attempt has an evaluation record and no permission to activate.
2. Store the manifest digest in the trusted local registry. Validate path, trusted origin, hashes, dependencies, feature schema and calibration binding before deserialization. [Scikit-learn persistence guidance](https://scikit-learn.org/stable/model_persistence.html) explains why Joblib inputs require trust. Never load an uploaded file or trust a checksum supplied alongside an unknown file.
3. The administrator selects one or more eligible revisions from the same bundle and gives a reason. Verify and smoke-test the new artifact before opening the write transaction. Recheck the digest, permissions and requested rows inside the transaction. An ineligible selection returns `409 MODEL_TARGETS_MISSED` without changing the current release. An artifact switch retires the older active rows atomically. Unselected profiles fall back until explicitly activated. Cache one verified bundle. At startup and on version changes verify estimator types, feature counts and class order, then perform a deterministic smoke inference before making results available. Keep prior releases for authorized rollback. Use one immutable version per decision.
4. On verification failure, missing file, nonfinite prediction, unavailable calibration or inference exception, record a reason, notify the administrator and fall back safely. A failed regressor does not erase valid detection. Invalid bundle integrity disables all ML. Persist inputs, actual scores, outputs and provenance in the same assessment transaction. No default prediction values, hidden labels, playback results or example numbers may enter the prediction path.

#### 5.17.8 Explanation and persistence contract (ED-28)

For each signal group replace its historical values with the matched healthy training reference, rebuild all dependent features and rescore the same frozen estimators. Report signed changes in novelty score, original winning-class score and RUL hours wherever eligible. Keep context fixed. Mark invalid perturbations unavailable. Describe statistical evidence by level, threshold, direction, usage and slope bounds. These sensitivities are descriptive, correlated and non-additive. They do not prove a root cause.

Preserve existing evidence links, method labels, synthetic warnings and comparison with the formula. For a mixed result label detection and forecast separately. Use the existing schema and §7.7 migration as follows.

| Record | Required data and consistency rule |
|---|---|
| pm_model_version | One row per component type and profile revision per attempt, all sharing the artifact and manifest digests for that candidate. Keep the 20 qualification results separate. Store feature schema, one radius and cohort counts in training_json, thresholds and metrics in the existing fields. Failed rows have targets_met=0, a reserved non-loadable artifact marker and explanatory metrics. Reject obsolete signatures for activation. |
| pm_model_result | Keep cutoff, feature order, values, evidence IDs, slot map, profile and epoch in inputs_json. Store the winning classifier score and class, with the matched failure_mode_id for a non-normal winner. Preserve forest score, full class vector, final decision, streaks, attribution, reasons and raw diagnostic output in explanation_json. An unconfirmed or contradicted class is never promoted to a diagnosis. |
| pm_anomaly and pm_forecast | Keep the original detection origin in the anomaly. Log later confirmations in alert snapshots and append-only `demo_event` records, with a stable component and epoch. Store the selected triple and method in the forecast. A threshold crossing uses method `formula`, zero hours and an explicit `observed_limit` reason. Store q only for calibrated results. |
| Existing API and reports | GET /models/{id} returns split counts, gates, calibration and metric breakdowns. GET /components/{cid}/model-results returns authorized evidence and route-specific outputs. The model and RUL exports preserve these fields and missingness. Maintain existing scope and synthetic labels. |

| Method and path | Permission | Purpose |
| --- | --- | --- |
| `GET /models` and `GET /models/{id}` | `pm.model.read` | Aggregate version, profile code, counts, accuracy, calibration and status. Exclude asset IDs, raw inputs, paths and actor details. |
| `POST /models/{id}/activate` | `pm.model.activate` | Anchor version, eligible profile version IDs, reason and expected current digest. Atomic selection under §5.17.7. |
| `GET /components/{cid}/model-results` | | Results, explanations and the formula's result |

**Angular.** `ModelPageComponent` (versions, accuracy beside the formulas, data description, limits), `ModelExplanationComponent` (on asset and alert pages) and `MethodLabelComponent`. Training is run from the command line and has no button. Service: `PmModelService`.

**Tests**
- `DR-04.T1`: the same seed and settings give the same data checksum and the same test results.
- `DR-04.T2` checks disjoint parent sets and excludes all demonstration fixtures and variants.
- `DR-04.T3`: training and the live application calculate identical inputs from the same readings.
- `DR-04.T4`: compare both methods on held-out parent equipment for each profile. Keep stress results separate. A failed profile cannot be activated.
- `DR-04.T5`: with the network off, the model works. With its file removed, the formula is used, the reason is shown, and nothing else stops.
- `DR-04.T6`: startup, hot-day and heavy-load fixtures raise no warning.
- `DR-04.T7` compares signed effects against independent perturbation replay, verifies linked inputs and shows the actual ranking. Do not predetermine which signal ranks first or second.
- `DR-04.T8`: a reading at the threshold gives Critical even when the model says normal.
- `DR-04.T9`: enforce exactly three fitted objects, disjoint parent histories, healthy-only forest inputs, exclusion of ambiguous classification windows and no future fields. Change future readings and assert earlier features and scores are unchanged.
- `DR-04.T10`: exercise sustained joint novelty with normal individual bands, one transient outlier, a known class change and an unsupported load. Require unknown routing without diagnosis, no spike alarm, reset persistence and a documented fallback respectively.
- `DR-04.T11`: check §5.17.4 using ten ordered residuals, permuted inputs, tied values, nonfinite data, insufficient independent parents and a mismatched artifact hash. Require identical q after permutation and no usable ML interval for invalid calibration.
- `DR-04.T12`: re-score the same held-out inputs before saving and after approved reload. Require identical classes and all numerical outputs within absolute tolerance 1e−9. Reject corrupted, untrusted, legacy and wrong-schema bundles before loading.
- `DR-04.T13`: replay every duration with the same bundle. Change future hidden labels only and require identical earlier decisions. Compare class scores, joint evidence, selected methods, interval bounds and attribution with recomputation from recorded features.
- `DR-04.T14`: force a regressor exception, a detector bundle integrity failure, insufficient trend history and an actual crossing. Verify separate detection and RUL reasons, safe statistical fallback, explicit unavailability and immediate Critical respectively.
- `DR-04.T15`: reconcile all metric numerators and denominators with independent evaluation records and both report formats. Keep stress results separate. Reject activation if any required gate lacks evidence.

Run PM-F02 to PM-F05 and PM-F07 acceptance tests on statistical and eligible trained paths. Repeat the same profile revision and inputs. For full release, demonstrate a genuine known-class confirmation and a selected ML forecast for every profile on a separate replay fixture. Record missing trained evidence as blocked. Use AT-14 through AT-16 for the additional checks.

### 5.18 Scenario engine and replay

**Profile catalogue · V3-02 to V3-04 and V3-13.** Each profile identifies one component type, its two possible diagnostic patterns, and a corrective action. The table supplies the seed values. An example asset tag identifies the parent, and a stable component key combines the tag and the profile code. Count distinct parents for readiness. Use a separate service history for each component.

**Synthetic data only.** Named platforms illustrate the applications on the [product page](https://aimilabs.in/products/predictive-maintenance/). They carry no real platform limits or approved maintenance procedures. D, H, W and Q are invented unitless deviation, heat, wear and inspection-error indices. V means vibration in mm/s, T temperature in °C, P pressure in kPa and I current in amperes. Each band gives a normal interval and a directional limit. All profiles use simulated operating hours. For example, L05 estimates time to a simulated inspection threshold only.

The first two channels are the primary and alternate drivers. The third channel on L01 provides context. Match the two suspected conditions to their corresponding drivers in the listed order. A match remains provisional until the assigned technician records findings.

#### Vehicle fleets

| Profile and example asset | Component | Hours/day and bands | Suspected condition by driver | Confirmation check |
|---|---|---|---|---|
| L01 · LV-07 Logistics vehicle | Cooling pump | 10 h · V 1–3 ↑7, P 180–220 ↓120, T 50–70 ↑95 | Bearing wear / Seal loss | Inspect bearing or seal |
| L02 · LV-03 Logistics vehicle | Radiator fan | 10 h · V 1–2 ↑5, T 40–65 ↑85 | Imbalance / Thermal rise | Inspect mount and airflow |
| L03 · LT-01 T-90 / LT-02 T-72 | Engine condition demonstrator | 8 h · H 10–20 ↑50, D 5–15 ↑45 | Heat index rise / Irregular operation | Review simulated trend and inspection note |
| L04 · LB-01 BMP-2 | Transmission demonstrator | 8 h · D 5–15 ↑45, H 10–20 ↑50 | Irregular drive / Heat index rise | Review simulated drive trace |
| L05 · LG-01 Artillery system | Barrel wear demonstrator | 6 h · W 5–15 ↑55, D 5–15 ↑45 | Wear index rise / Inspection drift | Review fictional inspection record |

#### Defence manufacturing

| Profile and example asset | Component | Hours/day and bands | Suspected condition by driver | Confirmation check |
|---|---|---|---|---|
| M01 · M-01 CNC machine | Spindle bearing | 12 h · V 0.5–2 ↑6, T 30–50 ↑75 | Bearing wear / Heat rise | Inspect spindle and temperature history |
| M02 · M-02 Production drive | Motor | 16 h · I 8–12 ↑18, T 40–65 ↑90 | Excess load / Cooling issue | Check load record |
| M03 · M-03 Precision measurement station | Calibration reference | 8 h · D 1–5 ↑18, T 18–24 ↑35 | Reference drift / Thermal sensitivity | Compare with fictional reference |
| M04 · M-04 Quality-critical production line | Inspection head | 12 h · Q 1–4 ↑14, D 5–15 ↑45 | Inspection error / Reference drift | Review mock inspection sample |
| M05 · M-05 Process cooling line | Supply pump | 16 h · P 180–220 ↓120, V 1–3 ↑8 | Flow loss / Bearing wear | Inspect simulated inlet |

#### Combat aviation and ground support

| Profile and example asset | Component | Hours/day and bands | Suspected condition by driver | Confirmation check |
|---|---|---|---|---|
| A01 · A-01 Ground support cart | Auxiliary cooler | 8 h · T 20–35 ↑55, P 140–180 ↓90 | Cooling loss / Flow loss | Inspect filter |
| A02 · A-02 Air support unit | Compressor | 6 h · P 500–600 ↓380, T 45–65 ↑90 | Leakage / Thermal rise | Inspect seal and trend |
| A03 · A-03 Su-30MKI | Engine condition demonstrator | 6 h · H 10–20 ↑50, D 5–15 ↑45 | Heat index rise / Irregular operation | Review synthetic engine summary |
| A04 · A-04 Tejas LCA | Avionics mission-system demonstrator | 8 h · D 5–15 ↑45, H 10–20 ↑50 | Self-test drift / Thermal deviation | Review fictional self-test record |
| A05 · A-05 Rotorcraft | Transmission demonstrator | 6 h · D 5–15 ↑45, H 10–20 ↑50 | Condition drift / Heat index rise | Review synthetic inspection record |

#### Naval platforms

| Profile and example asset | Component | Hours/day and bands | Suspected condition by driver | Confirmation check |
|---|---|---|---|---|
| N01 · N-01 Surface vessel | Auxiliary circulation pump | 18 h · P 220–260 ↓145, V 1–3 ↑8 | Flow restriction / Mount movement | Review inlet and vibration |
| N02 · N-02 Subsurface vessel | Auxiliary generator | 12 h · T 55–75 ↑100, I 25–35 ↑48 | Cooling loss / Excess load | Review coolant check |
| N03 · N-01 Surface vessel | Main propulsion demonstrator | 18 h · D 5–15 ↑45, H 10–20 ↑50 | Drive index drift / Thermal deviation | Review mock inspection |
| N04 · N-03 Surface vessel | Gas turbine demonstrator | 12 h · H 10–20 ↑50, D 5–15 ↑45 | Heat index rise / Condition drift | Review synthetic trend |
| N05 · N-02 Subsurface vessel | Combat-system availability demonstrator | 12 h · D 5–15 ↑45, H 10–20 ↑50 | Self-test drift / Thermal deviation | Review mock availability check |

#### Service options and evidence

| Profile | Corrective work | Skill | Hours | Kit | Post-service evidence |
|---|---|---|---:|---|---|
| L01 | Replace pump | Mechanic | 3 | pump | V and P return to band |
| L02 | Service fan | Mechanic | 2 | mount | Stable vibration under matched load |
| L03 | Service demo module | Mechanic | 4 | engine | Both indices return to band |
| L04 | Service demo unit | Mechanic | 4 | drive | Drive index stable |
| L05 | Renew demo component | Inspector | 3 | inspection | Fresh epoch and baseline wear index |
| M01 | Replace bearing | Fitter | 4 | bearing | New epoch and normal V |
| M02 | Service drive | Electrician | 3 | drive | Both channels normal |
| M03 | Recalibrate station | Metrologist | 2 | reference | Post-check within reference band |
| M04 | Adjust inspection head | Inspector | 3 | optics | Accept new sample within band |
| M05 | Service pump | Fitter | 3 | inlet | Stable pressure |
| A01 | Service cooler | Fitter | 2 | filter | T normal at matched load |
| A02 | Replace seal | Fitter | 3 | seal | Pressure recovers |
| A03 | Service demo module | Fitter | 4 | engine | Indices stable in steady operation |
| A04 | Service demo electronics | Electrician | 3 | avionics | New self-test record and stable indices |
| A05 | Service demo drive | Fitter | 4 | drive | Both indices stable |
| N01 | Service pump | Mechanic | 4 | inlet | Pressure restored and stable |
| N02 | Service cooler | Electrician | 5 | cooler | T restored at matched load |
| N03 | Service demo drive | Mechanic | 4 | propulsion | Both indices normal |
| N04 | Service demo turbine | Fitter | 5 | turbine | Stable indices after service |
| N05 | Service demo electronics | Electrician | 3 | electronics | Self-test evidence and separate status record |

Each row also offers a one-hour inspection using the same skill and no kit. Inspection records evidence and preserves the wear trend. Corrective work consumes one matching kit and resets only the serviced component. Seed one kit of each required type per site, one qualified technician per skill with 480 minutes per day and one day of preparation. One correction on one asset cannot clear an alert on a different component. Require the listed check and five fresh, comparable post-service samples with every relevant channel in range. Incomplete checks stay Awaiting Evidence. New abnormal evidence takes precedence.

#### Fixture composition

| Fixture | Parent assets and components | Parents | Expected hourly slots |
|---|---|---:|---:|
| `june` | LV-01 through LV-12 each carry L01 and L02. The table names the two highlighted assets. | 12 | 60 |
| `land-extra` | LT-01 and LT-02 each carry L03. LB-01 carries L04. LG-01 carries L05. | 4 | 8 |
| `factory` | M-01 through M-05 each carry the corresponding M profile | 5 | 10 |
| `air` | A-01 through A-05 each carry the corresponding A profile | 5 | 10 |
| `marine` | N-01 carries N01 and N03. N-02 carries N02 and N05. N-03 carries N04. | 3 | 10 |

One database represents one run. Use the groups FLEET-NORTH and FLEET-SOUTH in June, LAND-EXTRA for the supplementary fixture, FACTORY for manufacturing, AIRCRAFT and SUPPORT for aviation, and VESSELS for naval platforms. Load only the selected fixture’s assets and scripts. Keep profile definitions available for validation across all five fixtures. Use a new run UUID and authorization for every switch. At nominal 1× multiply hourly slots by two, then reconcile drops. A profile count, an asset count and a signal count answer different questions.

#### Operating contexts and published applications

- **L03 high-altitude case.** Apply a separate fictional `high_altitude` context to LT-02 and keep LT-01 in `standard`. Offset its healthy index bands and limits by the same two synthetic points. Classify and normalize against that context. A healthy switch creates no warning. A sustained later deviation still opens one issue. If the context is unknown, withhold the assessment and give the reason.
- **Factory exchange.** Load three fictional DPSU-style site files via the scoped site import in §5.14. Use demo codes `DPSU-A`, `DPSU-B` and `DPSU-C` to illustrate the HAL, BEL and BEML examples. Map A to M-01/M-02, B to M-03/M-04 and C to M-05. Each local file identifies site, equipment tag, component code, channel, value, unit, observed time and an external reference. Reject mismatched sites and units. Preserve the original observation time and central receipt time. Require one consistent result after an identical retry. Use synthetic records with the site code in each external reference. A corrected submission must explicitly reference the earlier record. No external connection, vendor file compatibility or partnership is implied.
- **M03 and M04.** For calibration capture the synthetic reference, before and after deviation and inspector. For quality checks capture the sample ID, observed Q and disposition. Keep both versions linked to the work record. An unverified result stays open.
- **A04 and N05.** Show the component check, recorded subsystem status, parent availability and evidence age separately. Use the three-state record `available`, `unavailable` or `unknown` for the subsystem. Use a 24-hour synthetic freshness limit for this subsystem event. Missing or expired evidence yields unknown. Retain the underlying event for display. Neither a warning nor a clear check writes the parent’s availability. For aircraft readiness, count A-03 to A-05 only and show the two support units separately. When showing a system-specific count, include only parents with that system. A04 and N05 each have one applicable parent in their own fixture.

#### Configuration contract

Load the UTF-8 catalogue as configuration. For the portable JSON, treat defaults as shared values and apply the fixture bindings after creating each profile. Example tags in the June table are highlights. The importer resolves codes to UUIDs through the master-data service. Create one component type per profile, one `demo_profile` per (type, revision) and one `pm_failure_mode` per (type, revision, issue group). Keep `primary_drift` and `alternate_drift` as stable issue groups. Assign the L01 context channel to the primary group for grouping only. An isolated context breach always receives its own immediate threshold check. The two L03 examples share configuration and have independent histories.

Validate all twenty codes, signal units, directional limits strictly outside bands, positive widths, valid hours, required resources, profile-to-asset assignments and supported contexts. Check the JSON against the tables before import. Resolve the fixture and freeze its canonical configuration and SHA-256 before the first tick. Record profile, revision, mode IDs, context, epoch and method in evidence and exports. Reject runtime edits to a frozen configuration. Publish a new revision for changes.

Use `demo_profile.config_json` for the public configuration, `demo_run.manifest_json` for parent bindings and frozen revisions, `pm_observation.context_json` for measured context and service epoch, and `pm_outcome.basis_json` for structured checks linked to a completion ID. For A04/N05 use an append-only `demo_event` of kind `subsystem_status` with parent and component keys, status, observed/received times, check ID, actor and reason. Validate scope and replay the latest effective event as of the chosen cutoff. Store a correction as a new event. Record evidence before calculating outcome. No extra SQL table is needed.

Use a two-hour synthetic freshness limit for each required channel in these hourly fixtures. Regular explicitly stopped intervals are excluded from steady-state windows. They count as reported slots, never as missing readings or operating usage. A new shift must provide valid current observations before any new forecast. Each asset uses a contiguous shift from 06:00 site time. Its first hour is startup, followed by steady operation. Alternate low and high steady load by day. Use the lower and upper half-band midpoints respectively. Startup uses the upper band edge with a separate allowance of 10% of the band width. Stopped samples carry zero usage increment. Normalize steady values to the common midpoint and translate the limits by the same offset for trend fitting. Check threshold crossings against the raw value and applicable limit. Use ε = 0.000001 signal units per operating hour. Only steady, aligned, valid readings enter the comparable series.

**Generator.** Import 60 historical days, extending history if needed for 72 comparable steady readings. Select D from 7, 14, 30, 60 or 90 days. Compute U as planned operating hours over D days from onset. Reject U=0. Set severity k in [0.25, 2], default 1. For accrued operating hours u, set progress = min(1, k·u/U). For the selected driver generate baseline + progress × (limit − baseline) + noise × (1 − progress). Use bounded noise within ±2% of band width keyed by seed, component, channel, epoch and sample time, independent of batch, UUID and wall clock. For L01 bearing wear, add a temperature increase only after progress exceeds 0.5. Increase linearly to at most 10% of the band width and keep it in range. Other non-drivers follow their healthy context unless explicitly selected. Keep hidden timing and labels inside the generator. Only measured values, actual actions and observed context reach the application.

**Scenario compatibility.** Keep S01–S14. Add no new database codes. S02 is a bearing case for L01 or M01. S03 requires T, S04 requires falling P and the default S05 requires V. Use S08 for drift. For any profile, a progressive single-driver script uses S05 with `variant=directional` and a validated primary or alternate channel. Preserve the original vibration-only S05 default. The server resolves the variant from the immutable scenario creation event. Keep S09 as a script composing two distinct component scenarios. Record profile and channel in all results. Reject invalid selections with 422. The context and facility checks extend S01/S06 and the outcome checks extend S10/S11.

| ID | Scenario input | Observable acceptance condition |
|---|---|---|
| S01 | Healthy, two shifts | No persistent warning |
| S02 | Bearing wear on V with lagging T | One grouped issue, no duplicate on continued wear |
| S03 | Temperature rise | T appears in evidence |
| S04 | Pressure decline | Before breach, ordered positive formula bounds for a stable decline |
| S05 | Sustained vibration rise, or the explicit directional variant above | One issue per affected driver, with its actual channel and direction |
| S06 | Disconnect one required channel for longer than freshness | Actual count falls, age increases, no invented zeros |
| S07 | One isolated spike outside normal but below limit | No persistence alert on the formula path |
| S08 | Instrument bias grows to half a band width over 24 samples | Preserve raw evidence, no automatic confirmed diagnosis |
| S09 | Overlap S02 and S04 on different components | Independent issues, no cross-asset writes |
| S10 | Complete a corrective job | Feed returns to baseline, verification waits for evidence |
| S11 | Complete inspection only | Wear continues, follow-up when abnormal |
| S12 | Defer booking beyond act-by | Overdue and conflict stay visible |
| S13 | Replace component via job | New epoch, old history retained, no inherited trend |
| S14 | New component with 19 comparable samples | No trend forecast, next review supplied |

**Concurrency and speed.** Allow at most one active signal writer per component/channel. Reject overlaps with 409. Apply disconnected masks after physical simulation. A stopped scenario stops new progression and retains its last physical state until service or reset. Pause freezes synthetic time. At 1×, 2× and 4× process respectively 2, 4 and 8 hourly slices per three-second request. Split at a story boundary, booking or manual action. Evaluate slices in event order, including intermediate alert transitions. Record the unused interval for the next reservation. Backpressure slows wall time only. For each D run a no-intervention branch and record first visible warning, actual crossing, missed events and achieved calendar lead. Compare ordered measurement and decision digests at each speed excluding incidental IDs and receipt times.

**Run ledger.** Store a committed batch manifest with each source import. Account for every slot as valid or missing. Quarantine malformed data and reject incomplete accounting without advancing time. An identical signal/time/value/context retry is a no-op. A differing value for the same key creates a conflict for manual review. Recompute delayed observations in observation-time order within the original epoch. Preserve previous forecasts and decisions. Publish status only after work through the checkpoint finishes. Track acknowledgements by run and sequence even after the API cache expires. Replaying a scenario restores the seed via §5.16 and reapplies the signed-in presenter's saved action script at the same synthetic times after reauthorization. Compare business results, never audit timestamps.

**June fixture.** S02 starts at shift opening on 3 June with D=14 and k=1. Each shift has ten operating hours. Use a start-of-hour observation convention. After 140 completed operating hours the next running sample is 17 June at 06:00. Preserve an untreated branch for measuring lead time. The first 60 hours of wear end on 8 June. The first 70 hours end on 9 June. Check for secondary temperature change only in the next operating shift from 10 June onwards. Never expose the future schedule to inference or use a future event as a reason to approve work. Actual observations decide alert order and urgency.

### 5.19 Supervised playback

**V3-06.** A presenter selects a preloaded journey and a speed. Keep three timed June presentations. Quick targets 180 s at 4×, standard 300 s at 2× and technical 900 s at 1×. Ten uninterrupted synthetic days at 1× take 360 s. Budget the remainder for evidence, planning and outcome review. Quick summarizes intermediate actions, standard compares forecasts and windows, and technical includes fallback, negative checks and history. For the other three journeys use standard speed and report elapsed time separately. Wait for recorded results before advancing. On a missing condition, pause and explain the reason.

```mermaid
stateDiagram-v2
    [*] --> Healthy
    Healthy --> Monitoring: baseline verified
    Monitoring --> Warning: actual anomaly and alert
    Warning --> Proposed: forecast and recommendation
    Proposed --> Booked: scoped approval and reservation
    Booked --> Working: booking due and assigned actor
    Working --> Evidence: completion recorded
    Evidence --> Summary: verified outcome and closure
    Evidence --> Review: persistent abnormality
    Review --> Proposed: new recommendation
    Summary --> [*]
```

1. Check the fresh run, profile revision, selected method and actors. Start S01, then the configured progressive scenario at the signed fixture boundary. Follow the worker checkpoint and the first actual alert. Show its source. The presenter can resume monitoring the same alert while the other method accumulates evidence. A timeout pauses with an explanation.
2. Require a current recommendation and a supported forecast before the planned corrective branch. Re-read the version after each evidence update. For an unclassified alert, offer inspection and wait for review. For supported corrective work the named planner calls decision, allocation, assignment and booking endpoints. Re-evaluate all constraints at commit. Never automatically override a conflict.
3. At the booking boundary the assigned synthetic technician starts work. Complete after the actual simulated job interval. The planner resumes the feed and waits for verification. Close only on resolution. Read readiness, observed downtime and estimated savings. Finish with the scoped summary.
4. Each transition stores expected version, actor, event and checkpoint. Use a stable idempotency key per transition and reconcile any committed action before retry. Pause on missing permission, revoked assignment, stale version, absent evidence or 30 real seconds without expected processing progress. Paused manual intervention invalidates pending actions. Resume by recomputing predicates. Stop cancels orchestration only. Restart uses a new run after archive and sign-in.
5. Require explicit presenter consent per run for script and named synthetic actors. Each actor has a normal restricted session. The server validates actor authority and presenter scope on every action, logs both identities and blocks arbitrary actor substitution. The scheduler cannot grant permissions. After process restart require fresh consent.

### 5.20 Offline reports

**V3-07.** Generate PDF and UTF-8 CSV locally for every kind below. Use a pinned offline PDF renderer with bundled fonts and Python csv. Freeze normalized source values and ordered IDs in a read transaction. Render outside the transaction. Store the immutable snapshot, renderer version, file bytes and SHA-256 in the same run. Scope-check creation and download, including any archived retrieval. A changed scope denies access. Use stable sorting by event time then ID. Escape spreadsheet formulas in text fields, preserve numeric types and quote multiline cells. CSV carries repeated metadata columns and one row per detail item. For no data return a labeled empty result with zero count. PDF includes page numbers, metadata and the same totals.

| Kind | Source and required result |
|---|---|
| health | §5.1 assets, conditions, drivers and freshness |
| sensors | Observations with units, observed/received times and gaps |
| anomalies | Anomaly history, onset, detection, severity and evidence |
| rul | Forecast versions, method, range, utilization, reasons and dates |
| recommendations | Recommendation snapshot, options, evidence and decision |
| schedule | Bookings, revisions, resources, window and conflicts |
| completion | Job completion, finding, observed downtime and verification |
| readiness | §5.8 group counts, minimum, denominator and projection |
| downtime | Union of actual stop intervals by asset and comparison period |
| savings | §5.9 assumptions, currency, observed costs and estimated difference |
| model | Registered version, cohort sizes, metrics, exclusions and gate status |
| history | Scoped decision events, actor, synthetic and real time, reason |
| summary | Scoped health, alert, booking, outcome, readiness and cost totals |

Include SYNTHETIC DATA · DEMONSTRATION, run ID, scope, parent tag where authorized, component, profile code and revision, context, service epoch, time zone, as-of boundary, generation time, observed versus estimated labels, detection origin, selected forecast method, model version or fallback cause and assumptions. Preserve the first warning and confirmation as separate events. The aggregate model report lists one row per profile with qualification, sample counts and actual scores. Provide no asset IDs in that report. Include applicable calibration and quality checks or subsystem status in completion and readiness reports. Verify the PDF against the CSV from the same authorized snapshot. Retain archived files with the run under §11.

### 5.21 API contracts for the new workflows

**State rules.** A run starts ready. Starting the feed enters running, pause completes the current slice and enters paused, resume returns to running. Stop is terminal for that script. A completed script enters done. Reset and replay require a fresh UUID. Each reserved batch owns one version until ack or cancellation. Stage availability changes with readings under the same token and publish both in one transaction. Queue other commands until this boundary. Scope batch retries by run, sequence and payload digest. Never advance the worker past a manual intervention.

For file responses send X-Data-Origin: synthetic and include the label in the file. For errors include data_origin in the problem body. Use a dedicated report ID per immutable format. For paired output, allow an optional source_report_id to reuse the same authorized snapshot with the alternate format. Validate requester, scope, kind, run and as-of equality before reuse.

All paths here use `/api/v1/pm` under §3.5. JSON is strict. Identifiers are opaque strings. Follow §3.1 for instants and dates. Version and sequence numbers start at one. GET is read-only, uncached across users and safe to repeat. Commands require `Idempotency-Key`. Authorize before replay. Reject a changed body, stale run or stale version with 409. All run commands include `run_id` and `expected_version`. Initial profile and run creation precede a run. Model activation carries the expected artifact digest. Existing mutable rows still require `If-Match`. Use 200 for reads or completed commands, 201 for creation and 202 for queued reports. Apply §9 errors. Clients submit findings and statuses, while the backend calculates all outcomes and forecasts.

| Method and path | Required permission | Input → result and validation |
|---|---|---|
| POST /profiles | pm.master.manage | Resolve catalogue code and component type, revision, domain, ordered signals, bands, units, limits, modes, actions, hours, context and epsilon. Return profile ID and digest. Reject changes to frozen revisions and unknown fields. |
| GET /profiles | pm.asset.read | component_id → scoped published profile revisions and supported channels, exclude generator internals |
| POST /runs | pm.feed.control | Seed, selected fixture, profile IDs and script digest → run ID, version and state. Require scope over the entire selected fixture. Create only on a clean seed after initialization or authorized reset. |
| GET /runs/{id} | pm.feed.control | ID → state, version, last committed sequence, clock and scoped scenario statuses. No private fault schedule |
| POST /runs/{id}/scenarios | pm.feed.control | Component ID, profile ID, S01–S14 code, optional approved variant, selected channels, days, severity and start_at → scenario ID and version. Validate eligibility and future boundaries. Bind the variant in the immutable scenario creation event. |
| POST /scenarios/{id}/commands | pm.feed.control | action start, pause, resume or stop → state, effective_at. Pause freezes the shared clock. Reject terminal restart |
| POST /feed/batches/{seq}/ack | pm.feed.run | import_id, digest, expected, received, missing, end_at → committed_seq, clock. Require reservation, matching staged rows, contiguous sequence and reconciled slots |
| POST /runs/{id}/playback | pm.feed.control | Journey, mode, script digest, actor IDs and consent → checkpoint and version. Verify the journey matches the fixture and authorized actors. |
| POST /runs/{id}/commands | pm.feed.control | action pause/resume/stop/replay, reason, consent if resuming, confirm for replay → state, checkpoint or reset receipt. Replay invokes §5.16 and requires new sign-in |
| GET /runs/{id}/events | pm.feed.control and pm.history.read | after_seq → scoped event page, next_cursor. Restrict to authorized actors and objects. |
| POST /components/{cid}/subsystem-status | pm.availability.record | A04 or N05 only. Status, observed_at, check reference and reason → scoped immutable event. Derive parent, actor and received_at on the server. Never update parent availability. |
| GET /components/{cid}/subsystem-status | pm.asset.read | as_of → latest applicable subsystem event, freshness, evidence reference and parent availability at the same cutoff. Unknown when missing or stale. |
| POST /reports | pm.asset.read plus pm.history.read for history | kind from §5.20, format pdf/csv, scope_ids[], from_at, to_at, as_of → report_id, state. Reject inverted range, future snapshot or mixed scope |
| GET /reports/{id} | same as creation | ID → state, as_of, digest when ready, sanitized error if failed. Only requester within current scope |
| GET /reports/{id}/file | same as creation | ID → attachment with matching MIME, length and checksum. 409 until ready. Recheck requester and all scope IDs |

Existing `POST /readings` and availability submissions carrying a run ID, sequence and reservation token stage the feed payload until acknowledgment. Ordinary imports remain synchronous at ingestion. Existing `/feed/next` returns run ID, version, sequence, token and start/end. Only the feed loads future progression scripts. The scenario creation event is the authoritative variant binding. Include its digest in the reserved batch manifest. Inference repositories cannot query scenario definitions or future events.

Extend the existing completion and correction requests with a typed `check_evidence` object. Collect reference and before/after readings for M03, a sample ID and disposition for M04, and the subsystem check reference for A04/N05. Validate units, IDs and observation times at commit. Where a later check is needed, complete the work as Awaiting Evidence and append a correction with reason when the check is available. Save the submitted check with the first outcome row for that completion, then carry its reference to each derived outcome. Corrections preserve the earlier evidence. A failed check requires follow-up. A successful check alone cannot resolve an issue.

**Contract tests.** For every route exercise the allowed role, anonymous call, wrong permission, out-of-scope object, invalid type and unknown ID where applicable. For each mutation repeat the body, alter it under the same key, then simulate concurrent requests with different keys and the same version. Expect a single committed effect. Validate content types, synthetic metadata and state after reconnect.

---

## 6. Demo story

### 6.1 Setting and starting data

Everything here is invented. The synthetic clock starts on Monday 1 June 2026 at 06:00, with 60 days of earlier readings already loaded through the import API.

- **Fleet:** 12 logistics vehicles. `LV-01` to `LV-10` are in group `FLEET-NORTH`, `LV-11` and `LV-12` in `FLEET-SOUTH`. Each runs 10 hours a day and has a cooling pump (vibration, bearing temperature, outlet pressure) and a radiator fan (vibration, motor temperature).
- **Readiness:** `FLEET-NORTH` must keep 8 vehicles available. 9 are available; `LV-10` is in long-term repair.
- **The story pump:** `LV-07`, operational importance 3. Hidden bearing wear starts on 3 June and would reach the maintenance threshold on 17 June if nobody acts. The application does not know this.
- **Other prepared cases.** LV-03 runs hot under heavy load but remains within the applicable profile. LV-05 has a silent pump temperature sensor. The rest of the fleet continues to report.
- **Resources:** one pump kit in stock, one mechanic with 8 hours a day, 1 day of preparation lead time. The repair takes 3 hours.
- One account for each role. Passwords are in `demo-accounts.txt` on the laptop.

| Window for `LV-07` | Expected check result |
| --- | --- |
| 9 June, 08:00 to 12:00 | Conflict: `LV-04` already has planned downtime, so 7 vehicles would be available and the minimum is 8 |
| **11 June, 08:00 to 12:00** | Feasible and recommended: 8 vehicles stay available |
| 16 June, 08:00 to 12:00 | Conflict: after the act-by date |

**Fixture expectations.** Freeze the demonstration before evaluation. At P8 record the first alert, any later confirmation, selected forecast, act-by date, window decisions and evidence. The intended June outcome is a booking on 11 June. The expected act-by range is 11–15 June. Preserve any discrepancy as a failed fixture check. Show actual constraints, retain the blocked state and investigate without forcing a result. Version any changed scenario and keep the original record.

### 6.2 Steps

| # | Who and screen | Action | Data | Expected result |
| --- | --- | --- | --- | --- |
| 1 | Planner, `ReadinessPageComponent` | Sign in, press **Start** | 120 expected slots, 118 valid and 2 missing at 1× every three seconds | The synthetic-data banner is visible. Synthetic time moves on 2 hours with each batch. `FLEET-NORTH` shows 9 of 10 available, 90%. |
| 2 | Planner, `AssetListPageComponent`, then `AssetDetailPageComponent` | Open `LV-07`, then look at `LV-03` and `LV-05` | Normal readings until 3 June, then slowly rising vibration on `LV-07` | The charts grow by themselves. `LV-07` is still Healthy. `LV-03` is hot under load with no alert. `LV-05` is Unassessed, with the missing signal named. |
| 3 | Planner, Alerts | Pause on the first warning for LV-07 | Actual first visible event | Retain its time, severity and method. Expect one issue before the threshold. Show an unclassified Watch if evidence is incomplete. For a qualified run check for corroborating known-pattern evidence by 8 June, subject to the observed recording times. |
| 4 | Planner, Alert detail | Review evidence. Resume observation on this alert if further evidence is needed. | Vibration, pressure, temperature, operating context and comparison | Show the measured ranking and actual forecast method. No required temperature contribution before the later shift. Add confirmation to the same alert. Display remaining hours, uncertainty and act-by date or the reason for withholding them. |
| 5 | Planner, Alert detail | Acknowledge, assign an owner and review date, then approve the current supported action | Latest recommendation version and evidence | Confirm provisional bearing wear only as a hypothesis. A supported replacement creates a Planned job. Newer evidence requires a fresh approval screen. Otherwise inspect or hold with reason. |
| 6 | Planner, Schedule | Compare windows, inspect preparation time, reserve one kit, assign the technician and confirm a feasible stop | Current constraints | In the target fixture 11 June preserves eight vehicles. Mark 9 June passed if appropriate. Reject 16 June only when the actual timing check fails. Pause on any discrepancy. |
| 7 | Leader, `ReadinessPageComponent` | Press **Start** as planner, then watch as leader | Readings to 11 June | The projection shows 8 available on 11 June, with no shortfall. If the pump worsens, the same alert is updated and no second one appears. |
| 8 | Technician, `MyJobsPageComponent`, then `JobDetailPageComponent` | The feed pauses at 11 June 08:00. Start the job; the planner then restarts the feed. | The feed then reports `LV-07` unavailable | The job is In Progress. Current availability becomes 8 of 10, 80%. The technician cannot change jobs assigned to others. |
| 9 | Technician, Job detail | End the simulated intervention at 11:00, record confirmed wear and replacement and enter parts cost | 08:00–11:00 effective downtime | Three hours observed. Awaiting Evidence until sufficient comparable readings arrive. Separately test a delayed entry at noon, retaining both the actual end and recording time. |
| 10 | Planner, `JobDetailPageComponent` | Let the feed run | The feed sees the replacement and sends healthy readings | After at least five comparable readings, the outcome becomes **Resolved**. The before-and-after chart shows the fall in vibration. `LV-07` is available again and Healthy. |
| 11 | Planner, `AlertDetailPageComponent`, then `HistoryPageComponent` | Close the alert as "Confirmed resolution" | The whole chain | History shows the warning, approval, booking, finding, result and closure, each with person, time and reason |
| 12 | Leader, `CostImpactPageComponent` | Compare with repair after breakdown, assumed at 10 hours of downtime | Recorded downtime and assumptions | 7 hours of avoided downtime, labelled Estimate, beside 3 hours labelled Observed |
| 13 | Planner, `FeedControlComponent` | Press **Reset** | Starting data | The clock returns to 1 June. The finished run is in the archive. Repeating the story gives the same figures. |

**Another ending.** If the technician records an inspection only, the fault continues. Readings after the work are abnormal, the outcome becomes **Follow-up Required**, and the alert returns to Acknowledged.

**Both alert orders.** Test a statistical warning followed by classifier confirmation, then the reverse. The earlier warning is visible immediately in both. Continue the same simulated run until a supported recommendation is ready. A new classifier result takes three consecutive eligible checkpoints spaced eight operating hours apart. Do not hold the clock while waiting for new evidence. Preserve a single alert and the measured time of each event. If the recommendation changes during approval, reload the difference.

**Formula rehearsal.** Disable inference for a separate run, show the statistical method and fallback reason, and record the real first warning. The latest decision time for the planned stop with one day of preparation is 10 June at 08:00. An earlier alert is permitted. A missing forecast, late decision or unsafe window pauses the booking branch with the recorded reason. The planned scenario passes only if its checks succeed. Never force a date or a diagnosis.

### 6.3 Added after the Advanced features are built

| Addition | Features | Expected result |
| --- | --- | --- |
| At step 6, compare 9 June with 16 June using a frozen planning snapshot before 9 June | PM-F10 | Recompute availability and timing from that snapshot. Verify a shortfall and late alternative in the designated fixture without changing the approved plan. |
| Compare the ten `FLEET-NORTH` pumps for the same pattern | PM-F11 | Affected, assessed and unassessed counts, with `LV-07` among the affected |
| Plan a second pump job with only one kit in stock | PM-F12 | Only one job has confirmed parts; the other shows its earliest feasible window |
| After step 11, open the forecast review | PM-F13 | The warning counts as confirmed. The forecast is unverified, because the pump was replaced before the threshold. Results can be viewed by method. |
| Stop reports from `FLEET-SOUTH`, then import them late | PM-F14 | The assessment goes stale, then updates with both the original and central times |

### 6.4 Test

DR-05.T1 automates steps 1–13 with evidence timestamps and method-specific checks. DR-05.T2 requires an independent presenter to perform the same sequence from the guide. Run each twice from equivalent starting states on each eligible path. The formula-only rehearsal may pass with trained runs marked blocked. Full release requires both paths and all four journeys below. Use separate browser session contexts for the planner, technician and leader so one sign-in cannot change the actor in another view.

### 6.5 Four domain journeys

**Setup.** Choose one fixture per run. Reset between journeys, verify the profile digest and sign in as the named planner. Day 1 starts at 06:00 local time after 60 historical days. Start the factory, air and marine scenarios at that boundary with a 30-day nominal duration and severity 1. Freeze the script and compare actual lead time with its untreated replay. For each journey show the evidence, compare two candidate dates, approve a supported action, assign the job, record the work, verify the result and export a scoped summary.

| Journey | Evidence and choice | Pass condition |
|---|---|---|
| J1 · June fleet · L01 | Follow §6.2. Compare the three windows. Rehearse inspection-only and replacement on separate runs. | Preserve the minimum of eight, verify both endings and reconcile three observed hours with seven estimated hours avoided in the intended replacement case. |
| J2 · Factory · M01 | Inspect spindle vibration and temperature. Compare a committed production interval with a free four-hour stop. Check one fitter and bearing kit. | Reject the committed interval. The technician records the bearing change and a new epoch. Verify five readings and show the production group’s capacity. Then demonstrate M03 calibration and M04 sample checks on the same factory fixture in separate cases. |
| J3 · Aviation · A04 | Review the synthetic avionics self-test trend. Compare an unavailable electrician window with a free three-hour one. Record the subsystem check separately. | Reject the unavailable resource. Show inspection-only follow-up and verified corrective work in separate runs. A missing subsystem check stays unknown. Count three aircraft separately from two support units. |
| J4 · Naval · N03 | Review the propulsion trend on N-01. Compare a new outage with an existing four-hour service stop. Show N01 auxiliary pump data beside N03 and N05 status on N-02. | Prefer existing downtime when feasible. Count N-01 once. Verify the propulsion work, preserve the auxiliary pump history and report four observed hours once. A missing N05 report leaves that subsystem unknown. |

**Candidate setup.** For J2–J4 seed service hours 08:00–16:00 on each site-local day. Let B be the first such day starting at least 24 hours after the actual recommendation. On odd-numbered fixture days seed a four-hour M01 commitment, no electrician capacity for A04, and an existing four-hour stop on N-01. Leave even days free. Compare the next odd and even days on or after B. Use one own-site skill and matching kit. Evaluate only feasible windows before the actual conservative boundary. The existing naval stop covers the proposed work without a second loss of availability. Hold the journey and report its actual result when the forecast or resources do not support either window.

**Counts and recovery.** In addition to June, initialize five factory assets with a minimum of four, three aircraft with a minimum of two, two support units with a minimum of one and three vessels with a minimum of two. Initially all are recorded available. Show 4/5, 2/3 and 2/3 during the selected factory, aircraft and naval stops, respectively. Resume availability only on a recorded return. Never infer availability from a cleared alert. Keep groups independent. Compare the no-service branch using its own run ID and label any difference as an estimate.

**Supplementary land case.** Select `land-extra` and inspect LT-01 and LT-02 simultaneously. Confirm that a legitimate context change remains healthy. Then replay a directional deviation on LB-01 and a simulated inspection-index change on LG-01. Verify that each history, decision and maintenance outcome belongs to the correct component. This case supplements J1 and never alters the June denominator.

---

## 7. Database

### 7.1 Connection rules

Applied to every connection by `core.db`:

```sql
PRAGMA foreign_keys = ON;      -- SQLite leaves this off by default
PRAGMA journal_mode = WAL;     -- readers continue while one writer commits
PRAGMA synchronous = FULL;     -- a committed decision survives power loss
PRAGMA busy_timeout = 5000;
PRAGMA trusted_schema = OFF;
```

- The file must be on a local disk. WAL does not work over a network filesystem.
- Write transactions use `BEGIN IMMEDIATE`, contain no file, network or calculation work, and are retried up to three times on `SQLITE_BUSY`.
- All tables are `STRICT`, so a value of the wrong type is rejected.
- Migrations run through Alembic with the programs stopped, after a copy is saved.

### 7.2 Append-only tables (ED-18)

These tables reject `UPDATE` and `DELETE` through triggers:

`core_audit_event`, `pm_availability_record`, `pm_assessment`, `pm_model_result`, `pm_anomaly_history`, `pm_forecast`, `pm_recommendation`, `pm_recommendation_evidence`, `pm_action_decision`, `pm_alert_history`, `pm_booking_revision`, `pm_job_completion`, `pm_outcome`, `pm_cost_assumption_set`, `pm_prediction_review`, `pm_local_record`

The migration generates this pair for each table:

```sql-template
CREATE TRIGGER {table}_no_update BEFORE UPDATE ON {table}
BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY'); END;
CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table}
BEGIN SELECT RAISE(ABORT, 'APPEND_ONLY'); END;
```

Reset replaces the whole database file content after archiving it (5.16), so it does not delete rows from these tables. Retention rules for real-world use are UR-08.

### 7.3 Schema: platform

```sql
CREATE TABLE core_user (
  id TEXT PRIMARY KEY,
  username TEXT NOT NULL COLLATE NOCASE UNIQUE,
  display_name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  must_change_password INTEGER NOT NULL DEFAULT 1 CHECK (must_change_password IN (0,1)),
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
  failed_login_count INTEGER NOT NULL DEFAULT 0,
  locked_until_at INTEGER,
  created_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1
) STRICT;

CREATE TABLE core_session (
  token_hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES core_user(id),
  csrf_hash TEXT NOT NULL,
  client_address TEXT,
  created_at INTEGER NOT NULL,
  last_seen_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  revoked_at INTEGER
) STRICT;
CREATE INDEX ix_session_user ON core_session(user_id) WHERE revoked_at IS NULL;

CREATE TABLE core_role (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  scope_kind TEXT NOT NULL CHECK (scope_kind IN ('global','asset_group'))
) STRICT;
CREATE TABLE core_permission (code TEXT PRIMARY KEY, description TEXT NOT NULL) STRICT;
CREATE TABLE core_role_permission (
  role_code TEXT NOT NULL REFERENCES core_role(code),
  permission_code TEXT NOT NULL REFERENCES core_permission(code),
  PRIMARY KEY (role_code, permission_code)
) STRICT;

CREATE TABLE core_role_assignment (
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES core_user(id),
  role_code TEXT NOT NULL REFERENCES core_role(code),
  asset_group_id TEXT REFERENCES pm_asset_group(id),
  granted_by TEXT REFERENCES core_user(id),
  granted_at INTEGER NOT NULL,
  revoked_by TEXT REFERENCES core_user(id),
  revoked_at INTEGER,
  revoke_reason TEXT,
  CHECK ((revoked_at IS NULL) = (revoke_reason IS NULL))
) STRICT;
CREATE UNIQUE INDEX ux_role_assignment ON core_role_assignment
  (user_id, role_code, ifnull(asset_group_id,'')) WHERE revoked_at IS NULL;

CREATE TABLE core_audit_event (           -- decision history
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  occurred_at INTEGER NOT NULL,            -- real time
  synthetic_at INTEGER,
  actor_user_id TEXT REFERENCES core_user(id),   -- NULL means the system
  action TEXT NOT NULL,
  object_type TEXT NOT NULL,
  object_id TEXT NOT NULL,
  asset_group_id TEXT REFERENCES pm_asset_group(id),
  reason TEXT,
  previous_json TEXT CHECK (previous_json IS NULL OR json_valid(previous_json)),
  new_json TEXT CHECK (new_json IS NULL OR json_valid(new_json)),
  correlation_id TEXT NOT NULL,
  client_address TEXT
) STRICT;
CREATE INDEX ix_audit_object ON core_audit_event(object_type, object_id, seq);
CREATE INDEX ix_audit_group ON core_audit_event(asset_group_id, seq);

CREATE TABLE core_change_event (          -- tells open pages what changed; pruned after 24 hours
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  occurred_at INTEGER NOT NULL,
  topic TEXT NOT NULL,
  object_id TEXT NOT NULL,
  asset_group_id TEXT REFERENCES pm_asset_group(id)
) STRICT;
CREATE INDEX ix_change_group ON core_change_event(asset_group_id, seq);

CREATE TABLE core_task (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  payload_json TEXT NOT NULL CHECK (json_valid(payload_json)),
  dedupe_key TEXT,
  status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  not_before_at INTEGER NOT NULL,
  lease_until_at INTEGER,
  error TEXT,
  created_at INTEGER NOT NULL,
  finished_at INTEGER
) STRICT;
CREATE INDEX ix_task_queue ON core_task(status, not_before_at);
CREATE UNIQUE INDEX ux_task_dedupe ON core_task(dedupe_key)
  WHERE dedupe_key IS NOT NULL AND status = 'queued';

CREATE TABLE core_idempotency (
  user_id TEXT NOT NULL REFERENCES core_user(id),
  key TEXT NOT NULL,
  request_hash TEXT NOT NULL,
  response_status INTEGER NOT NULL,
  response_json TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (user_id, key)
) STRICT;

CREATE TABLE core_import_batch (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK (kind IN ('pm_readings','pm_site')),
  file_name TEXT,
  sha256 TEXT NOT NULL,
  accepted_count INTEGER NOT NULL,
  rejected_count INTEGER NOT NULL,
  problems_json TEXT NOT NULL CHECK (json_valid(problems_json)),
  imported_by TEXT NOT NULL REFERENCES core_user(id),
  imported_at INTEGER NOT NULL,
  data_origin TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin = 'synthetic')
) STRICT;

CREATE TABLE core_feed (                  -- one row: state of the synthetic data feed
  id INTEGER PRIMARY KEY CHECK (id = 1),
  scenario_code TEXT NOT NULL,
  scenario_seed INTEGER NOT NULL,
  run_no INTEGER NOT NULL DEFAULT 1,       -- one more after each reset
  state TEXT NOT NULL DEFAULT 'paused' CHECK (state IN ('paused','running')),
  speed INTEGER NOT NULL DEFAULT 1 CHECK (speed IN (1,2,4)),
  batch_no INTEGER NOT NULL DEFAULT 0,
  batch_from_at INTEGER NOT NULL,          -- synthetic time covered by the batch
  batch_to_at INTEGER NOT NULL,            -- this is the synthetic clock
  batch_confirmed INTEGER NOT NULL DEFAULT 1 CHECK (batch_confirmed IN (0,1)),
  items_sent INTEGER NOT NULL DEFAULT 0,
  pause_points_on INTEGER NOT NULL DEFAULT 1 CHECK (pause_points_on IN (0,1)),
  last_contact_real_at INTEGER,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (batch_to_at >= batch_from_at)
) STRICT;

CREATE TABLE core_setting (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL CHECK (json_valid(value_json)),
  updated_by TEXT REFERENCES core_user(id),
  updated_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1
) STRICT;
```

### 7.4 Schema: Predictive Maintenance

```sql
CREATE TABLE pm_site (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, timezone TEXT NOT NULL
) STRICT;
CREATE TABLE pm_fleet (id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL) STRICT;
CREATE TABLE pm_equipment_type (id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL) STRICT;
CREATE TABLE pm_asset_group (id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL) STRICT;
CREATE TABLE pm_reporting_group (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  last_contact_at INTEGER
) STRICT;

CREATE TABLE pm_asset (
  id TEXT PRIMARY KEY,
  tag TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  asset_group_id TEXT NOT NULL REFERENCES pm_asset_group(id),
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  fleet_id TEXT REFERENCES pm_fleet(id),
  equipment_type_id TEXT NOT NULL REFERENCES pm_equipment_type(id),
  reporting_group_id TEXT NOT NULL REFERENCES pm_reporting_group(id),
  asset_class TEXT NOT NULL,
  usage_unit TEXT NOT NULL DEFAULT 'h',
  operational_importance INTEGER NOT NULL CHECK (operational_importance BETWEEN 1 AND 4),
  in_scope INTEGER NOT NULL DEFAULT 1 CHECK (in_scope IN (0,1)),
  data_origin TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin = 'synthetic'),
  version INTEGER NOT NULL DEFAULT 1
) STRICT;
CREATE INDEX ix_asset_group ON pm_asset(asset_group_id);
CREATE INDEX ix_asset_site ON pm_asset(site_id);
CREATE INDEX ix_asset_fleet ON pm_asset(fleet_id);
CREATE INDEX ix_asset_type ON pm_asset(equipment_type_id);

CREATE TABLE pm_component_type (id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL) STRICT;
CREATE TABLE pm_component (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  component_type_id TEXT NOT NULL REFERENCES pm_component_type(id),
  name TEXT NOT NULL,
  parts_batch TEXT,
  is_required INTEGER NOT NULL DEFAULT 1 CHECK (is_required IN (0,1)),
  installed_at INTEGER,
  trend_start_at INTEGER,                  -- reset when repaired or replaced
  UNIQUE (asset_id, name)
) STRICT;
CREATE INDEX ix_component_type ON pm_component(component_type_id, parts_batch);
CREATE TABLE pm_signal_type (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, unit TEXT NOT NULL
) STRICT;
CREATE TABLE pm_component_signal (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  signal_type_id TEXT NOT NULL REFERENCES pm_signal_type(id),
  issue_group TEXT NOT NULL,
  is_required INTEGER NOT NULL DEFAULT 1 CHECK (is_required IN (0,1)),
  UNIQUE (component_id, signal_type_id)
) STRICT;
CREATE TABLE pm_freshness_rule (
  id TEXT PRIMARY KEY,
  signal_type_id TEXT REFERENCES pm_signal_type(id),
  asset_class TEXT,
  max_age_min INTEGER NOT NULL CHECK (max_age_min > 0),
  CHECK (signal_type_id IS NOT NULL OR asset_class IS NOT NULL)
) STRICT;
CREATE UNIQUE INDEX ux_freshness_rule ON pm_freshness_rule(ifnull(signal_type_id,''), ifnull(asset_class,''));

CREATE TABLE pm_operating_condition (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  match_json TEXT NOT NULL CHECK (json_valid(match_json)),
  priority INTEGER NOT NULL UNIQUE
) STRICT;
CREATE TABLE pm_expected_profile (
  id TEXT PRIMARY KEY,
  component_type_id TEXT NOT NULL REFERENCES pm_component_type(id),
  signal_type_id TEXT NOT NULL REFERENCES pm_signal_type(id),
  operating_condition_id TEXT NOT NULL REFERENCES pm_operating_condition(id),
  expected_low REAL NOT NULL,
  expected_high REAL NOT NULL,
  version_no INTEGER NOT NULL DEFAULT 1,
  UNIQUE (component_type_id, signal_type_id, operating_condition_id, version_no),
  CHECK (expected_high > expected_low)
) STRICT;
CREATE TABLE pm_maintenance_threshold (
  id TEXT PRIMARY KEY,
  component_type_id TEXT NOT NULL REFERENCES pm_component_type(id),
  signal_type_id TEXT NOT NULL REFERENCES pm_signal_type(id),
  operating_condition_id TEXT NOT NULL REFERENCES pm_operating_condition(id),
  threshold REAL NOT NULL,
  direction TEXT NOT NULL CHECK (direction IN ('above','below')),
  lead_time_days INTEGER NOT NULL CHECK (lead_time_days >= 0),
  version_no INTEGER NOT NULL DEFAULT 1,
  UNIQUE (component_type_id, signal_type_id, operating_condition_id, version_no)
) STRICT;

CREATE TABLE pm_observation (
  id INTEGER PRIMARY KEY,
  component_signal_id TEXT NOT NULL REFERENCES pm_component_signal(id),
  observed_at INTEGER NOT NULL,
  received_at INTEGER NOT NULL,
  value REAL NOT NULL,
  usage_reading REAL,
  operating_condition_id TEXT REFERENCES pm_operating_condition(id),
  context_json TEXT CHECK (context_json IS NULL OR json_valid(context_json)),
  import_batch_id TEXT REFERENCES core_import_batch(id),
  data_origin TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin = 'synthetic'),
  UNIQUE (component_signal_id, observed_at)
) STRICT;

CREATE TABLE pm_availability_record (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  status TEXT NOT NULL CHECK (status IN ('known_available','known_unavailable','unknown')),
  note TEXT,
  observed_at INTEGER NOT NULL,
  received_at INTEGER NOT NULL,
  recorded_by TEXT REFERENCES core_user(id)
) STRICT;
CREATE INDEX ix_availability_asset ON pm_availability_record(asset_id, observed_at DESC);
CREATE TABLE pm_assessment (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  assessed_at INTEGER NOT NULL,
  condition TEXT NOT NULL CHECK (condition IN ('healthy','watch','critical','unassessed')),
  basis TEXT NOT NULL CHECK (basis IN ('current','last_known')),
  is_incomplete INTEGER NOT NULL CHECK (is_incomplete IN (0,1)),
  signals_json TEXT NOT NULL CHECK (json_valid(signals_json))
) STRICT;
CREATE INDEX ix_assessment_component ON pm_assessment(component_id, assessed_at DESC);
CREATE TABLE pm_asset_state (               -- projection
  asset_id TEXT PRIMARY KEY REFERENCES pm_asset(id),
  condition TEXT NOT NULL CHECK (condition IN ('healthy','watch','critical','unassessed')),
  driving_component_id TEXT REFERENCES pm_component(id),
  is_incomplete INTEGER NOT NULL CHECK (is_incomplete IN (0,1)),
  assessed_at INTEGER,
  availability TEXT NOT NULL CHECK (availability IN ('known_available','known_unavailable','unknown')),
  availability_observed_at INTEGER
) STRICT;

CREATE TABLE pm_model_version (
  id TEXT PRIMARY KEY,
  component_type_id TEXT NOT NULL REFERENCES pm_component_type(id),
  version_no INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'registered' CHECK (status IN ('registered','active','retired')),
  trained_at INTEGER NOT NULL,
  training_json TEXT NOT NULL CHECK (json_valid(training_json)),   -- seeds, settings, parents in each set, library versions
  data_sha256 TEXT NOT NULL,
  input_version TEXT NOT NULL,
  file_name TEXT NOT NULL,
  file_sha256 TEXT NOT NULL,
  warning_level REAL NOT NULL CHECK (warning_level > 0 AND warning_level < 1),
  model_accuracy_json TEXT NOT NULL CHECK (json_valid(model_accuracy_json)),
  formula_accuracy_json TEXT NOT NULL CHECK (json_valid(formula_accuracy_json)),
  targets_met INTEGER NOT NULL CHECK (targets_met IN (0,1)),
  activated_by TEXT REFERENCES core_user(id),
  activated_at INTEGER,
  data_origin TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin = 'synthetic'),
  UNIQUE (component_type_id, version_no),
  CHECK (status <> 'active' OR (targets_met = 1 AND activated_at IS NOT NULL))
) STRICT;
CREATE UNIQUE INDEX ux_model_active ON pm_model_version(component_type_id) WHERE status = 'active';
CREATE TABLE pm_model_result (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  assessed_at INTEGER NOT NULL,
  method TEXT NOT NULL CHECK (method IN ('model','formula')),
  backup_reason TEXT,
  model_version_id TEXT REFERENCES pm_model_version(id),
  problem_class TEXT CHECK (problem_class IN ('normal','bearing_wear','seal_leak')),
  score REAL CHECK (score BETWEEN 0 AND 1),
  remaining_early REAL, remaining_expected REAL, remaining_late REAL,
  explanation_json TEXT CHECK (explanation_json IS NULL OR json_valid(explanation_json)),
  inputs_json TEXT NOT NULL CHECK (json_valid(inputs_json)),
  formula_json TEXT NOT NULL CHECK (json_valid(formula_json)),     -- the formula's result, always stored
  CHECK (method = 'formula' OR (model_version_id IS NOT NULL AND score IS NOT NULL AND explanation_json IS NOT NULL)),
  CHECK (method = 'model' OR backup_reason IS NOT NULL)
) STRICT;
CREATE INDEX ix_model_result ON pm_model_result(component_id, assessed_at DESC);

CREATE TABLE pm_anomaly (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  issue_group TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('active','inactive','resolved')),
  severity TEXT NOT NULL CHECK (severity IN ('watch','critical')),
  change_began_at INTEGER NOT NULL,
  detected_at INTEGER NOT NULL,
  deviation REAL NOT NULL,
  signals_json TEXT NOT NULL CHECK (json_valid(signals_json)),
  operating_condition_id TEXT NOT NULL REFERENCES pm_operating_condition(id),
  method TEXT NOT NULL CHECK (method IN ('model','formula')),
  model_result_id TEXT NOT NULL REFERENCES pm_model_result(id),   -- result that first raised it
  resolved_at INTEGER
) STRICT;
CREATE UNIQUE INDEX ux_anomaly_unresolved ON pm_anomaly(component_id, issue_group) WHERE status <> 'resolved';
CREATE TABLE pm_anomaly_history (
  id TEXT PRIMARY KEY,
  anomaly_id TEXT NOT NULL REFERENCES pm_anomaly(id),
  occurred_at INTEGER NOT NULL,
  change TEXT NOT NULL CHECK (change IN ('opened','worsened','improved','inactive','reactivated','resolved')),
  severity TEXT NOT NULL,
  deviation REAL NOT NULL,
  signals_json TEXT NOT NULL CHECK (json_valid(signals_json))
) STRICT;
CREATE INDEX ix_anomaly_history ON pm_anomaly_history(anomaly_id, occurred_at);

CREATE TABLE pm_usage_plan (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  from_date TEXT NOT NULL,
  to_date TEXT NOT NULL,
  daily_usage REAL NOT NULL CHECK (daily_usage >= 0),
  is_reliable INTEGER NOT NULL CHECK (is_reliable IN (0,1)),
  entered_by TEXT NOT NULL REFERENCES core_user(id),
  entered_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (to_date >= from_date)
) STRICT;
CREATE INDEX ix_usage_asset ON pm_usage_plan(asset_id, from_date);
CREATE TABLE pm_forecast (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  version_no INTEGER NOT NULL,
  issued_at INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('available','unavailable')),
  unavailable_reason TEXT,
  next_review_action TEXT,
  threshold_id TEXT REFERENCES pm_maintenance_threshold(id),
  issued_usage REAL,
  remaining_early REAL, remaining_expected REAL, remaining_late REAL,
  early_date TEXT, expected_date TEXT, late_date TEXT,
  act_by_date TEXT,
  usage_assumption_json TEXT CHECK (usage_assumption_json IS NULL OR json_valid(usage_assumption_json)),
  uncertainty_json TEXT NOT NULL CHECK (json_valid(uncertainty_json)),
  change_cause TEXT NOT NULL CHECK (change_cause IN ('first','condition','usage','threshold','work_completed','method')),
  method TEXT CHECK (method IN ('model','formula')),
  model_result_id TEXT REFERENCES pm_model_result(id),
  UNIQUE (component_id, version_no),
  CHECK (status = 'available' OR (unavailable_reason IS NOT NULL AND next_review_action IS NOT NULL)),
  CHECK (status = 'unavailable' OR (method IS NOT NULL AND model_result_id IS NOT NULL)),
  CHECK (status = 'unavailable' OR (remaining_early <= remaining_expected AND remaining_expected <= remaining_late))
) STRICT;
CREATE INDEX ix_forecast_dates ON pm_forecast(early_date, act_by_date);

CREATE TABLE pm_failure_mode (
  id TEXT PRIMARY KEY,
  component_type_id TEXT NOT NULL REFERENCES pm_component_type(id),
  issue_group TEXT NOT NULL,
  pattern_json TEXT NOT NULL CHECK (json_valid(pattern_json)),
  suspected_condition TEXT NOT NULL,
  confirmation_check TEXT NOT NULL,
  version_no INTEGER NOT NULL DEFAULT 1
) STRICT;
CREATE TABLE pm_action_option (
  id TEXT PRIMARY KEY,
  failure_mode_id TEXT REFERENCES pm_failure_mode(id),   -- NULL: general inspection
  name TEXT NOT NULL,
  duration_min INTEGER NOT NULL CHECK (duration_min > 0),
  interruption_min INTEGER NOT NULL CHECK (interruption_min >= 0),
  implications TEXT NOT NULL,
  compatibility_group TEXT,
  usual_parts_json TEXT NOT NULL CHECK (json_valid(usual_parts_json)),
  usual_skills_json TEXT NOT NULL CHECK (json_valid(usual_skills_json))
) STRICT;

CREATE TABLE pm_local_record (              -- site warnings and findings, imported later
  id TEXT PRIMARY KEY,
  external_ref TEXT NOT NULL UNIQUE,
  reporting_group_id TEXT NOT NULL REFERENCES pm_reporting_group(id),
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  kind TEXT NOT NULL CHECK (kind IN ('warning','finding')),
  body TEXT NOT NULL,
  occurred_at INTEGER NOT NULL,
  visible_at INTEGER NOT NULL,
  import_batch_id TEXT NOT NULL REFERENCES core_import_batch(id)
) STRICT;

CREATE TABLE pm_alert (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  anomaly_id TEXT REFERENCES pm_anomaly(id),
  local_record_id TEXT REFERENCES pm_local_record(id),
  forecast_id TEXT REFERENCES pm_forecast(id),
  state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open','acknowledged','planned','closed')),
  urgency TEXT NOT NULL CHECK (urgency IN ('urgent','high','medium','low')),
  urgency_score INTEGER NOT NULL,
  urgency_reasons_json TEXT NOT NULL CHECK (json_valid(urgency_reasons_json)),
  owner_user_id TEXT REFERENCES core_user(id),
  next_action TEXT,
  review_date TEXT,
  act_by_date TEXT,
  first_overdue_act_by_date TEXT,          -- kept visible once missed
  first_identified_at INTEGER NOT NULL,
  visible_at INTEGER NOT NULL,
  closed_at INTEGER,
  closure_reason TEXT CHECK (closure_reason IN ('confirmed_resolution','expected_behaviour','duplicate','other')),
  closure_note TEXT,
  duplicate_of_id TEXT REFERENCES pm_alert(id),
  previous_alert_id TEXT REFERENCES pm_alert(id),
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (anomaly_id IS NOT NULL OR local_record_id IS NOT NULL),
  CHECK ((state = 'closed') = (closure_reason IS NOT NULL)),
  CHECK ((closure_reason IS 'duplicate') = (duplicate_of_id IS NOT NULL)),
  CHECK (closure_reason IS NOT 'other' OR closure_note IS NOT NULL),
  CHECK (duplicate_of_id IS NULL OR duplicate_of_id <> id)
) STRICT;
CREATE UNIQUE INDEX ux_alert_anomaly ON pm_alert(anomaly_id) WHERE state <> 'closed';
CREATE INDEX ix_alert_worklist ON pm_alert(state, urgency_score DESC, act_by_date);
CREATE INDEX ix_alert_asset ON pm_alert(asset_id);
CREATE INDEX ix_alert_owner ON pm_alert(owner_user_id, state);
CREATE TABLE pm_alert_history (
  id TEXT PRIMARY KEY,
  alert_id TEXT NOT NULL REFERENCES pm_alert(id),
  occurred_at INTEGER NOT NULL,
  actor_user_id TEXT REFERENCES core_user(id),
  change TEXT NOT NULL,
  snapshot_json TEXT NOT NULL CHECK (json_valid(snapshot_json))
) STRICT;
CREATE INDEX ix_alert_history ON pm_alert_history(alert_id, occurred_at);

CREATE TABLE pm_recommendation (
  id TEXT PRIMARY KEY,
  alert_id TEXT NOT NULL REFERENCES pm_alert(id),
  version_no INTEGER NOT NULL,
  what_changed_json TEXT NOT NULL CHECK (json_valid(what_changed_json)),
  failure_mode_id TEXT REFERENCES pm_failure_mode(id),
  evidence_gaps_json TEXT NOT NULL CHECK (json_valid(evidence_gaps_json)),
  action_option_id TEXT NOT NULL REFERENCES pm_action_option(id),
  alternatives_json TEXT NOT NULL CHECK (json_valid(alternatives_json)),
  timing_reason TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  UNIQUE (alert_id, version_no)
) STRICT;
CREATE TABLE pm_recommendation_evidence (
  recommendation_id TEXT NOT NULL REFERENCES pm_recommendation(id),
  observation_id INTEGER NOT NULL REFERENCES pm_observation(id),
  PRIMARY KEY (recommendation_id, observation_id)
) STRICT;
CREATE TABLE pm_action_decision (
  id TEXT PRIMARY KEY,
  recommendation_id TEXT NOT NULL REFERENCES pm_recommendation(id),
  action_option_id TEXT NOT NULL REFERENCES pm_action_option(id),
  is_override INTEGER NOT NULL CHECK (is_override IN (0,1)),
  reason TEXT,
  snapshot_json TEXT NOT NULL CHECK (json_valid(snapshot_json)),
  decided_by TEXT NOT NULL REFERENCES core_user(id),
  decided_at INTEGER NOT NULL,
  CHECK (is_override = 0 OR reason IS NOT NULL)
) STRICT;

CREATE TABLE pm_job (
  id TEXT PRIMARY KEY,
  code TEXT NOT NULL UNIQUE,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  alert_id TEXT NOT NULL REFERENCES pm_alert(id),
  action_decision_id TEXT NOT NULL REFERENCES pm_action_decision(id),
  owner_user_id TEXT NOT NULL REFERENCES core_user(id),
  technician_user_id TEXT REFERENCES core_user(id),
  status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','in_progress','completed')),
  duration_min INTEGER NOT NULL CHECK (duration_min > 0),
  started_at INTEGER,
  completed_at INTEGER,
  version INTEGER NOT NULL DEFAULT 1
) STRICT;
CREATE INDEX ix_job_asset ON pm_job(asset_id, status);
CREATE INDEX ix_job_alert ON pm_job(alert_id);
CREATE INDEX ix_job_technician ON pm_job(technician_user_id, status);

CREATE TABLE pm_service_window (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  start_at INTEGER NOT NULL, end_at INTEGER NOT NULL,
  note TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (end_at > start_at)
) STRICT;
CREATE INDEX ix_window_asset ON pm_service_window(asset_id, start_at);
CREATE TABLE pm_downtime (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  start_at INTEGER NOT NULL, end_at INTEGER NOT NULL,
  reason TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (end_at > start_at)
) STRICT;
CREATE INDEX ix_downtime_asset ON pm_downtime(asset_id, start_at);
CREATE TABLE pm_minimum_requirement (
  id TEXT PRIMARY KEY,
  asset_group_id TEXT REFERENCES pm_asset_group(id),
  site_id TEXT REFERENCES pm_site(id),
  fleet_id TEXT REFERENCES pm_fleet(id),
  equipment_type_id TEXT REFERENCES pm_equipment_type(id),
  min_available INTEGER NOT NULL CHECK (min_available >= 0),
  from_date TEXT NOT NULL,
  to_date TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK ((asset_group_id IS NOT NULL) + (site_id IS NOT NULL) + (fleet_id IS NOT NULL)
         + (equipment_type_id IS NOT NULL) = 1)
) STRICT;
CREATE TABLE pm_commitment (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  asset_group_id TEXT NOT NULL REFERENCES pm_asset_group(id),
  asset_id TEXT REFERENCES pm_asset(id),   -- NULL: any assets of the group
  required_assets INTEGER NOT NULL CHECK (required_assets > 0),
  start_at INTEGER NOT NULL, end_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (end_at > start_at)
) STRICT;

CREATE TABLE pm_schedule_evaluation (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  evaluated_at INTEGER NOT NULL,
  result TEXT NOT NULL CHECK (result IN ('recommended','provisional','unresolved')),
  candidates_json TEXT NOT NULL CHECK (json_valid(candidates_json))
) STRICT;
CREATE INDEX ix_schedule_job ON pm_schedule_evaluation(job_id, evaluated_at DESC);
CREATE TABLE pm_shared_stop (
  id TEXT PRIMARY KEY,
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  created_by TEXT NOT NULL REFERENCES core_user(id),
  created_at INTEGER NOT NULL
) STRICT;
CREATE TABLE pm_booking (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL UNIQUE REFERENCES pm_job(id),
  shared_stop_id TEXT REFERENCES pm_shared_stop(id),
  start_at INTEGER NOT NULL, end_at INTEGER NOT NULL,
  confirmed_by TEXT NOT NULL REFERENCES core_user(id),
  confirmed_at INTEGER NOT NULL,
  exception_reason TEXT,
  review_required INTEGER NOT NULL DEFAULT 0 CHECK (review_required IN (0,1)),
  review_causes_json TEXT CHECK (review_causes_json IS NULL OR json_valid(review_causes_json)),
  version INTEGER NOT NULL DEFAULT 1,
  CHECK (end_at > start_at),
  CHECK (review_required = 0 OR review_causes_json IS NOT NULL)
) STRICT;
CREATE INDEX ix_booking_period ON pm_booking(start_at, end_at);
CREATE INDEX ix_booking_review ON pm_booking(review_required) WHERE review_required = 1;
CREATE TABLE pm_booking_revision (
  id TEXT PRIMARY KEY,
  booking_id TEXT NOT NULL REFERENCES pm_booking(id),
  revision_no INTEGER NOT NULL,
  old_start_at INTEGER, old_end_at INTEGER,
  new_start_at INTEGER NOT NULL, new_end_at INTEGER NOT NULL,
  actor_user_id TEXT NOT NULL REFERENCES core_user(id),
  occurred_at INTEGER NOT NULL,
  reason TEXT,
  UNIQUE (booking_id, revision_no),
  CHECK (revision_no = 1 OR reason IS NOT NULL)
) STRICT;

CREATE TABLE pm_job_completion (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  finding TEXT NOT NULL CHECK (finding IN
    ('suspected_confirmed','different_condition','no_issue_found','not_verified')),
  finding_detail TEXT,
  work_performed TEXT NOT NULL,
  downtime_start_at INTEGER NOT NULL,
  downtime_end_at INTEGER NOT NULL,
  recorded_by TEXT NOT NULL REFERENCES core_user(id),
  recorded_at INTEGER NOT NULL,
  supersedes_id TEXT UNIQUE REFERENCES pm_job_completion(id),
  correction_reason TEXT,
  CHECK (downtime_end_at >= downtime_start_at),
  CHECK ((supersedes_id IS NULL) = (correction_reason IS NULL))
) STRICT;
CREATE INDEX ix_completion_job ON pm_job_completion(job_id);
CREATE TABLE pm_cost_line (
  id TEXT PRIMARY KEY,
  job_id TEXT REFERENCES pm_job(id),
  shared_stop_id TEXT REFERENCES pm_shared_stop(id),
  kind TEXT NOT NULL CHECK (kind IN ('labour','parts','other')),
  labour_min INTEGER,
  amount_minor INTEGER,                    -- NULL: not recorded
  currency TEXT NOT NULL,
  recorded_by TEXT NOT NULL REFERENCES core_user(id),
  recorded_at INTEGER NOT NULL,
  CHECK ((job_id IS NULL) <> (shared_stop_id IS NULL))
) STRICT;
CREATE TABLE pm_outcome (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  status TEXT NOT NULL CHECK (status IN ('resolved','awaiting_evidence','follow_up_required')),
  basis_json TEXT NOT NULL CHECK (json_valid(basis_json)),
  assessed_at INTEGER NOT NULL,
  overridden_by TEXT REFERENCES core_user(id),
  override_reason TEXT,
  CHECK ((overridden_by IS NULL) = (override_reason IS NULL))
) STRICT;
CREATE INDEX ix_outcome_job ON pm_outcome(job_id, assessed_at DESC);

CREATE TABLE pm_cost_assumption_set (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  version_no INTEGER NOT NULL,
  equipment_type_id TEXT NOT NULL REFERENCES pm_equipment_type(id),
  alternative TEXT NOT NULL CHECK (alternative IN ('breakdown','fixed_interval')),
  interval_days INTEGER,
  downtime_min INTEGER NOT NULL CHECK (downtime_min >= 0),
  labour_min INTEGER,
  labour_rate_minor INTEGER,
  parts_minor INTEGER,
  hourly_downtime_minor INTEGER,
  other_json TEXT CHECK (other_json IS NULL OR json_valid(other_json)),
  currency TEXT NOT NULL,
  reason TEXT NOT NULL,
  created_by TEXT NOT NULL REFERENCES core_user(id),
  created_at INTEGER NOT NULL,
  UNIQUE (name, version_no),
  CHECK (alternative = 'breakdown' OR interval_days > 0)
) STRICT;
CREATE TABLE pm_cost_comparison (
  id TEXT PRIMARY KEY,
  asset_group_id TEXT NOT NULL REFERENCES pm_asset_group(id),
  assumption_set_id TEXT NOT NULL REFERENCES pm_cost_assumption_set(id),
  scope_json TEXT NOT NULL CHECK (json_valid(scope_json)),
  from_date TEXT NOT NULL, to_date TEXT NOT NULL,
  result_json TEXT NOT NULL CHECK (json_valid(result_json)),
  created_by TEXT NOT NULL REFERENCES core_user(id),
  created_at INTEGER NOT NULL
) STRICT;
CREATE TABLE pm_plan_option (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  asset_group_id TEXT NOT NULL REFERENCES pm_asset_group(id),
  from_date TEXT NOT NULL, to_date TEXT NOT NULL,
  changes_json TEXT NOT NULL CHECK (json_valid(changes_json)),
  result_json TEXT CHECK (result_json IS NULL OR json_valid(result_json)),
  inputs_sha256 TEXT,
  evaluated_at INTEGER,
  applied_at INTEGER,
  applied_by TEXT REFERENCES core_user(id),
  created_by TEXT NOT NULL REFERENCES core_user(id),
  version INTEGER NOT NULL DEFAULT 1
) STRICT;

CREATE TABLE pm_comparison_group (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  component_type_id TEXT NOT NULL REFERENCES pm_component_type(id),
  operating_condition_id TEXT REFERENCES pm_operating_condition(id),
  parts_batch TEXT,
  from_date TEXT NOT NULL, to_date TEXT NOT NULL,
  created_by TEXT NOT NULL REFERENCES core_user(id)
) STRICT;
CREATE TABLE pm_shared_finding (
  id TEXT PRIMARY KEY,
  comparison_group_id TEXT NOT NULL REFERENCES pm_comparison_group(id),
  issue_group TEXT NOT NULL,
  pattern_json TEXT NOT NULL CHECK (json_valid(pattern_json)),
  status TEXT NOT NULL DEFAULT 'to_be_checked' CHECK (status IN ('to_be_checked','checked')),
  check_note TEXT,
  created_by TEXT NOT NULL REFERENCES core_user(id),
  created_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1
) STRICT;
CREATE TABLE pm_shared_finding_asset (
  shared_finding_id TEXT NOT NULL REFERENCES pm_shared_finding(id),
  asset_id TEXT NOT NULL REFERENCES pm_asset(id),
  result TEXT NOT NULL CHECK (result IN ('affected','not_affected','unassessed')),
  evidence_json TEXT NOT NULL CHECK (json_valid(evidence_json)),
  PRIMARY KEY (shared_finding_id, asset_id)
) STRICT;
CREATE TABLE pm_group_followup (
  id TEXT PRIMARY KEY,
  shared_finding_id TEXT NOT NULL REFERENCES pm_shared_finding(id),
  action TEXT NOT NULL,
  owner_user_id TEXT NOT NULL REFERENCES core_user(id),
  due_date TEXT NOT NULL,
  created_by TEXT NOT NULL REFERENCES core_user(id),
  created_at INTEGER NOT NULL
) STRICT;

CREATE TABLE pm_part (
  id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  lead_time_days INTEGER CHECK (lead_time_days >= 0),
  lead_time_reliable INTEGER NOT NULL DEFAULT 0 CHECK (lead_time_reliable IN (0,1)),
  CHECK (lead_time_reliable = 0 OR lead_time_days IS NOT NULL)
) STRICT;
CREATE TABLE pm_part_stock (
  part_id TEXT NOT NULL REFERENCES pm_part(id),
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  on_hand INTEGER NOT NULL CHECK (on_hand >= 0),
  as_of_at INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (part_id, site_id)
) STRICT;
CREATE TABLE pm_part_delivery (
  id TEXT PRIMARY KEY,
  part_id TEXT NOT NULL REFERENCES pm_part(id),
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  quantity INTEGER NOT NULL CHECK (quantity > 0),
  expected_date TEXT NOT NULL,
  received_at INTEGER,
  version INTEGER NOT NULL DEFAULT 1
) STRICT;
CREATE INDEX ix_delivery_part ON pm_part_delivery(part_id, site_id, expected_date);
CREATE TABLE pm_skill (id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL) STRICT;
CREATE TABLE pm_crew_capacity (
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  skill_id TEXT NOT NULL REFERENCES pm_skill(id),
  capacity_date TEXT NOT NULL,
  capacity_min INTEGER NOT NULL CHECK (capacity_min >= 0),
  version INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (site_id, skill_id, capacity_date)
) STRICT;
CREATE TABLE pm_job_part (
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  part_id TEXT NOT NULL REFERENCES pm_part(id),
  quantity INTEGER NOT NULL CHECK (quantity > 0),
  PRIMARY KEY (job_id, part_id)
) STRICT;
CREATE TABLE pm_job_skill (
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  skill_id TEXT NOT NULL REFERENCES pm_skill(id),
  crew_min INTEGER NOT NULL CHECK (crew_min > 0),
  PRIMARY KEY (job_id, skill_id)
) STRICT;
CREATE TABLE pm_part_allocation (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  part_id TEXT NOT NULL REFERENCES pm_part(id),
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  delivery_id TEXT REFERENCES pm_part_delivery(id),    -- NULL: from stock on hand
  quantity INTEGER NOT NULL CHECK (quantity > 0),
  confirmed_by TEXT NOT NULL REFERENCES core_user(id),
  confirmed_at INTEGER NOT NULL,
  released_at INTEGER
) STRICT;
CREATE INDEX ix_part_allocation ON pm_part_allocation(part_id, site_id) WHERE released_at IS NULL;
CREATE TABLE pm_crew_allocation (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL REFERENCES pm_job(id),
  site_id TEXT NOT NULL REFERENCES pm_site(id),
  skill_id TEXT NOT NULL REFERENCES pm_skill(id),
  capacity_date TEXT NOT NULL,
  minutes INTEGER NOT NULL CHECK (minutes > 0),
  released_at INTEGER
) STRICT;
CREATE INDEX ix_crew_allocation ON pm_crew_allocation(site_id, skill_id, capacity_date) WHERE released_at IS NULL;

CREATE TABLE pm_independent_fault (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  description TEXT NOT NULL,
  occurred_at INTEGER NOT NULL,
  prior_alert_id TEXT REFERENCES pm_alert(id),         -- NULL: missed warning
  recorded_by TEXT NOT NULL REFERENCES core_user(id),
  recorded_at INTEGER NOT NULL
) STRICT;
CREATE TABLE pm_prediction_review (
  id TEXT PRIMARY KEY,
  component_id TEXT NOT NULL REFERENCES pm_component(id),
  alert_id TEXT REFERENCES pm_alert(id),
  forecast_id TEXT REFERENCES pm_forecast(id),
  job_completion_id TEXT REFERENCES pm_job_completion(id),
  warning_result TEXT CHECK (warning_result IN ('confirmed','different_or_absent','awaiting')),
  crossing_observed_at INTEGER,
  crossing_usage REAL,
  forecast_result TEXT CHECK (forecast_result IN ('before','within','after','unverified')),
  recorded_at INTEGER NOT NULL,
  recorded_by TEXT REFERENCES core_user(id),
  supersedes_id TEXT UNIQUE REFERENCES pm_prediction_review(id),
  correction_reason TEXT,
  CHECK (alert_id IS NOT NULL OR forecast_id IS NOT NULL),
  CHECK (forecast_result IS NULL OR forecast_result = 'unverified' OR crossing_usage IS NOT NULL),
  CHECK ((supersedes_id IS NULL) = (correction_reason IS NULL))
) STRICT;
```

### 7.5 Main relationships

```mermaid
erDiagram
  pm_asset_group ||--o{ pm_asset : "controls access to"
  pm_asset ||--o{ pm_component : has
  pm_component ||--o{ pm_component_signal : "monitored by"
  pm_component_signal ||--o{ pm_observation : records
  pm_component ||--o{ pm_anomaly : shows
  pm_component ||--o{ pm_model_result : "judged in"
  pm_model_version ||--o{ pm_model_result : produces
  pm_component ||--o{ pm_forecast : "forecast by"
  pm_anomaly ||--o{ pm_alert : raises
  pm_alert ||--o{ pm_recommendation : "explained by"
  pm_recommendation ||--o{ pm_action_decision : "approved as"
  pm_action_decision ||--o{ pm_job : creates
  pm_job ||--o| pm_booking : "scheduled as"
  pm_job ||--o{ pm_job_completion : "closed by"
  pm_job ||--o{ pm_outcome : "verified by"
```

### 7.6 Rules the schema cannot express

These are enforced in services and tested:

- An asset and its component, alert, job and booking must agree.
- Allocations must not exceed supply, checked inside the write transaction.
- Usage plans for one asset must not overlap.
- A role assignment must match its role's `scope_kind`.
- Projections must equal a rebuild from source rows. `aimi rebuild-projections --check` runs in the tests and reports any difference.

### 7.7 V3 migration and fresh installation

For a new database execute §§7.1, 7.3 and 7.4 in order, generate §7.2 triggers, then run this migration once. The preceding DDL is the baseline schema. The following block completes the installed schema. For an existing V2 file stop all processes, take a verified backup, check table signatures and skip baseline creation. Refuse a repeat migration if user_version is 3. Validate existing triples before migration and retain invalid historical rows in the archive for review. Do not rewrite history.

```sql
BEGIN IMMEDIATE;
CREATE TABLE demo_profile (
 id TEXT PRIMARY KEY, type_id TEXT NOT NULL REFERENCES pm_component_type(id),
 revision INTEGER NOT NULL CHECK(revision>0),
 domain TEXT NOT NULL CHECK(domain IN ('land','factory','air','marine')),
 config_json TEXT NOT NULL CHECK(json_valid(config_json)),
 digest TEXT NOT NULL CHECK(length(digest)=64), UNIQUE(type_id,revision)
) STRICT;
CREATE TABLE demo_run (
 id TEXT PRIMARY KEY, seed INTEGER NOT NULL, fixture TEXT NOT NULL,
 manifest_json TEXT NOT NULL CHECK(json_valid(manifest_json)),
 script_digest TEXT NOT NULL CHECK(length(script_digest)=64),
 state TEXT NOT NULL CHECK(state IN ('ready','running','paused','stopped','done')),
 version INTEGER NOT NULL DEFAULT 1 CHECK(version>0),
 mode TEXT CHECK(mode IN ('quick','standard','technical')),
 checkpoint_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(checkpoint_json)),
 started_at INTEGER NOT NULL, singleton INTEGER NOT NULL DEFAULT 1 UNIQUE CHECK(singleton=1),
 data_origin TEXT NOT NULL DEFAULT 'synthetic' CHECK(data_origin='synthetic')
) STRICT;
CREATE TABLE demo_scenario (
 id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES demo_run(id),
 component_id TEXT NOT NULL REFERENCES pm_component(id),
 profile_id TEXT NOT NULL REFERENCES demo_profile(id),
 code TEXT NOT NULL CHECK(code IN ('S01','S02','S03','S04','S05','S06','S07','S08','S09','S10','S11','S12','S13','S14')),
 days INTEGER NOT NULL CHECK(days IN (7,14,30,60,90)),
 severity REAL NOT NULL CHECK(severity BETWEEN 0.25 AND 2),
 channels_json TEXT NOT NULL CHECK(json_valid(channels_json)), start_at INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('ready','running','paused','stopped','done')),
 version INTEGER NOT NULL DEFAULT 1 CHECK(version>0)
) STRICT;
CREATE INDEX ix_demo_component ON demo_scenario(component_id,state,start_at);
CREATE TABLE demo_batch (
 run_id TEXT NOT NULL REFERENCES demo_run(id), seq INTEGER NOT NULL CHECK(seq>0),
 import_id TEXT UNIQUE REFERENCES core_import_batch(id),
 token TEXT NOT NULL UNIQUE, digest TEXT CHECK(length(digest)=64),
 start_at INTEGER NOT NULL, end_at INTEGER NOT NULL CHECK(end_at>start_at),
 expected INTEGER NOT NULL CHECK(expected>0), received INTEGER CHECK(received>=0),
 missing INTEGER CHECK(missing>=0), payload_json TEXT CHECK(json_valid(payload_json)),
 state TEXT NOT NULL CHECK(state IN ('reserved','staged','committed')),
 PRIMARY KEY(run_id,seq),
 CHECK(state='reserved' OR (received IS NOT NULL AND missing IS NOT NULL
 AND received+missing=expected AND digest IS NOT NULL AND import_id IS NOT NULL)),
 CHECK(state<>'staged' OR payload_json IS NOT NULL)
) STRICT;
CREATE UNIQUE INDEX ux_open_batch ON demo_batch(run_id) WHERE state<>'committed';
CREATE TABLE demo_event (
 run_id TEXT NOT NULL REFERENCES demo_run(id), seq INTEGER NOT NULL CHECK(seq>0),
 event_key TEXT NOT NULL, kind TEXT NOT NULL, actor_id TEXT NOT NULL REFERENCES core_user(id),
 presenter_id TEXT REFERENCES core_user(id), synthetic_at INTEGER NOT NULL, real_at INTEGER NOT NULL,
 details_json TEXT NOT NULL CHECK(json_valid(details_json)),
 PRIMARY KEY(run_id,seq), UNIQUE(run_id,event_key)
) STRICT;
CREATE TABLE demo_report (
 id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES demo_run(id),
 requester_id TEXT NOT NULL REFERENCES core_user(id),
 kind TEXT NOT NULL CHECK(kind IN ('health','sensors','anomalies','rul','recommendations','schedule','completion','readiness','downtime','savings','model','history','summary')),
 format TEXT NOT NULL CHECK(format IN ('pdf','csv')), as_of INTEGER NOT NULL,
 scope_json TEXT NOT NULL CHECK(json_valid(scope_json)),
 snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
 renderer TEXT NOT NULL, created_at INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('queued','ready','failed')),
 file_bytes BLOB, digest TEXT, error_code TEXT,
 data_origin TEXT NOT NULL DEFAULT 'synthetic' CHECK(data_origin='synthetic'),
 CHECK(state<>'ready' OR (file_bytes IS NOT NULL AND length(file_bytes)>0 AND digest IS NOT NULL AND length(digest)=64)),
 CHECK(state<>'failed' OR error_code IS NOT NULL)
) STRICT;
CREATE INDEX ix_demo_exports ON demo_report(requester_id,created_at);
ALTER TABLE pm_model_result RENAME COLUMN problem_class TO legacy_class;
ALTER TABLE pm_model_result ADD COLUMN problem_class TEXT CHECK(length(trim(problem_class))>0);
ALTER TABLE pm_model_result ADD COLUMN failure_mode_id TEXT REFERENCES pm_failure_mode(id);
ALTER TABLE pm_model_version ADD COLUMN profile_id TEXT REFERENCES demo_profile(id);
ALTER TABLE core_task ADD COLUMN run_id TEXT REFERENCES demo_run(id);
CREATE TRIGGER demo_result_class BEFORE INSERT ON pm_model_result
WHEN NEW.legacy_class IS NOT NULL OR
 (NEW.method='model' AND NEW.problem_class IS NULL) OR
 (NEW.problem_class IS NOT NULL AND NEW.problem_class<>'normal' AND NOT EXISTS
 (SELECT 1 FROM pm_failure_mode f JOIN pm_component c ON c.component_type_id=f.component_type_id
 WHERE c.id=NEW.component_id AND f.id=NEW.failure_mode_id AND f.issue_group=NEW.problem_class))
BEGIN SELECT RAISE(ABORT,'CLASS_PROFILE_MISMATCH'); END;
CREATE TRIGGER pm_forecast_bounds BEFORE INSERT ON pm_forecast
WHEN (NEW.status='available' OR NEW.remaining_early IS NOT NULL OR NEW.remaining_expected IS NOT NULL OR NEW.remaining_late IS NOT NULL)
 AND (NEW.remaining_early IS NULL OR NEW.remaining_expected IS NULL OR NEW.remaining_late IS NULL
 OR NEW.remaining_early<0 OR NEW.remaining_expected<NEW.remaining_early OR NEW.remaining_late<NEW.remaining_expected
 OR NEW.remaining_late>1.7976931348623157e308)
BEGIN SELECT RAISE(ABORT,'INVALID_RUL'); END;
CREATE TRIGGER pm_model_result_bounds BEFORE INSERT ON pm_model_result
WHEN (NEW.remaining_early IS NOT NULL OR NEW.remaining_expected IS NOT NULL OR NEW.remaining_late IS NOT NULL)
 AND (NEW.remaining_early IS NULL OR NEW.remaining_expected IS NULL OR NEW.remaining_late IS NULL
 OR NEW.remaining_early<0 OR NEW.remaining_expected<NEW.remaining_early OR NEW.remaining_late<NEW.remaining_expected
 OR NEW.remaining_late>1.7976931348623157e308)
BEGIN SELECT RAISE(ABORT,'INVALID_RUL'); END;
CREATE TRIGGER demo_event_no_update BEFORE UPDATE ON demo_event
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_event_no_delete BEFORE DELETE ON demo_event
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_profile_no_update BEFORE UPDATE ON demo_profile
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_profile_no_delete BEFORE DELETE ON demo_profile
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_batch_no_update BEFORE UPDATE ON demo_batch WHEN OLD.state='committed'
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_batch_no_delete BEFORE DELETE ON demo_batch WHEN OLD.state='committed'
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_report_no_update BEFORE UPDATE ON demo_report WHEN OLD.state='ready'
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
CREATE TRIGGER demo_report_no_delete BEFORE DELETE ON demo_report WHEN OLD.state='ready'
BEGIN SELECT RAISE(ABORT,'APPEND_ONLY'); END;
PRAGMA user_version=3;
COMMIT;
```

**Activation.** Execute §7.1 settings outside the transaction. Roll back on first SQL error. Compare original table counts and foreign_key_check and require integrity_check = ok. Read legacy predictions via COALESCE(problem_class,legacy_class). A null profile is historical only and cannot qualify for new inference. Seed reviewed revisions and mode codes via the master-data service. Existing metrics remain in pm_model_version. Store profile revision and split digest with each evaluation. Reject incompatible classes before activation. Create a paused run for legacy data using the recorded seed, audited import manifest and last confirmed period. Retire outstanding V2 leases and reconcile pending imports before enabling playback. Historical records inherit their database's run identity. Never merge archives into the live file. Restore the verified backup if checks fail.

**Service invariants.** Resolve profile and component type in one transaction. Recheck overlap, authority, state transition, run UUID, next sequence, expected version and current lease before every write. After initialization require run_id on each queued PM task. Commit task completion, projection, event, checkpoint and change notice together. Release staged payloads only during commit. Scope all reads, including event details and snapshots. Generate IDs and idempotency replies in the write transaction. Derived records inherit the run origin.

#### V3.2 compatibility

Keep `PRAGMA user_version=3` for the data schema. The additional role grants and catalogue records are versioned seed data. For a clean install use the code above. For a V3 or V3.1 file verify table and trigger signatures, take a verified backup and skip the schema migration. Apply the idempotent P1 grant changes, revoke affected sessions, audit the seed revision and prepare a new fixture in P2. Archive prior runs before switching, retain legacy model metadata and mark incompatible bundles retired. Keep immutable history readable. Never reinterpret an old classifier label as a new code.

Load the frozen profile by ID and verify its type and digest. For each new candidate require exactly one registration outcome per profile, a unique component type for each code and a matching pair of failure-mode rows. The service checks the profile revision and driver slot as well as the SQL trigger's group match. Keep the shared artifact file once. Model activation reads a digest and updates profile rows in a transaction, with historical rows retained for audit. The added test cases use existing columns and event records.

---

## 8. Angular application

### 8.1 Structure

| Area | Contents |
| --- | --- |
| `core` | `AuthService`, `SessionStore`, `ApiClient`, `ProblemHandler`, HTTP interceptors (CSRF, correlation ID, `If-Match`), route guards, application shell |
| `shared` | `SyntheticBannerComponent`, `FeedControlComponent`, `BasisLabelComponent`, `MethodLabelComponent`, `FreshnessBadgeComponent`, `TimePairComponent` (observed and received), `ReasonDialogComponent`, `ProblemPanelComponent`, `EmptyStateComponent`, `DataTableComponent`, date and duration pipes |
| `pm`, `admin` | Lazy-loaded feature areas with their pages, components and services |

- State is held in signal-based feature stores. The server is the source of truth, so no operational data is written to browser storage.
- TypeScript API types are generated from the OpenAPI document in CI. A changed contract that breaks the frontend fails the build.
- Guards and hidden buttons are for convenience only. The server makes every access decision.

### 8.2 Routes

| Route | Page | Permission | Features |
| --- | --- | --- | --- |
| `/login`, `/account/password` | Sign-in, password change | none / signed in | Platform |
| `/pm/assets`, `/pm/assets/:aid` | `AssetListPageComponent`, `AssetDetailPageComponent` | `pm.asset.read` | PM-F01, F02, F03 |
| `/pm/alerts`, `/pm/alerts/:id` | `AlertWorklistPageComponent`, `AlertDetailPageComponent` | `pm.asset.read` | PM-F04, F05 |
| `/pm/schedule` | `SchedulePageComponent` | `pm.asset.read` | PM-F06 |
| `/pm/planning-inputs` | `PlanningInputsPageComponent` | `pm.planning.manage` | PM-F03, F06 |
| `/pm/jobs`, `/pm/jobs/:jid` | `MyJobsPageComponent`, `JobDetailPageComponent` | `pm.asset.read` | PM-F07 |
| `/pm/readiness` | `ReadinessPageComponent` | `pm.asset.read` | PM-F08 |
| `/pm/costs` | `CostImpactPageComponent` | `pm.asset.read` | PM-F09 |
| `/pm/what-if` | `WhatIfPageComponent` | `pm.plan.edit` | PM-F10 |
| `/pm/recurring`, `/pm/recurring/:id` | `RecurringIssuesPageComponent`, `SharedFindingPageComponent` | `pm.asset.read` | PM-F11 |
| `/pm/resources` | `ResourcesPageComponent` | `pm.asset.read` | PM-F12 |
| `/pm/forecast-review` | `ForecastReviewPageComponent` | `pm.asset.read` | PM-F13 |
| `/pm/continuity` | `ContinuityPageComponent` | `pm.asset.read` | PM-F14 |
| `/pm/models` | `ModelPageComponent` | `pm.model.read` for metadata, `pm.model.activate` for activation | DR-04 |
| `/pm/history` | `HistoryPageComponent` | `pm.history.read` | PM-F15 |
| `/admin/users`, `/admin/settings`, `/admin/master-data` | `UserAdminPageComponent`, `SettingsPageComponent`, `MasterDataPageComponent` | `core.user.manage`, `core.config.manage`, `pm.master.manage` | Platform, PM-F15 |
| `/admin/audit` | `AuditPageComponent` | `core.audit.read` | Platform |

### 8.3 Common behaviour

- **Every page** has loading, empty, partial, error and no-access states. A failed refresh keeps the previous data on screen with its time and a warning.
- **Forms** use typed reactive forms. Client checks give early feedback; the server repeats every check and returns field-level problems, which appear beside the field.
- **Conflicts.** On `409 VERSION_CONFLICT`, the page shows what changed and keeps the user's input.
- **Consequential actions** (approve an action, close an alert, confirm, reschedule, complete a job, apply a plan) show a summary of what will be recorded, and the button names the action.
- **Accessibility.** Keyboard operation, visible focus, labels on all controls, and no meaning conveyed by colour alone. The formal standard is UR-29.
- **Sign-out on idle.** The page warns two minutes before the session ends. Unsaved text stays on screen during re-authentication.

### 8.4 Live updates (DR-03)

| Screens | What refreshes by itself |
| --- | --- |
| `AssetListPageComponent`, `AssetDetailPageComponent` | Condition, readings, charts, forecasts and model results |
| `AlertWorklistPageComponent`, `AlertDetailPageComponent` | New alerts, urgency, order and recommendations |
| `SchedulePageComponent`, `ResourcesPageComponent`, `WhatIfPageComponent` | Bookings, review flags, allocations and "Out of date" marks |
| `MyJobsPageComponent`, `JobDetailPageComponent` | Assigned jobs, status and outcomes |
| `ReadinessPageComponent`, `CostImpactPageComponent` | Availability, projection and recorded costs |
| `RecurringIssuesPageComponent`, `ForecastReviewPageComponent`, `ContinuityPageComponent`, `HistoryPageComponent` | Counts, results, contact times and new entries |
| Signed-in operational views | Synthetic time and feed state within scope |

Operational pages with asset access ask `GET /api/v1/pm/updates` for changes every three seconds. Refresh only visible, changed data. Stop while hidden and catch up when the tab returns. Models refreshes from the authorized metadata endpoint. Login, administration and metadata-only users never poll PM asset changes.

- An update never clears a filter, selection, scroll position or anything typed. If a record being edited changes, the page says so and keeps the user's text.
- Changed values are highlighted briefly, unless the user's system asks for reduced motion.
- Live views show their last successful refresh. On failure retain earlier values with a visible stale warning. A first load without a successful response shows an error without invented values.

### 8.5 Functional integration

Use the existing routes. The server owns all predictions, status changes and report totals.

| Host | Additions and tests |
|---|---|
| Assets and asset detail | Select fixture through the authorized reset flow. Filter by domain, parent, component, profile, revision and method. Drill from a platform to its components. Show observed context, signal units, missing evidence, selected forecast source and explanation. |
| Models | Display the twenty profile statuses, active revision, method, sample counts, missing predictions, error, coverage and blocked reasons. Separate shared artifact health from eligibility. Offer activation only with permission and a reason. |
| Alerts and schedule | Use a single timeline for first evidence, statistical warning, ML confirmation and later revisions. Display action deadline, earliest crossing and rejected windows. Stop for an expired version or a resource conflict. |
| Job detail and readiness | Collect the additional checks in §5.21. Show subsystem status separately from distinct parent counts. Offer the forecast and observed downtime views in the same local time zone. |
| Feed controls | Choose the journey, confirm the fixture and named actors, and follow checkpoints. Discard cached identifiers and require sign-in after reset. Restrict the administrative reset action to Settings. |
| History, costs, assets and readiness | Request scoped PDF/CSV, poll report status, recheck access after a scope change and verify file type before download. |

---

## 9. Errors, logging and decision history

### 9.1 Error responses

```json
{
  "type": "urn:aimi:problem:VERSION_CONFLICT",
  "title": "This booking was changed by someone else.",
  "status": 409,
  "code": "VERSION_CONFLICT",
  "data_origin": "synthetic",\n  "correlation_id": "…",
  "errors": [{ "field": "start_at", "message": "…" }]
}
```

| Status | Codes | User sees |
| --- | --- | --- |
| 400 / 422 | `VALIDATION_FAILED`, `REASON_REQUIRED`, `INVALID_TRANSITION` | What to correct, beside the field |
| 401 | `SESSION_EXPIRED` | Sign-in prompt; entered text is kept |
| 403 | `PERMISSION_DENIED`, `NOT_ASSIGNED`, `CSRF_FAILED` | The action is not available to this user |
| 404 | `NOT_FOUND` | Same message for missing and out-of-scope records |
| 409 | `VERSION_CONFLICT`, `IDEMPOTENCY_MISMATCH`, `RECOMMENDATION_SUPERSEDED`, `INSUFFICIENT_STOCK`, `PLAN_OUT_OF_DATE`, `MODEL_TARGETS_MISSED` | What changed and how to continue |
| 413 / 415 | `FILE_TOO_LARGE`, `FILE_TYPE_REJECTED` | List of problems; nothing was imported |
| 429 | `TOO_MANY_ATTEMPTS` | When to try again |
| 500 / 503 | `INTERNAL_ERROR`, `DATABASE_BUSY`, `DEMO_RESETTING` | A reference number, or "The demo is being reset". Never a stack trace, SQL or path. |

### 9.2 Background failures

- A task is leased for a limited time. If the worker stops, the lease expires and the task runs again. Task handlers are therefore safe to repeat.
- Three attempts with increasing delay, then `failed`. Failed tasks are logged and reported by `GET /health`.
- If reassessment fails, the previous assessment stays visible with its time, and the asset is marked "Reassessment failed". An old result is never presented as current.
- If the feed stops, everything else keeps working. The control bar shows the time of the last batch.
- On model failure, use the per-output fallback matrix in §5.17.5. Log the exact cause and preserve valid independent evidence.

### 9.3 Logging

- Structured JSON lines with time, level, event, correlation ID, user ID, route, duration and result.
- Never logged: passwords, session or CSRF tokens, request bodies, finding text or sensor values.
- Rotated locally.
- Security events (failed sign-in, lockout, denied access, role change) are written to both the log and the decision history.

### 9.4 Decision history (ED-19)

- Each history entry is written in the same transaction as its change. If the entry cannot be written, the change does not happen.
- An entry holds the person, role, real time, synthetic time, action, record, previous and new values, and the reason where one is required.
- The table is append-only (7.2). The tamper-evident hash chain planned earlier is left out of the demo (13.2).
- Recorded actions: sign-in and sign-out, account and role changes, settings and master data, imports, availability records, alert changes and closure, approvals and overrides, booking, rescheduling and exceptions, completions and corrections, outcome overrides, allocations, planning inputs, cost assumptions, applied plans, shared findings and review corrections. Feed start, pause, speed and reset, and model activation, are recorded too.

### 9.5 Health

`GET /health` reports the database, schema version, SQLite version, worker, feed, oldest waiting task and failed tasks. `aimi demo start` waits for it before showing the address.

---

## 10. Testing, feedback and bug fixing

Every screen, every feature, the data feed, the trained model and the demo story go through the same cycle: test it, collect feedback, fix what is found, and test it again. The cycle runs at the end of each phase on what that phase built, and once more over the whole system in Phase 12.

### 10.1 The cycle

```mermaid
flowchart LR
  T["1 Test every screen<br/>and feature"] --> F["2 Collect feedback<br/>from its users"]
  F --> L["3 Log each finding"]
  L --> X["4 Fix the cause and<br/>add a test for it"]
  X --> R["5 Retest the fix and<br/>everything it touches"]
  R --> Q{"Anything<br/>still open?"}
  Q -->|"yes"| X
  Q -->|"no"| A["6 Run the full<br/>round again"]
  A --> N{"New bugs<br/>found?"}
  N -->|"yes"| L
  N -->|"no"| D["Final version"]
```

1. **Test.** Run the automated tests, then work through the screen checklist (10.3), the feature checklist (10.4) and the feed, model and story checklist (10.5) by hand.
2. **Collect feedback.** The reviewer named for each screen completes its main task without help. Record what they could not do, misread or found missing, as well as errors.
3. **Log.** Every finding goes into the project's issue tracker with: screen, feature or demo requirement ID, steps, expected result, actual result, screenshot, correlation ID, severity and reviewer.
4. **Fix.** First write an automated test that fails because of the bug. Then correct the cause, not only the symptom, and check whether the same mistake exists on other screens.
5. **Retest.** Someone other than the developer who fixed it confirms the fix. Rerun all tests for that feature and for the features that depend on it (12.1).
6. **Repeat.** When no finding is open, run the complete round again. **The version is final only when a full round over all screens, features, the feed, the model and the demo story finds no new bug.** If it finds one, the cycle starts again from step 3.

A request for something the specifications do not contain is recorded as a change request for the product owner, not as a bug.

| Severity | Meaning | Rule |
| --- | --- | --- |
| Critical | Wrong or invented result shown as correct, data lost, access outside scope, or a decision record changed | Stop other work on that feature and fix now |
| High | A requirement or acceptance criterion fails | Fix before the phase ends |
| Medium | The task can be completed, but with difficulty or a workaround | Fix before the phase ends |
| Low | Wording, spacing or a minor visual fault | Fix before the final version |

### 10.2 Automated tests

| Level | Tools | Scope |
| --- | --- | --- |
| Unit | pytest, Hypothesis; Angular's test runner | Freshness, roll-up, detection, forecasting, urgency, scheduling, projection and cost rules. Clock and IDs are injected. |
| Property | Hypothesis | Availability counts always sum to the total; an asset is never counted twice; the same readings always give the same forecast; reading arrival order never changes the final assessment |
| Integration | pytest with a real temporary SQLite file | Constraints, triggers, transactions, migrations, two users changing the same record |
| Contract | OpenAPI comparison | No unplanned change |
| Acceptance | pytest and Playwright | One automated test named after each of the 26 criteria, for example `test_pm_f12_a1_last_spare` |
| Screen | Playwright | Every screen in 10.3 opened as each role, in each state, with no console error |
| Real data | Playwright | Opened with the API stopped, no screen shows any value. A value changed through the API changes on screen. No sample data exists in the frontend code. (DR-01) |
| Feed and live updates | pytest and Playwright | Tests DR-02.T1 to T5, DR-03.T1 and DR-10.T1 in 5.16 |
| Trained model | pytest | Tests DR-04.T1 to T15 in 5.17 |
| Demo journeys | Playwright and independent presenter | DR-05.T1/T2, all four §6.5 journeys, both warning orders, scope checks and repeated runs after reset |
| Access | pytest | Login, permission matrix, scope on every endpoint, CSRF, session end |
| No network | Playwright with the laptop's network off | The demo story, the model, and a check that the browser requests only its own address |
| Laptop run | Scripted | The feed running for 30 minutes at 4×, with the worker and screens keeping up |
| Restart | Scripted | Stop all programs during a batch, start again, and continue with nothing lost |

Calculation modules (`assessment`, `detection`, `forecasting`, `scheduling`, `readiness`, `costs`, and the inputs and explanations in `ml`) need at least 90% branch coverage. Other modules have no numeric target and are covered through acceptance and screen tests.

**Test data.** Fictional and committed under `fixtures/`: the demo fleet scenario, a separate model test set (5.17), and a logistics fleet dataset containing the five cases the specification asks for: a developing issue, expected changes under load, an evidence gap, a scheduling conflict, and a completed action with a recorded outcome.

### 10.3 Screen checklist

**Check on every screen:**

- Loading, empty, partial, error and no-access states appear correctly.
- Every button, link, filter, sort and dialog works, including Cancel and the browser's Back button.
- Every form rejects missing and invalid input beside the field, and keeps what was typed.
- Values match the API and the database, with unit, time and the correct Observed, Forecast, Assumption or Estimate label.
- Each role sees only its permitted actions and records.
- The screen works by keyboard, at 200% zoom and at the smallest supported width.
- There are no console errors, failed requests or requests to other origins.
- The synthetic-data banner is visible, and the screen updates by itself as described in 8.4.
- Opened with the API stopped, the screen shows an error and no values.

**Check on each screen in particular:**

| Screen | Specific checks | Feedback from |
| --- | --- | --- |
| Sign-in and password change | Lockout, expired session, same message for every failure | All roles |
| `AssetListPageComponent` | Filters, search, condition driver | PM planner, leader |
| `AssetDetailPageComponent` | Chart units, ranges, events; incomplete coverage; forecast unavailable | PM planner |
| `AlertWorklistPageComponent` | Ranking and its reasons; overdue; planned alerts still listed | PM planner |
| `AlertDetailPageComponent` | Evidence links; original and revised recommendation; closing rules | PM planner |
| `SchedulePageComponent` | Every conflict explained; exception reason; review flag; shared stop | PM planner |
| `PlanningInputsPageComponent` | Overlaps rejected; a change flags affected bookings | PM planner |
| `MyJobsPageComponent` | Only assigned jobs can be changed | Technician |
| `JobDetailPageComponent` | Start, complete, correct; missing cost; each outcome | Technician, PM planner |
| `ReadinessPageComponent` | Counts reconcile; empty group; asset with two jobs counted once | Leader |
| `CostImpactPageComponent` | Negative result; missing input; shared stop counted once | Leader, PM planner |
| `WhatIfPageComponent` | Approved plan unchanged; out-of-date option cannot be applied | PM planner |
| `RecurringIssuesPageComponent` | Affected, assessed and unassessed counts | PM planner |
| `SharedFindingPageComponent` | Evidence for each asset; follow-up owner and date | PM planner |
| `ResourcesPageComponent` | Last spare allocated once; delayed delivery; crew shortage | PM planner |
| `ForecastReviewPageComponent` | Rates exclude awaiting and unverified cases; zero eligible | PM reviewer |
| `ContinuityPageComponent` | Both times shown; effects of a late import | PM planner |
| `HistoryPageComponent` | Previous and new values, actor, reason; other groups absent | PM reviewer |
| `ModelPageComponent` | Administrator-only access, qualification by profile, real and fallback methods, failed activation, atomic rollback, no asset calls | PM planner, administrator |
| `UserAdminPageComponent` | Granting and revoking a role ends sessions | Administrator |
| `SettingsPageComponent` | Invalid values rejected; change audited | Administrator |
| `MasterDataPageComponent` | Records in use cannot be broken by an edit | Administrator |
| `AuditPageComponent` | Search; read-only; complete; first entry after a reset | Security auditor |

### 10.4 Feature checklist

For each of the 15 features, before it is accepted:

- [ ] Every numbered requirement has been exercised through the interface, not only through the API.
- [ ] Every acceptance criterion passes as an automated test and by hand.
- [ ] Wrong, missing, late, duplicate and boundary inputs have been tried.
- [ ] Two users have changed the same record at the same time.
- [ ] Each role has been tried, including one with no access.
- [ ] The decision-history entries are correct.
- [ ] Features that depend on it (12.1) still pass.
- [ ] Feedback from its users has been collected, and every finding is fixed and retested.

### 10.5 Feed, model and demo story checklist

These go through the same cycle as screens and features, with the same severities.

| Item | Check | Feedback from |
| --- | --- | --- |
| Feed controls | Planner start, speed, pause, consent and reset. Administrator can reset only from Settings. Check actor revocation and stopped feed. | Planner, administrator |
| Live screens | Every row in 8.4, with a filter set, a record selected and a form half filled in | Planner, technician, leader |
| Trained model | Reconcile each profile’s evidence with its method. Include both driver patterns, an unsupported case and a healthy context change. | Maintenance engineer or stand-in |
| Backup formulas | Model file removed, signal missing, component without a model: reason shown each time | Planner |
| Synthetic labels | Banner on every screen at every size; labels on charts and results | All roles |
| Demo journeys | Run J1–J4, check the evidence at each stop, replay inspection and corrective branches and compare parent totals. | Presenter and independent reviewer |
| Second run | Reset, then the whole story again with the same figures | Presenter |

### 10.6 Round report and final version

Each round produces one report with: the version tested; every screen and feature with its result and reviewer; findings opened, fixed and still open; and the tests added.

**The version is accepted as final when:**

1. Pass all 26 baseline acceptance criteria and the §15 extension checks for the declared release.
2. Pass every applicable screen, feature and contract check in the same round. Record exact exceptions against the formula-only rehearsal.
3. **Formula rehearsal** requires fallback, failure handling, labels, all four journeys and replay tests. Record unavailable trained checks as blocked. **Full demonstration** requires all twenty current profile revisions qualified and active for the model run, DR-04.T1–T15, both DR-05 tests, the profile matrix in §10.8 and both paths on all four journeys. Report each profile that falls back unexpectedly and investigate it. A forecast with a missing input should still fall back on purpose.
4. Require a clean round with no unresolved defects in the declared scope and independent presenter sign-off.
5. Pass offline, sustained, restart, backup, replay and export checks on the same build.

### 10.7 Laptop acceptance targets

Proposed budgets on §2.3 hardware with the local fixture prepared. Measure cold startup to health-ready ≤30 s and reset to login ≤20 s across five attempts each. Run five sessions at 4× for 30 minutes without story pauses, 12 assets, hourly density, no duplicate or skipped slots, no growing queue and peak application memory ≤4 GB. Measure p95 batch commit through worker completion ≤3 s, poll visibility ≤5 s after completion and p95 export ≤10 s for a 1,000-row snapshot over 20 attempts. Record actual p95, maximum, free disk, hardware, dataset and versions. Missing measurements block release. Keep the 60-second batch test separate from presenter holds.

Inject a process exit before staging, before commit, after commit before acknowledgement and during reset. Expect one committed effect, correct last checkpoint, no leaked sessions after reset, verified archive and deterministic resume. Deny an old worker after reset even if its numeric task ID is reused. Test disk-full before replacement, lost model file, damaged archive, overlapping booking attempts for one kit, late pre-repair evidence and an identical replay with different arrival order. Preserve results and rerun regressions after every fix.

After a change, repeat the affected checks and the complete release round on the same build.

### 10.8 Equipment acceptance matrix

| Suite | Minimum coverage | Required record |
|---|---|---|
| Catalogue | 20 codes, five per domain, both L03 assets and all five fixtures | Resolved profile digest, signal units, parent mapping and check schema |
| Functional | 20 × 5 = 100 core cases for each path under review | Healthy, missing required signal, progressive fault, inspection only and completed service |
| Directional | 20 × 2 = 40 distinct driver cases | Primary and alternate evidence, correct direction, correct group, no fabricated diagnosis |
| Duration and speed | 20 × 5 × 3 = 300 untreated runs on the designated primary driver | Event order at 1×, 2× and 4×, first warning, crossing, measured lead and misses |
| Trained coverage | 20 qualification rows and 20 independent demonstration replays | Actual profile-specific confirmation and selected regressor output in each eligible replay. Record the fallback reason separately when blocked. |
| Journeys | Four journeys × two methods × two runs = 16 automated runs for full release, plus independent presenter review | Same fixture seed, comparable decisions, distinct run IDs and evidence links |
| Application examples | Land context, site file exchange, calibration, quality, system status and vessel roll-up | Trace each check to §15.2. No real network or operational data. |

Use the same application services and a virtual wall clock for the large replay matrix. Measure the real clock separately for §10.7 and the three timed June scripts. For comparison across speeds, fix the seed, profile, path and inputs and exclude randomized IDs, actual receipt time and wall time from the result digest. Each row in the evidence file includes build, case ID, profile revision, fixture, parent tag, seed, method, observed outputs, expected invariant, result and reviewer. Keep `passed`, `failed`, `blocked` and `not run` distinct. Every applicable result must pass for the declared release.

---

## 11. Backup and maintenance

Reduced to what a laptop demo needs (DR-06). Deployment is not part of this plan (Section 1.4).

### 11.1 Backup

- A copy of the database is saved automatically before every reset and every schema change. `aimi backup` makes one at any time.
- Copies use SQLite's online backup API. **The live file is never copied directly**, because recent changes may exist only in the separate `-wal` file.
- Each copy is opened and checked with `PRAGMA integrity_check`. The last five are kept in `archive/`.
- Restoring is tested by the reset test (`DR-02.T4`), which uses the same method.

### 11.2 Maintenance

| When | Work |
| --- | --- |
| While running | Clean up live-update rows and idempotency keys older than 24 hours; retry failed tasks |
| Before each demonstration | Start, check the health page and the active model, run the story test, reset |
| When a library changes | Rebuild, then run the full test round |
| When scikit-learn, NumPy, SciPy or Joblib changes | Train, evaluate and register a new model version |

Deliver the start/reset guide, four presenter walkthroughs, updated user guide, catalogue and site-file instructions, dataset and model evaluation record, and the reproducible acceptance report. Keep versioned configuration and measurements together. Do not include accounts or passwords in the reports.

---

## 12. Dependencies, sequence and phases

### 12.1 Feature dependencies

| Feature | Needs first | Why |
| --- | --- | --- |
| PM-F02 | PM-F01 | Needs readings and operating conditions |
| PM-F03 | PM-F01, F02 | Needs comparable readings |
| PM-F04 | PM-F02, F03 | Explains anomalies and timing |
| PM-F05 | PM-F02, F03, and the group minimum from PM-F08 | Urgency uses the act-by date and availability effect |
| PM-F06 | PM-F03, F04, F05, and parts and crew records from PM-F12 | Checks windows against constraints |
| PM-F07 | PM-F02, F06 | Verifies with the detection rules |
| PM-F08 | PM-F01, F03, F06 | Projects bookings and forecasts |
| PM-F09 | PM-F06, F07 | Uses planned and recorded downtime |
| PM-F10 | PM-F06, F08, F09 | Reuses their calculations |
| PM-F11 | PM-F02 | Compares anomalies |
| PM-F12 | PM-F03, F06 | Demand from jobs and forecasts |
| PM-F13 | PM-F03, F05, F07 | Compares predictions with findings |
| PM-F14 | PM-F01 to F06 | Runs late data through the pipeline |
| PM-F15 | Platform; must exist before any PM total | Scope applies to everything |
| Feed (DR-02) and refreshing screens (DR-03) | PM-F01 | Uses reading import and the synthetic clock |
| Trained model (DR-04) | PM-F02, F03 formulas | Uses the same comparable readings, and is compared with the formulas |
| Demo journeys (DR-05) | PM-F01 to F09, feed and profile revisions | P8 checks June, P9 adds three domain journeys, P10 automates playback. Formula rehearsal remains possible when model evidence is blocked. |

### 12.2 Phases and release gates

Build in order. P0 installs the schema. P1–P4 prepare identity, all profile definitions and the statistical path. P5 records the model outcome. Development continues through P12 with documented statistical fallback when needed. Mark dependent model checks blocked. Full sign-off requires §10.6. Complete each phase’s checks on available services, reserving integrated tests for the phase that delivers their last dependency.

```mermaid
flowchart LR
 P0 --> P1 --> P2 --> P3 --> P4 --> P5
 P5 -->|qualified or documented fallback| P6
 P6 --> P7 --> P8 --> P9 --> P10 --> P11 --> P12
```

| Phase and objective | Tasks and deliverables | Exit evidence |
|---|---|---|
| P0 · Foundation | Lock libraries and renderer offline. Install the schema, task loop, health endpoint and Angular shell. | Verify fresh creation, V2 upgrade and V3.1 compatibility. Measure startup. |
| P1 · Identity and scope | Seed grants including metadata read and administrative reset. Add sign-in, scoped clients and audit. | Test grant differences and existing routes. Repeat on new routes as they arrive. |
| P2 · Equipment and ingestion | Import all 20 profile definitions, mode pairs, units, contexts and action resources. Prepare June assets, baseline readings and asset views. | AT-13 validates the catalogue. Check scope, units and gap counts. Complete F01 anomaly-dependent checks in P4. |
| P3 · Simulation | Implement demo_run, demo_scenario, demo_batch and demo_event. Wire /runs, feed commands, ack and reset to FeedService | Verify clock, replay, pause, slot accounting and restart using ingestion only. Defer service responses to P7 |
| P4 · Detection and forecasts | Build F02/F03, finalize F01, threshold and forecast repositories, usage and history endpoints and forecast panel | F01–03 formula checks, declining trend and calendar boundary tests pass |
| P5 · Model qualification | Generate independent cohorts, fit the three estimators, calibrate one pooled radius, evaluate each profile and verify loading. Implement model metadata and activation. | Run DR-04.T1–T14 at service level using controlled fixtures, including the administrator-only account. Record qualification or blocked status for every profile. Complete report reconciliation in P10. |
| P6 · Recommendations and alerts | Seed group minima and daily capacity. Implement F04/F05 recommendations, decisions, ownership, planned job creation and alert detail. | Verify first-alert order and evidence updates. Complete booking-dependent F05.A2 in P7. |
| P7 · Resources and work | Add parts, crew, atomic assignment and allocation, booking, completion, subsystem events and structured outcome checks. Connect the feed. | Pass F05.A2, F06–07, last-kit race, DR-02.T5, inspection, replacement and evidence correction tests. |
| P8 · Readiness and cost | Finish F08/F09, projections, distinct parent and subsystem views, cost and history. Integrate June. | Check all totals, overlapping stops, both June warning orders and the manual and browser walkthrough with available methods. |
| P9 · Domain journeys | Populate remaining fixture assets from P2 revisions. Run J2–J4 through the existing interfaces and the extra land case. | Run all profile, driver, horizon and speed checks, S01–S14 and four domain walkthroughs. Defer facility exchange to P11. |
| P10 · Playback and exports | Implement actor consent, checkpointed playback, report snapshots and PDF/CSV rendering. | Test all journeys, three June timing modes, actor interruption and 26 report combinations. Finish DR-04.T15 on model reports and repeat affected checks in P11. |
| P11 · Advanced analysis | Finish F10–F15, including grouped findings, resource conflicts, outcome reviews and scoped site imports. | Check all baseline acceptance criteria, §6.3, fictional facility files, full role matrix and outcome reports. |
| P12 · Release review | Freeze build, schema, catalogue, model artifacts, contracts and guides. Run the full round with independent review. | State rehearsal or full release. Attach §10.6 evidence, timing logs, known limitations, reviewer decision and verified restore. |

### 12.3 Definition of done for a feature

All its requirements are implemented; its acceptance tests are automated and pass; permission, scope and history tests exist; its screens update by themselves and carry the synthetic label; its screens and its feature checklist have passed the cycle in Section 10 with no finding open; the API document and user guide are updated; and the demo story steps that use it still give the expected results.

---

## 13. Limitations, risks and reductions

### 13.1 Limitations and risks

| # | Limitation or risk | Effect | Response |
| --- | --- | --- | --- |
| 1 | The demo could be mistaken for a system ready for use | Decisions based on invented data | Banner on every screen, synthetic label on the data, and Section 13.2 |
| 2 | SQLite allows one writer at a time | The feed, worker and users could wait for each other | Short transactions, one batch every three seconds, and the 30-minute laptop run |
| 3 | SQLite's WAL-reset defect affects versions before 3.51.3 | Possible database corruption | Version check at startup, and a pinned SQLite library |
| 4 | The laptop sleeps, restarts or runs out of space during a demo | The story stops | Batches are repeated safely after a restart; the demo guide covers power and disk settings |
| 5 | Training and test histories are synthetic | Results apply only to the tested fixtures | Label every result and keep real-world claims outside this demonstration. |
| 6 | Training data and demo data come from the same kind of generator | Accuracy looks better than it would elsewhere | Harder test set, different seed for the demo fleet, both results shown |
| 7 | The model may miss its targets or fire outside the story's expected days | Demo story changes | Formulas remain as backup; the discrepancy is investigated in Phase 8, never the displayed result |
| 8 | A model file works only with the library versions that trained it | The model stops after an upgrade | Version check, automatic use of the formulas, and retraining |
| 9 | Remaining life assumes wear continues in a similar way | Sudden failures are missed or mistimed | Show the range and uncertainty, and track results in PM-F13 |
| 10 | The worker falls behind at 4× | Late results on screen | The feed waits for the worker before sending the next batch |
| 11 | One pooled radius may fit some profiles poorly | Very wide ranges or poor coverage | Show width and coverage per profile. Block profiles that miss a gate and preserve the statistical route. |
| 12 | Larger training cohorts consume memory or disk | Long setup time | Generate compact batches before the demo. Measure training separately from playback and retain verified local artifacts. |
| 13 | Multiple components belong to one vessel | Double-counted outages or overstated readiness | Count distinct parents, merge intervals and verify N-01 and N-02 separately. |

### 13.2 What was reduced for the demo, and what real-world use would still need (DR-06)

Login, user roles, access limits and decision history are **kept**.

| Area | In the demo | Real-world use would still need |
| --- | --- | --- |
| Network | One laptop, local connections only, no HTTPS | Server setup, HTTPS and certificates, firewall, network approval |
| Stored data | The laptop's own protection | Encrypted database, files and backups, with key management |
| Sign-in | Passwords, short lockout, longer sessions | Organisation directory or smart card, second factor, approved password and session limits |
| Decision history | Append-only tables | Tamper-evident hash chain or external store, regular verification, agreed retention |
| Software supply | Fixed library versions | List of components, vulnerability scanning, signed releases |
| Security testing | Login, roles, access limits, form and file checks | Independent security test, accreditation, classification markings |
| Backup | Copies before reset and on request, on the same laptop | Scheduled copies on another device, restore rehearsals, agreed recovery times |
| Performance | Demo pace, 30-minute run, 12 vehicles | Tests with real fleets, more users and long running; a different database if constant availability is needed |
| Logs | Local file | Central collection, alerts and review |
| Data sources | Synthetic feed and file import | Approved connections to real sensors and maintenance systems, data-quality checks, and handling rules for real information |
| Trained model | Synthetic training and test data | Real failure records, engineering approval, a trial beside existing practice, monitoring for falling accuracy, and approved retraining |
| Limits and thresholds | Synthetic values | Values approved by maintenance engineering for each equipment type |

---

## 14. Open questions and demo answers

Every question below has an answer for the demo, so none blocks development (DR-07). The party named in the last column must answer it before real-world use. Numbers match the companion plan, so missing numbers concern only Digital Twin.

| ID | Question | Answer used in the demo | Who answers it for real-world use |
| --- | --- | --- | --- |
| UR-01 | Which implementation revision governs this demo? | V3.2 supersedes V3.1. Keep earlier files for reference. | Project sponsor |
| UR-04 | Should Predictive Maintenance exchange data with Digital Twin? | No exchange | Product owner |
| UR-05 | Which classification, marking and accreditation rules apply, including approved cryptography? | No markings; the demo controls in Section 4 | Security authority |
| UR-06 | Local accounts, directory or smart card? Is a second factor required? | Local accounts, one factor | Security authority |
| UR-07 | Password, lockout and session limits? | Values in Section 4.1 | Security authority |
| UR-08 | How long are audit records, readings, jobs and decisions kept, and how are they disposed of? | Kept until reset; the last five archived copies are kept | Records authority |
| UR-09 | What outage and data loss are acceptable? | Copies before each reset and on request; restart by hand | Operations |
| UR-10 | How many users and how much data must the system support? | One laptop, up to five signed-in sessions | Operations |
| UR-12 | How do sensor readings arrive, in what format and at what rate? | Synthetic feed, and JSON or CSV import | Maintenance systems owner |
| UR-14 | Expected ranges, thresholds, freshness limits, lead times and minimum history? | Synthetic fleet values, and the model targets in 5.17 | Maintenance engineering |
| UR-15 | Who supplies the failure-mode library? | The synthetic catalogue in §5.18 provides two driver patterns per profile and their checks. | Maintenance engineering |
| UR-19 | How is an approved job withdrawn? Only Planned, In Progress and Completed are defined. | No cancellation; the planner reschedules | Maintenance planning |
| UR-20 | Who are the "authorized users" for cost assumptions, and in which currency? | Planner; one configured currency | Finance |
| UR-21 | Does recorded availability expire if not updated? | No; its time is always shown | Operations |
| UR-22 | Which forecast is judged when several precede a threshold crossing? | The one in force at approval, otherwise the latest before the crossing | Maintenance engineering |
| UR-23 | When must the proposed job start and finish? | Allow preparation, start by the act-by date and finish by the early crossing boundary. See §5.3. | Maintenance planning |
| UR-25 | Which trained algorithms are required? | Three estimators, split conformal calibration and the statistical fallback in §5.17 | Product owner |
| UR-26 | What software runs at a disconnected site, and what does it export? | Documented JSON import | Maintenance systems owner |
| UR-27 | Is volume encryption enough, or must the database file itself be encrypted? | No encryption beyond the laptop's own | Security authority |
| UR-28 | Are the urgency weights and boundaries right? | Values in Section 5.5 | Operations |
| UR-29 | Required languages, browsers and accessibility standard? | English; current Chrome, Edge and Firefox ESR; WCAG 2.2 AA as the design target | Product owner |
| UR-31 | What counts as sufficient data and a similar pattern in PM-F11? | Enough readings for PM-F02 to judge; at least two assets | Maintenance engineering |
| UR-32 | May one planner approve and schedule the same work? | Yes, as the specification describes; both are audited | Security authority |

---

## 15. Traceability and completeness check

### 15.1 Requirements

| Requirement | Demand | Main implementation | Phase |
| --- | --- | --- | --- |
| PM-F01.1 | Find assets; condition, driver, time | `GET /assets`, `pm_asset_state` | 2, 4 |
| PM-F01.2 | Readings with units, ranges and events | `SignalHistoryChartComponent` | 2, 4 |
| PM-F01.3 | Current, stale, missing; what is assessable | `pm_freshness_rule`, `CoverageNoticeComponent` | 2, 4 |
| PM-F02.1 | Judge against comparable conditions | `pm_expected_profile`, `pm.detection`, trained model (5.17) | 4, 5 |
| PM-F02.2 | Start, detection, signals, severity | `pm_anomaly` | 4, 5 |
| PM-F02.3 | One warning per issue; history | `ux_anomaly_unresolved`, `pm_anomaly_history` | 4, 5 |
| PM-F03.1 | Range, threshold, assumption, uncertainty | `pm_forecast`, `ForecastPanelComponent`, trained model (5.17) | 4, 5 |
| PM-F03.2 | Dates only with reliable usage | `pm_usage_plan` | 4, 5 |
| PM-F03.3 | Update, keep, explain; unavailable | `change_cause`, `next_review_action` | 4, 5 |
| PM-F04.1 | What changed, verifiable | `pm_recommendation_evidence`, `ModelExplanationComponent` | 6 |
| PM-F04.2 | Provisional condition; check; gaps | `pm_failure_mode` | 6 |
| PM-F04.3 | Action, timing, options; preserved | `pm_action_decision.snapshot_json` | 6 |
| PM-F05.1 | Rank with reasons; filters | `urgency_reasons_json`, `AlertWorklistPageComponent` | 6 |
| PM-F05.2 | States, owner, action, closure reason | `pm_alert` | 6 |
| PM-F05.3 | Overdue and rising flags; stay visible | `pm.sweep`, worklist default | 6 |
| PM-F06.1 | Compare windows with all constraints | `pm.scheduling` checks | 7 |
| PM-F06.2 | Explain; unconfirmed; unresolved plan | `pm_schedule_evaluation` | 7 |
| PM-F06.3 | Named planner; exceptions; review flag | `pm_booking`, `pm_booking_revision` | 7 |
| PM-F06.4 | Shared stop | `pm_shared_stop` | 7 |
| PM-F07.1 | Job states and links | `pm_job` | 7 |
| PM-F07.2 | Finding, work, downtime, cost | `pm_job_completion`, `pm_cost_line` | 7 |
| PM-F07.3 | Before and after; separate outcome | `pm_outcome`, `BeforeAfterChartComponent` | 7 |
| PM-F08.1 | Counts, percentage, empty group | `GET /readiness` | 6, 8 |
| PM-F08.2 | Condition separate; traceable; timestamps | `AvailabilitySummaryComponent` | 6, 8 |
| PM-F08.3 | Period exposure, shortfall, separate categories | `GET /readiness/projection` | 6, 8 |
| PM-F08.4 | Contributors; count once | `ShortfallContributorsComponent` | 6, 8 |
| PM-F09.1 | Stated alternative; visible assumptions | `pm_cost_assumption_set` | 8 |
| PM-F09.2 | Difference; recorded where available; estimates | `pm.costs`, `CostBreakdownComponent` | 8 |
| PM-F09.3 | Adjust; negatives; shared once; missing inputs | Interval merge, versioned sets | 8 |
| PM-F10.1 | Alternative plan with four change types | `pm_plan_option` | 11 |
| PM-F10.2 | Same measures and assumptions | Overlay on PM-F06, F08, F09 | 11 |
| PM-F10.3 | Save; apply only through scheduling | `POST /plan-options/{id}/apply` | 11 |
| PM-F11.1 | Group, period, affected, assessed | `pm_comparison_group` | 11 |
| PM-F11.2 | Pattern, evidence, finding, follow-up | `pm_shared_finding`, `pm_group_followup` | 11 |
| PM-F12.1 | Confirmed and potential demand; supply | `GET /resources/demand` | 7, 11 |
| PM-F12.2 | Competing jobs; latest date; resolutions | `GET /resources/conflicts` | 7, 11 |
| PM-F12.3 | Allocations; changes flag jobs | `pm_part_allocation`, `pm_crew_allocation` | 7, 11 |
| PM-F13.1 | Preserve as issued; link; independent faults | `pm_prediction_review`, `pm_independent_fault` | 11 |
| PM-F13.2 | Warning outcomes and confirmation rate | `GET /reviews/warnings`, `/missed` | 11 |
| PM-F13.3 | Life results only with observed crossing | `GET /reviews/forecasts` | 11 |
| PM-F14.1 | Last contact, latest observation, affected | `GET /reporting-groups` | 11 |
| PM-F14.2 | Original and central times | `pm_local_record`, `TimePairComponent` | 11 |
| PM-F14.3 | Reassess; flag plans | `pm.reassess_component` | 11 |
| PM-F15.1 | Roles and scopes | `core_role_assignment`, `AccessScope` | 1, 8, 11 |
| PM-F15.2 | Same restriction on totals and history | Scope inside every query, leakage test | 1, 8, 11 |
| PM-F15.3 | Previous and new values, actor, time, reason | `core_audit_event`, `HistoryPageComponent` | 1, 8, 11 |

### 15.2 Other specification content

| Specification content | Covered in |
| --- | --- |
| Shared rules on condition and availability | 5.0, 5.1 |
| Shared rules on forecast and recommended date | 5.3 |
| Shared rules on alert urgency | 5.5 |
| Shared rules on recorded and estimated results | 3.4, 5.0, 5.9 |
| Equipment groups and representative applications | §5.18 catalogue, §6.5 journeys and the mapping below |
| Initial dataset cases | Section 10.2, test data |

#### Application coverage against the product page

The [published application examples](https://aimilabs.in/products/predictive-maintenance/) include equipment, operational contexts and a facility interface. The following acceptance evidence is required in the fictional demo.

| Reference example | Profiles and scenario | Evidence |
|---|---|---|
| Logistics fleet | L01, L02 · J1 | Distinguish pump wear and a healthy fan under load |
| T-90 and T-72 engines | L03 · LT-01 and LT-02 | Two histories and separate current assessments |
| BMP-2 transmission | L04 | Directional deviation, inspection and later service |
| Artillery barrel wear | L05 | Fictional inspection index and reset after replacement |
| High-altitude monitoring | L03 | Known context normalizes, unknown context stays unassessed |
| CNC monitoring | M01 · J2 | Spindle trend and service window |
| Precision equipment calibration | M03 | Reference, before/after deviation and recorded check |
| Quality-critical machinery | M04, supported by M02 and M05 | Traceable quality sample, disposition and line status |
| DPSU facility example | M01–M05 · local import | Three authorized fictional files, retry, unit error and site mismatch |
| Su-30MKI engine | A03 | Engine condition, evidence, work and new service epoch |
| Tejas avionics | A04 · J3 | Self-test evidence and technician check |
| Rotorcraft transmission | A05 | Trend, alert, inspection and verification |
| Aviation mission-system readiness | A04, A01 and A02 shown separately | Aircraft denominator excludes ground units |
| Main propulsion | N03 · J4 | Count the surface vessel once with N01 |
| Gas turbine | N04 | Thermal-index pattern and independent recovery |
| Auxiliary machinery | N01 and N02 | Circulation pump and generator on separate vessels |
| Combat-system availability | N05 | Separate subsystem log and unknown state on stale evidence |

### 15.3 Demo requirements

| Requirement | Main implementation | Tests | Phase |
| --- | --- | --- | --- |
| DR-01 | Local processes, `aimi demo start`, no sample data in the frontend | "Real data" and "No network" rows in 10.2 | 0–12 |
| DR-02 | `aimi.feed`, `core_feed`, `FeedControlComponent` | DR-02.T1 to T5 | 3, 7 |
| DR-03 | `core_change_event`, `GET /api/v1/pm/updates`, §8.4 | DR-03.T1 | 3–11 |
| DR-04 | Three estimators, profile eligibility and shared calibration | DR-04.T1–T15, AT-14 | 5, 9, 10, 12 |
| DR-05 | Four guided journeys and supplementary land fixture | DR-05.T1/T2, AT-15 and AT-16 | 8–12 |
| DR-06 | Sections 4, 11 and 13.2 | "Access" row in 10.2 | 1, 12 |
| DR-07 | Section 14 | Review | 0 |
| DR-08 | Section 12.2 | Phase exits | 0–12 |
| DR-09 | Section 10 | Round reports | 1–12 |
| DR-10 | `data_origin` columns, `SyntheticBannerComponent` | DR-10.T1 | 0–12 |

### 15.4 Change register and new acceptance matrix

All PM and DR identifiers above map one-to-one from V2 to V3. PM acceptance IDs remain beside each feature in §5. The following extension requirements map to tests with the same number prefixed AT. Each row states the previous risk, implementation and expected result. Keep evidence by run, fixture checksum, build, method and reviewer.

| ID | V2 gap and affected scope | V3 implementation | Acceptance test and phase |
|---|---|---|---|
| V3-01 | Descending slopes invert time and empty bounds evade checks, F03/F06 | §§5.3, 7.7 normalize direction, enforce bounds and completion | AT-01 P4/P7 run every worked and boundary case and reject impossible times |
| V3-02 | Fixed scenario and silent-channel count, F01/DR-02 | §§5.16, 5.18 parameterized engine and gap ledger | AT-02 P3/P9 run all S01–S14, require 118+2, reject overlapping writers and replay identical digests |
| V3-03 | Limited profile coverage | §5.18 profile catalogue and §7.7 migration | AT-03 P9 pass five cases for each of 20 profiles, reject invalid units and class mismatches |
| V3-04 | A short story cannot establish a long horizon, F03 | §5.18 deterministic operating-hour progression | AT-04 P9 replay five horizons at three speeds, compare digests and report misses separately |
| V3-05 | Incomplete features and ambiguous model pass, DR-04/F13 | §§5.17, 10.6 split gates, censoring, metrics | AT-05 P5/P12 test 19–72 boundaries, metric examples, missing model and rejected activation. Block full pass on failure |
| V3-06 | Manual-only journey, DR-05 | §5.19 checkpointed actor workflow | AT-06 P10 run all three scripts twice each within ±20% excluding manual pauses. Stop on revoked actor and resume without duplicate action |
| V3-07 | No reproducible export, F08/F09/F15 | §5.20 scoped offline snapshots | AT-07 P10 verify all thirteen kinds in both formats including empty sets, CSV escaping, checksum and revoked scope |
| V3-08 | Lost acknowledgements and reset races, DR-02/F14 | §§5.16, 7.7, 10.7 run token, ledger and service epochs | AT-08 P3/P12 inject every failure point. Verify committed counts, stale rejection and unchanged historical actions |
| V3-09 | Phase gates referenced later pages and allocations, DR-08/F12 | §12 moves reservations before story and browser integration to P8 | AT-09 P12 inspect each earlier gate against delivered routes. No forward prerequisite |
| V3-10 | Concurrent writes and uncertain status, F06–08 | §§5.6–5.8 capacity and recorded status | AT-10 P8 two users race for one kit. Exactly one confirmed reservation, no double downtime, unknown never counted available |
| V3-11 | New endpoints need explicit scope, F15/DR-10 | §§5.21, 8.5 contract and session handling | AT-11 P10/P12 run route matrix, verify synthetic headers on files and metadata on errors |
| V3-12 | Unmeasured laptop behavior | §10.7 timing, recovery and regression | AT-12 P12 record all budgets offline on the same build and compare against thresholds |
| V3-13 | Missing equipment and ambiguous parent counts | §§5.18, 6.5 and 15.2 catalogue and parent bindings | AT-13 P2/P9/P11 check JSON against 20 profiles, 40 mode mappings, five fixture counts, contexts, quality and file cases |
| V3-14 | Pump-only model | §§5.17 and 10.8 shared feature layout and per-profile qualification | AT-14 P5/P9/P12 verify 42 features, one artifact, one radius and 20 eligibility rows. Block one profile in a negative test and verify the others keep their approved status. |
| V3-15 | Unsupported warning order and attribution | §§5.17.5 and 6.2 evidence timeline | AT-15 P6/P8 test both alert orders, one alert, no claimed early temperature rise and preserved recommendation versions |
| V3-16 | One presenter journey | §6.5 four journeys | AT-16 P9/P10/P12 test both paths, technician outcomes, exact denominators and scoped summary exports |
| V3-17 | Administrator unable to read model metadata | §§4.3 and 8.2 separate grants | AT-17 P1/P5/P11 test admin-only activation, reviewer denial, no asset access and scoped reset |
| V3-18 | API and delivery inconsistencies | §§3.1, 3.5, 5.21 and 12.2 | AT-18 P3/P10/P12 check canonical PM paths, ISO instants, planned dependencies, legacy seed upgrade and all relevant release evidence |

**ML revision traceability.** DR-04 retains T1–T8. T9–T10 cover training eligibility and hybrid alerts (F01–F05). T11 covers single-regressor calibration (F03). T12–T14 cover trusted persistence, explanation replay, method choice and recovery (F02–F04, F07, DR-02). T15 covers tracking and exports (F13, V3-07). P12 repeats the complete suite. Reject a rehearsal presented as model evidence.

### 15.5 Implementation readiness checklist

**Document checks completed.** The V3.2 catalogue, example calculations and embedded SQL were checked independently of the future application. The schema checks used SQLite 3.49.1 in memory, below the minimum version specified for the application. Fresh and V2-upgrade cases created 81 strict application tables, 42 explicit indexes and 43 triggers. Both passed integrity and foreign-key checks. The catalogue check resolved all 20 synthetic profiles and 40 diagnostic mappings against the schema, and checked the 41 signal definitions and five fixture counts. Recheck the selected build on the target laptop during P0. The fixture counts and forecast examples are reproducible design checks. No trained accuracy, performance result or presenter approval has been claimed.

| Evidence still required | Owner | Completion record |
|---|---|---|
| Locked offline environment, clean installation and upgrades | Backend lead | Build and schema report |
| 15 features, 46 requirement rows, 26 PM acceptance criteria, 10 DR rows and 18 extension tests | QA lead | Test run with defect log |
| All 20 profile revisions, five fixture counts and equipment examples | Maintenance reviewer | Signed catalogue digest and evidence matrix |
| Three estimators, one radius, all fifteen DR-04 checks and five duration reports | ML lead | Locked evaluation, profile-specific metrics and actual activation decisions |
| Both warning orders, inspection and correction, four journeys, reset and repeat | Presenter | Independent rehearsal record |
| Scoped permissions, offline reports, failure handling and laptop budgets | QA lead | Access, recovery, export and timing logs |
| Declared release type, known limitations and reviewer decision | Product owner | Dated sign-off under §10.6 |

**Release decision.** Begin P0. Record each implementation check as pending until evidence exists. A formula-only rehearsal must retain that label. Claim the full demonstration only after all required model, journey and application checks pass.
