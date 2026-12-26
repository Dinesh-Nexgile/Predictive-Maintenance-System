# Cross-route regression checks

This guide accompanies [the route matrix](../backend/tests/test_route_matrix.py) and the service-level tests for PM-F15, AT-11 and AT-17. It targets the v3.2 contract in [backend/openapi.json](../backend/openapi.json). Use a disposable test database. The tests seed local credentials and generate synthetic cases under pytest temporary directories. No running service or live database is required.

## Run the checks

In the project environment, from the repository root, run the following commands.

```text
python -m pytest backend/tests/test_route_matrix.py -q --tb=short --junitxml=.artifacts/route-matrix.xml
python -m pytest backend/tests -q --tb=short --junitxml=.artifacts/backend.xml
```

The focused suite compares the running app's OpenAPI operations with an independent list of expected methods, paths, roles and version headers. It also compares the resource allowlists. At this revision 93 paths contain 112 distinct method/path operations. Expansion of 14 master, four planning and five resource variants yields 172 cases, including 99 write operations. Adding an operation, changing a path or adding a resource without a registration fails pytest. Extend the expectations from the reviewed requirements and identify a positive workflow before rerunning.

All protected cases exercise anonymous, expired and revoked sessions. The seven seeded role identities make real HTTP requests through the ASGI application. The checks distinguish denial before payload handling from an authenticated validation error. For object probes the allowed principal may receive a missing-object or missing-run response. Ordinary work commands include CSRF, idempotency and applicable If-Match headers. Login, password change and logout have separate session semantics. Administrative reset uses a well-formed nonexistent run and no confirmation on this pass.

## Verification map

| Area | Executable evidence | Expected observation |
| --- | --- | --- |
| Permission boundaries and changed grants | [Route matrix](../backend/tests/test_route_matrix.py), [identity](../backend/tests/test_identity.py) | A mixed-role reviewer can read both groups and plan in only one. Revocation blocks replay even after sign-in. Filtered totals and cursor pages exclude the sentinel. |
| Transport and transaction boundaries | [Contract](../backend/tests/test_contract.py), [platform regressions](../backend/tests/test_platform_regressions.py), [database constraints](../backend/tests/test_db_maintenance.py) | Synthetic errors and origin headers, offset-aware instants, canonical paths, version preconditions, atomic replay and database rejection of external source labels. |
| Master, planning and supply variants | [Route matrix](../backend/tests/test_route_matrix.py), [equipment](../backend/tests/test_assets.py), [catalogue](../backend/tests/test_catalogue.py) | Each of the 23 variants is created, edited and read. Concurrent identical creates produce one stored receipt. Edits race different keys against one version. Changed input under the winning key is rejected. |
| Decisions, work and corrections | [Alerts](../backend/tests/test_alerts.py), [jobs](../backend/tests/test_jobs.py), [route matrix](../backend/tests/test_route_matrix.py) | Only the assigned technician can submit a finding. The action decision, completion, correction and outcome are auditable. |
| Bookings, what-if dates and supply | [Scheduling](../backend/tests/test_scheduling.py), [demand](../backend/tests/test_demand.py), [options](../backend/tests/test_options.py), [June fixture](../backend/tests/test_options_june.py) | One reservation wins the last part. Outside conflicts remain generic. A stale projection cannot apply. A failed second booking rolls back the first. A reviewer can see both dates, actor and reason. |
| Operational reports and model metadata | [Report tests](../backend/tests/test_reports.py), [report sources](../backend/tests/test_report_sources.py), [model serving](../backend/tests/test_model_serving.py) | File bytes, embedded synthetic labels, headers, checksums, owner, current scope and archive access are checked. Administrative model rights do not grant fleet or report rights. Failed qualification blocks activation. |
| Run control, reset and consent | [Simulator API](../backend/tests/test_simulator_api.py), [playback](../backend/tests/test_playback.py), [feed transport](../backend/tests/test_feed_transport.py) | Administrator reset is distinct from operational control. Stale run IDs and revoked actor sessions cannot authorize commands. Reconnect and lost acknowledgements preserve prior effects. |
| Shared findings and local imports | [Insights](../backend/tests/test_insights.py) | Filtered comparisons, missed warnings, prior versions, offline provenance and delayed evidence preserve approved work. |

Positive workflow coverage and concurrency checks are distributed across these suites. A successful census alone establishes inventory coverage. It does not establish successful business execution, qualification, timing or replay of every command. Inspect the named service tests and use a separate run for any scenario requiring a particular trained bundle or browser session.

## Evidence and discrepancy handling

Keep the test XML with the build identifier, OpenAPI SHA-256, applicable fixture identifier and digest, run identifier where available, time, reviewer, expected observation and actual outcome. Link the exact pytest case and any sanitized output. A missing run is **not run**. An unavailable dependency is **blocked**. Record **failed** for observed deviations, even when an earlier run passed. Record **passed** only after the named check executes successfully.

For each failure, record steps, scope, severity, first observed response or state mismatch and correlation ID. Do not publish credentials, cookies or raw database snapshots. Repeat the test in isolation, add or retain a regression case and run the affected workflow. Ask a separate reviewer to reproduce the check against the same build, recording the result independently. Preserve the original failure alongside any corrected result.
