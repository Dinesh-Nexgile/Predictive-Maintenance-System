# Platform operation and extension points

## HTTP boundary

The service binds IPv4 loopback only, ignores proxy forwarding headers and validates the host. Angular assets and all data routes use the same origin. A fresh nonce permits Angular's local styles. Embedded scripts, third-party origins and external fonts are excluded. Responses use `Cache-Control: no-store`, `X-Correlation-ID` and `X-Data-Origin: synthetic`. Use the response correlation ID when recording a defect.

`GET /health` reports the connected database, version, worker and feed status, oldest queue wait, failed task count, synthetic time and the statistical fallback. `GET /api/v1/openapi.json` exposes the typed [checked contract](../backend/openapi.json). The UI handles deep links. An unknown API path returns a problem response. Platform endpoints use `/api/v1` and operational endpoints use `/api/v1/pm`.

| Contract | How to use it |
|---|---|
| Session | Send the HttpOnly same-site cookie and the in-memory X-CSRF-Token on authenticated mutations. Credentials and cookies stay out of log messages. |
| Body | Use strict JSON up to 1 MiB including streamed input. The [reading import](equipment.md) alone also accepts UTF-8 CSV and permits up to 5 MiB and 5,000 rows. Archives and unsupported formats are rejected. |
| Time | Supply an offset or Z. `2026-06-01T06:00:00+05:30` returns `2026-06-01T00:30:00.000Z`. Store integer UTC milliseconds. Keep local dates in YYYY-MM-DD form. Retain observations separately from receipts. Sessions, leases and ordinary retention use the real clock. |
| Values | Use integer minutes and minor currency units. Retain units, source basis and origin. An absent cost remains null. A measured zero remains zero. |
| Lists | Request 1–200 items, default 50. Keep filters and send the returned cursor for the next page. Users sort by unique case-insensitive username. Audit and scoped history sort by descending sequence. Scope applies before totals. |
| Writes | Supply the quoted ETag in If-Match for mutable records. Role changes use the user's version. A 409 conflict requires review. Reapply only after checking the current record. |
| Replay | Pass an Idempotency-Key for PM commands and optionally for administration. Never reuse it for a changed operation. Authorize under the write lock before calling `core.commands.execute`. The namespace binds user, method, resource path, run or bootstrap, and client key. The hash also covers query, body and original versions. Identical retries can return the original reply after the version advances. A different run is rejected. Only the permanent batch or action ledger may extend replay beyond 24 hours. |
| Errors | `application/problem+json` includes type, status, code, title, field errors, origin and correlation ID. A missing or hidden record is 404. A revoked session is 401. Access or CSRF failures are 403. Check Retry-After on a 429. Database contention returns a bounded 503. Internal exception details stay private. |

For JSON writes use UTF-8 with unique field names, finite numbers and valid Unicode. Send only one Origin, Content-Type, If-Match and Idempotency-Key value when applicable. The size and media type checks precede parsing. Protected routes authenticate before field validation. An accepted replay preserves both the status and response, including 201 and 202. Run commands use a hyphenated UUID. Times must remain representable in UTC after offset conversion.

## Background work

Queue tasks with `enqueue` inside the producer's existing write. A current run ID is mandatory once initialized. Use a stable dedupe key and increment the input revision when work changes. A queued successor coalesces to the latest version. Duplicate active inputs reuse the current work ID.

Treat task input as read-only. A handler that changes the input cannot publish its result. Invalid input envelopes become failed tasks, and a missing lease deadline makes a running task eligible for recovery. Reassessment status follows the latest completed input revision. An older failure still appears in task diagnostics but cannot hide a newer success.

Register a `Handler(version, compute, publish)` once per task kind in the worker composition root. Version reads the current revision under lock. Compute runs outside the lock. Publish receives the active SQLAlchemy connection and must write the effects, checkpoint, history, projection and notifications together with task success. Never commit inside a handler. Assessment, playback and report logic belong to their downstream issues.

Claims expire after 60 real seconds. The nonce, run ID, attempt, version and deadline fence competing workers. A failed publish rolls back. The first two failures allow retries after one and two seconds. The third ends in failure. `assessment_status` supplies a failure marker without changing the previous reading. An expired task can be claimed again after restart. Scoped change and ordinary reply records expire after 24 hours. Permanent event ledgers are untouched.

Services expose a heartbeat with a 15-second freshness window. The paused client checks the API over HTTP and does not open SQLite. A missing feed leaves the remaining services available. Stop and restart from the same directory to recover a stopped service. Rotating API and worker logs are local JSON lines, limited to 2 MB plus four prior files each. Keep logs private. No request bodies, measurement values, authorization secrets or finding text belong in them.

## Startup and recovery

The launcher discards leftover heartbeat files before starting services. A V3 database that already has a feed but no run is backed up first. The launcher creates a paused legacy run from the last confirmed checkpoint and keeps an unconfirmed interval in the migration manifest for review. That transition and the role and settings refresh commit together. Existing users retain their accounts. If such a database has no administrator, stop the demo and run `aimi create-admin <username> --home <directory>` locally. Keep the password private.

A single maintenance lock serializes launch, stop, restore and migration. A previously occupied port aborts before seeding. The supervisor records child identity and a per-launch stop signal, verifies database version, worker, paused feed and the actual shell, then prints the loopback URL. A partial launch drains or terminates only the owned processes. A second start cannot overwrite a live instance.

A fresh home receives random local credentials, the [June fixture and warm-up history](fixtures.md), and a paused run. The launcher backs up a recognized platform-only checkpoint before populating the fixture. Existing operational runs resume from their own checkpoints. The [HTTP feed](simulation.md) waits for authorization and a running clock. Keep model training out of startup.
