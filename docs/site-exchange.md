# Delayed site records · V3.2

The local exchange uses invented data. DPSU-A, DPSU-B and DPSU-C illustrate the HAL, BEL and BEML examples in the specification. They imply no external connection, partnership or compatibility with any vendor or site software.

## Factory exercise

Prepare a fresh, isolated `factory` fixture with the [operator procedure](operator.md). The planner opens **Continuity**. Select the matching reporting group, choose **Import site file**, then check the displayed SHA-256 against [checksums.json](../fixtures/exchange/checksums.json). Submit the original file before its correction. Do this on a separate run from the primary factory story. A reviewer can see freshness and coverage. Only an authorized ingest user can upload or retrieve a receipt.

| Site and reporting group | Example and assigned equipment | Linked correction |
| --- | --- | --- |
| DPSU-A · FACTORY-aaa24b48 | [M-01, M-02](../fixtures/exchange/DPSU-A.json) · V in mm/s, I in A | [A](../fixtures/exchange/DPSU-A-correction.json) |
| DPSU-B · FACTORY-086ed48a | [M-03, M-04](../fixtures/exchange/DPSU-B.json) · D and Q indexes | [B](../fixtures/exchange/DPSU-B-correction.json) |
| DPSU-C · FACTORY-3b520288 | [M-05](../fixtures/exchange/DPSU-C.json) · P in kPa | [C](../fixtures/exchange/DPSU-C-correction.json) |

Record the import ID, accepted and rejected counts, changed alerts, approved booking intervals and any review causes. Identical bytes return the same receipt. Use **Look up a previous import** to retrieve it. A new envelope with an already accepted identical reference counts it as a duplicate. Reusing a reference with different evidence requires a correction. Submit the matching correction with a new reference and a `supersedes` value naming the latest accepted record. Preserve earlier evidence and compare timestamps. Never edit the originals to agree with a rejected row.

Verify the package without rewriting the expected checksums.

The [26 December exchange record](evidence/exchange.json) links the five synthetic parents, file digests, correction chains, run and actual timestamps to the automated test. The isolated run omits warm-up history. Compare with [the equipment matrix](wave-4-5.md#recorded-replays) as a separate P11 check.

```powershell
Get-ChildItem fixtures\exchange\DPSU-*.json | Get-FileHash -Algorithm SHA256
.\.venv\Scripts\python.exe -m pytest backend/tests/test_insights.py -k "exchange or f14"
```

## File contract

The [OpenAPI contract](../backend/openapi.json) defines `SiteFile` and `SiteEffect`. Submit UTF-8 JSON with unique keys, no BOM, at most 1 MiB, a simple .json filename, `version` 1, `site`, `reporting_group` and 1–1,000 `records`. Each record needs `kind`, a unique site-prefixed `external_ref`, `asset_tag` and `component_code`. Use explicit ISO offsets. Do not include credentials, personal data or sensor epochs.

* A `reading` needs `observed_at`, `channel`, the exact `unit` and finite numeric `value`. Supply the original operating `context` and nonnegative `usage_reading` when available. An unsupported context can leave a reading unassessed.
* A `warning` or `finding` needs `occurred_at` and `body`. An optional `issue_group` helps link an existing issue. A local finding cannot complete a maintenance job.
* A correction keeps the same site, parent, component, kind, time, signal and issue group. A superseded reference cannot start a second branch. Original and current versions remain visible through the audit trail.
* `POST /api/v1/pm/site-imports` uses the unmodified JSON bytes, `Content-Type: application/json`, `X-File-Name`, `X-File-SHA256`, session, CSRF and idempotency headers. Use the original key on an uncertain retry. Read the scoped result at `GET /api/v1/pm/site-imports/{id}`. A checksum mismatch rejects the file. A row error identifies its row and field without inventing a measurement. Check the counts even on HTTP 201.

## Delayed June evidence

In a separate June test, select FLEET-SOUTH. Record the last contact, most recent measurement, freshness limit, last known condition and coverage. Withhold that group's input while the synthetic clock advances beyond the limit. The isolated test `test_pm_f14_a1_late_site_warning_stale_reverse_order_and_finding` advances 24 hours, then delivers an earlier LV-11 reading, a warning and a finding. The latest observation must not move backwards. Central contact can advance even if the original evidence is too old to restore freshness. Compare **Occurred** and **Visible centrally**. Inspect the linked alert and any booking review. The separate approved-job test checks the unchanged decision snapshot and dates. Late evidence from an earlier service epoch must remain separate from post-repair verification.
