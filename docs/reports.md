# Scoped reports

## Create and download a report

Sign in with a maintenance role. **Export a report** opens a dialog on each of these pages. Each page offers its own report kinds. An administrator with only model or platform access cannot create, check or download PM reports.

| Page | Choices |
| --- | --- |
| Equipment | Equipment health, sensor readings and gaps, warning history, remaining useful life, recommendations and decisions, model evaluation |
| Readiness | Schedule and resources, completed work and checks, readiness and projections, journey summary |
| Cost impact | Observed downtime, estimated savings |
| Decision history | Scoped decision history |

Choose a kind and PDF or CSV. Use the checkboxes to select one or more permitted groups. Set the period and cutoff in site time, Asia/Kolkata. The default is the 24 hours ending at the current synthetic clock. Readiness accepts at most 366 site-local days. Refresh groups and clock to check for changes. Review your dates before submitting. The page's other filters stay intact.

Choose **Create report**. The frozen selection stays visible while the worker renders the report. You can change the form without changing a queued job. When ready, choose **Download PDF** or **Download CSV**. The browser checks the response type, synthetic origin, size and SHA-256 before saving. Choose **Create matching PDF** or **Create matching CSV** for the other format with the original evidence, even if the underlying data has changed.

Use Tab and Shift+Tab to move between controls, arrows to select options and Enter to activate controls. **Close** or **Escape** returns to the page. Reopen the dialog to review the current selection and report status. **Dismiss and stop checking** clears the report from the dialog. The queued server job can still finish. If a connection fails, check the last successful time and use **Check again** or **Retry groups**. If rendering fails, submit a fresh request. Sign-out, reset and access loss invalidate the local selection. No report data is saved in browser storage.

## How to read the result

Every file carries the synthetic demonstration label, schema version, run ID, group IDs, period, as-of boundary, generation time and totals. Timestamps in the file are UTC with the site zone supplied for equipment records. Real timestamps distinguish generation, registration and audit events from synthetic time. Rows sort by event time then ID. The label **Not available** represents an absent scalar. Nested evidence preserves JSON nulls. A labeled zero-count result means no rows met the selection. CSV repeats metadata and totals for each detail. Count the detail rows once and read the totals once. The leading apostrophe on spreadsheet formulas protects text cells. Numeric negatives retain their sign.

| Kind | Interpretation |
| --- | --- |
| health | Current at the cutoff. Each installed component carries parent condition, driver, assessment basis, freshness and availability. Condition totals count each asset once. |
| sensors | Observation times in the period with receipt by cutoff. Delayed corrections become effective on receipt. Known missing slots carry a reason and no invented measurement. |
| anomalies | Separate episode changes, including original detection and subsequent confirmation. Onset can predate detection. |
| rul | Issuance versions in the period, usage unit, remaining range, conservative dates, selected method, evidence, model version or fallback cause, uncertainty and assumptions. |
| recommendations | Issued versions with options, evidence and decisions recorded by cutoff. |
| schedule | One row per booking revision in the period. Compare old and new windows, candidate, shared stop, resources, exceptions and reason. |
| completion | Latest visible completion or correction per job, recorded in the period. Includes actual interval, finding, verification evidence, reviews and applicable checks. |
| readiness | Current availability and condition denominators at the cutoff, day projections, minimums and contributors. A04 and N05 subsystem evidence stays separate from parent availability. M03 and M04 checks cite the completion. |
| downtime | Observed completion intervals clipped to the period. Merge overlaps per parent before counting minutes. The end instant is excluded. |
| savings | Independently saved comparisons created in the period. Compare like periods and parents using the saved assumption version and currency. Amounts use minor units. Missing inputs remain partial. Avoid adding alternatives together. |
| model | One row per profile, including pending or blocked versions. Registered metrics, exclusions, calibration, shared and profile gates are aggregate evidence. A verified local evaluation supplies the separate stress cohort. No equipment identities appear. |
| history | Authorized audit entries in the period, actor, role, reason, original and updated values, synthetic time and real recording time. |
| summary | Per-group health, open alerts and active bookings at cutoff, new alerts, bookings, outcomes, distinct downtime and recorded charges in the period. Each shared charge counts once. |

## Local API

All three routes require a signed-in requester with `pm.asset.read` for every selected group. History additionally requires `pm.history.read` for every group. Requests use the same-origin session and PM CSRF protections.

- **POST /api/v1/pm/reports** requires `Idempotency-Key`, `X-CSRF-Token` and a JSON object containing `kind`, `format` (`pdf` or `csv`), `scope_ids` (distinct group IDs), `from_at`, `to_at`, `as_of`. Use offset-qualified instants with start ≤ end ≤ cutoff ≤ synthetic time. The optional `source_report_id` pairs only the alternate format with identical selection, requester and run. A 202 response identifies the frozen report.
- **GET /api/v1/pm/reports/{id}** returns queued, ready or failed. Ready includes the SHA-256 hex digest and byte count. A failed render exposes a safe category.
- **GET /api/v1/pm/reports/{id}/file** returns an attachment with MIME type, length, `X-Data-Origin`, `Content-Digest` and `X-Content-SHA256`. An unfinished file returns 409. Both GETs support `?archive=<archive identifier>` for sealed ready files. Use the backup basename without .db. The current live permissions and requester remain binding.

## Reproduce the checks

Run from the repository root with the QA environment active. Set `PYTHONPATH` to `backend`. The reconciliation command needs a stopped, locally evaluated fixture with its sealed model reports and locked cohort files. It creates a temporary copy. Run the browser checks from `frontend` against the isolated QA service with its worker and test credentials configured.

```text
python -m pytest backend/tests/test_reports.py backend/tests/test_report_sources.py
python -m backend.tests.report_reconciliation .artifacts/w3/verify-model --seed 731904 --seed 731905
python -m backend.tests.report_reconciliation .artifacts/w3/verify-model --benchmark
npx ng test --watch=false --include src/app/pm/reports.spec.ts
npx playwright test e2e/reports.spec.ts
```

The benchmark times each renderer independently for 20 attempts with 1,000 sensor rows. Queue latency and end-to-end delivery need separate measurement on the target machine.


## Local verification record

The December 26, 2026 isolated QA run used on-disk copies of the synthetic fixture and exercised the real command handlers and worker. The backend tests checked requester isolation, mixed and revoked grants, anonymous and metadata-only access, queued conflicts, command replay and races, archive retrieval, sanitized failures and ready-row immutability. They also reopened paired outputs and exercised all 13 kinds in both formats, with and without data.

Domain checks compared the exported evidence with M03 calibration, M04 quality disposition, A04 and N05 self-tests, site import corrections, prediction reviews, booking resources and shared charges. Two overlapping jobs totalling four hours yielded three distinct hours and one shared charge. Clipping the first half hour yielded 150 minutes.

The reconciliation command verified 20 profiles from seed 731904 and 20 from 731905 against their respective locked evaluation reports. Each PDF contained 206 pages. The check reopened both formats, compared counts, scores, denominators, qualification and gate evidence per profile, and checked the separate stress data.

The following measurements used Windows 11, Intel Core i3-1115G4 with four logical processors, 22,404,558,848 free disk bytes, Python 3.14.11 and ReportLab 5.2.0. The dataset comprised 1,000 June sensor rows from the prepared local evaluation fixture. Other QA processes were running.

| Renderer | Attempts | p95 seconds | Maximum seconds |
| --- | ---: | ---: | ---: |
| PDF | 20 | 9.718 | 10.011 |
| CSV | 20 | 0.342 | 0.352 |

The initial PDF layout took about 24 seconds per attempt. Grouping readings and batching PDF text commands reduced the observed p95 below ten seconds. These results cover local rendering only. They cannot establish end-to-end performance on release hardware.


The focused suite passed 13 cases in a single run. Follow-up checks for a later completion correction, the separate warning and confirmation events, and a missing sensor slot passed in two targeted cases. Both affected download and archive cases passed again after enabling 64 KiB response chunks. The two files now contain 14 test cases including parameterized fixture variants.

The PDF uses the bundled Vera fonts. If a label contains a character outside the embedded font repertoire, the renderer prints its escaped Unicode code point. CSV retains the original UTF-8 text.

## December 26 follow-up

The report suite now passes 15 tests on temporary SQLite databases using Python 3.14.11. A new test revoked the planner's group while a sealed file was being checked. The download returned 403 after rechecking the live grant. The sensor PDF renderer now uses version 2. Match each channel and batch reference to the source keys at the end of the document. These preserve the full group, asset, component, channel, zone and import identifiers. The earlier rendering measurements above describe version 1. Use the [laptop benchmark](benchmark.md) for end-to-end measurements.

The two-seed reconciliation command now checks the outcome file digest, dataset, evaluation lock, calibration and parent membership. It independently checks gate arithmetic, recalculates profile, driver, duration and stress summaries from the raw outcomes, and compares both files with the registered evaluation. The comparison of recalculated floating-point results permits an absolute difference of 10⁻⁹ for accumulation order. The serialized evidence must match the locked values.

| Seed | Test / stress parents | Paired forecasts | Profiles in CSV / PDF | Qualified profiles |
| --- | ---: | ---: | ---: | --- |
| 731904 | 1,600 / 800 | 858 | 20 / 20 | L02, M01, M04 |
| 731905 | 1,600 / 800 | 859 | 20 / 20 | A02, L02, M03 |

Both local checks passed. Each PDF had 206 pages. The campaigns remain separate. Their results do not establish qualification for the other profiles or prove a full trained demonstration.
