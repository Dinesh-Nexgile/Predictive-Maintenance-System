# Equipment, imports and condition

All examples refer to synthetic data under `/api/v1/pm`. Sign in to the local API first.
For every POST and PATCH send the session's `X-CSRF-Token` and one `Idempotency-Key` per
logical command. Reusing a key with a changed payload returns 409. The client should
display field-specific problems and keep unsaved input. The browser must never receive
the feed service credentials.

## Find an asset

A user with `pm.asset.read` can list `GET /assets` and open `GET /assets/{id}`.
Use `tag` for literal substring search, `group`, `site` and `equipment_type` for
codes or IDs, `parent` for the tag or ID, and `component` for an ID or part of a name.
`profile`, `domain`, `revision` and `method` apply to the **same component**.
A method requires an actual model result. Use `limit` from 1 through 200, then pass
the returned `next_cursor` as `cursor` while keeping the filters unchanged.
The total counts distinct accessible assets, and group, site and equipment options
are restricted to the user's scope. Unknown and hidden objects both return 404.

Open `GET /components/{id}/history` for the last 24 synthetic hours. Optional
`from` and `to` accept ISO timestamps with an explicit offset. Both bounds are inclusive.
Each series keeps its native unit, observation and independent receipt timestamps, measured
context and matching profile range. A missing interval starts with a null marker.
An unsupported reading has no range and retains its raw value. Alerts and completed
inspections and repairs appear on the same time axis. Each series with more than 5,000
samples uses up to 1,666 equal-duration buckets retaining minimum, maximum and last values
in timestamp order. One sample satisfying multiple roles appears once. Gaps are identified
before reduction.

## Manage equipment

A platform administrator with `pm.master.manage` uses `GET /master/{resource}`.
The response includes editable field names, wire types, required flags, choices, reference
resources, row versions and freeze flags. Administrators cannot query observations or
operational history through this interface. Create records in this order as needed.

1. Create `sites`, `fleets`, `equipment_types`, `groups`, `component_types`,
   `signal_types` and `conditions`. A site uses an IANA timezone.
2. Link a `reporting_groups` row to its site. Each row in `assets` requires one asset
   group, the correct site and reporting group, equipment type, class and importance.
3. Use `components` to link assets and component types. Use `signals` to assign
   signal types and issue groups. Integer flags use 0 or 1.
4. Configure `rules` for signal type, asset class or both. Define `expected_bands`
   with increasing limits, then `thresholds` for the same component type, signal type,
   condition and version. A directional threshold must lie strictly outside its band.

POST a body such as `{"values":{"code":"DEPOT","name":"Depot","timezone":"Asia/Kolkata"}}`
to `/master/sites`. The 201 response includes the new ID and an ETag. PATCH the
same endpoint with `{"id":"<id>","values":{"name":"Main depot"}}` and an
`If-Match` header containing the quoted current version. A stale version fails with
409. Refresh before applying any changes. In-use and published configuration is
protected. Publish a new catalogue revision for a frozen profile. Existing runs
continue to use their pinned revision. A fixture's parent and channel bindings are frozen for its run. Add separate master equipment for configuration work. Adding an extra component to a bound parent is rejected. Creating or editing an asset, component or signal refreshes the corresponding equipment views for users with access. A move between scopes also refreshes the former scope without sending it the new destination.

## Submit observations

A planner or ingest service with `pm.reading.ingest` may send `POST /readings`
as UTF-8 JSON or CSV. The maximum is 5 MiB and 5,000 rows. Do not send archives.
JSON context is compared by field content, independent of object key order. Numbers and Boolean flags are distinct, including inside lists. A changed context at the same signal and observation time is a conflict for review. The following JSON example uses a private fixture with the appropriate signal ID and unit.

```json
{
  "rows": [
    {
      "component_signal_id": "<id>",
      "observed_at": "2026-06-01T08:00:00+05:30",
      "value": 1.5,
      "unit": "mm/s",
      "usage_reading": 54,
      "context": {"state":"steady","environment":"standard","load":"low","epoch":1}
    }
  ]
}
```

For CSV set `Content-Type` to `text/csv`. Include the header
`component_signal_id,observed_at,value,unit`. Optional columns are
`usage_reading`, `operating_condition_id` and `context`. Quote JSON context as
a CSV field and double internal quotes. The server assigns receipt time.

Review `import_id`, `accepted_count`, `rejected_count`, `duplicates` and
`problems`. Problem rows are numbered from 1 after the header. An identical
signal/time/value/context/usage retry is skipped. Different content for the
same key is flagged for review and never overwrites a sample. Unknown or hidden
signals, incompatible units, invalid quantities and observations more than five
synthetic minutes ahead cannot be published. Late rows retain observation time and
epoch. Malformed document structure fails the entire submission. Invalid individual
rows are quarantined with the import while valid rows proceed.

Send `POST /assets/{id}/availability` with `pm.availability.record` and a body
such as `{"observed_at":"2026-06-01T08:00:00+05:30","status":"known_available"}`.
Statuses are `known_available`, `known_unavailable` and `unknown`, with an optional
`note`. The most recent effective record persists until superseded, regardless
of condition or elapsed time.

Only the feed service uses reserved requests with `run_id`, `expected_version`,
`seq`, `token` and, for readings, `digest` and `gaps`. The interval includes
its start and excludes its end. The ledger verifies the complete set of slots.
The private payload has no operational effect before acknowledgement. Ordinary
writes wait until the reservation is complete. Import metadata, published facts,
change notices and worker tasks share the caller's transaction.

## Interpret a result

A signal-specific class rule takes priority over a signal-only rule, then a class
rule, then 120 synthetic minutes. The exact limit is current. A missing,
stale or unsupported required channel makes coverage incomplete. A stopped
slot counts as reported and contributes zero operating usage. Unknown contexts
are withheld from assessment. Directional threshold crossings are immediate.
Statistical and model detectors supply confirmed warnings separately.

Critical outranks Watch and Healthy. Required gaps prevent a Healthy result.
A worse prior adverse assessment can remain visible as last known with its
evidence age during gaps. A new service epoch clears that carry-forward.
The driver is the worst component, then greatest deviation, then stable ID.
Condition never updates availability.

Run `aimi rebuild-projections --check` against the local instance to detect drift.
The check compares evidence and projections without writes. Rebuild without
`--check` to repair the projection and append only changed assessments.

## Verification

Run `python -m pytest backend/tests/test_assets.py backend/tests/test_condition.py`.
The tests use synthetic accounts and temporary SQLite files. Coverage includes
two-group access, pagination, profile pinning, master references, concurrent
commands, JSON and CSV boundaries, reserved publication, evidence timestamps,
dense and sparse channels, alert placement, stale adverse state, epoch changes,
recorded availability and projection repair. Hypothesis checks freshness and
driver order. Live anomaly confirmation and clearance remain P4 integration checks.

## Demo inference mode

In Equipment simulation or Supervised playback, pause the run and choose
**Synthetic fallback** or **Trained models**. The switch reassesses the current equipment
readings without resetting the simulation. The choice carries across dataset resets.

- **Synthetic fallback** uses statistical detection and trend forecasts on the simulated readings.
- **Trained models** uses the active, verified release for each equipment profile and
  revision. Decision evidence identifies the model version. If a model is unavailable
  or the readings do not support a forecast, the corresponding result is unavailable.
  Directly observed limit crossings remain visible, and scheduling still considers the
  earlier independent boundary.

Both modes use the selected synthetic simulation dataset. Earlier assessments retain their original source.
