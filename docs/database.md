# Local database operations

These instructions apply to the offline V3.2 demonstration on the locked Windows build. Run the commands in PowerShell from the repository root with the project environment activated. The CLI defaults to `runtime/aimi.db`. Use a dedicated local directory for each isolated demonstration. Never put the database or archives on a share. Keep the directory private to the operator, as archives also contain the account and session tables.

## Install or upgrade

1. Close database tools and stop the demonstration with `aimi demo stop --home runtime`. The CLI takes the maintenance lock and checks the supervised processes before migrating.
2. Run `aimi migrate --home runtime`. Keep the resulting JSON with the test round. Compare the schema version, per-table counts, signature, integrity result and foreign-key results. When using the default startup path, a verified current installation reopens without rerunning DDL.
3. On a fresh file, expect 81 STRICT tables, 42 explicit indexes, 43 triggers and user version 3. On every file expect `integrity_check` to be `ok` and `foreign_key_check` to be empty.
4. If verification fails, leave the system stopped. Inspect the prior copy in a separate local directory. Do not delete sidecars, edit historical records or apply the SQL directly. A failed migration rolls back the transaction. A failed check on reopening the upgraded file reinstates the pre-upgrade copy before returning an error.

The migration directory contains the §7.3 platform, §7.4 maintenance and §7.7 demo SQL. Alembic loads revisions 2 and 3 under one `BEGIN IMMEDIATE`. The application reads and writes the native `user_version` marker. This avoids an extra application table. The SQLite online backup runs before altering any existing file.

| Input | Checks and expected changes |
|---|---|
| Empty | Install the platform and maintenance schema, generate the 16 pairs of immutable triggers, then install revision 3 once. |
| V2 | Require the complete baseline signature, 75 STRICT tables, 39 explicit indexes and 32 triggers. Version zero is accepted only for an exact unmarked baseline or a fresh empty file. Check remaining-life triples before DDL. Keep invalid records intact for review and stop. |
| V3 or V3.1 | Compare definitions, including trigger conditions. Skip DDL, retire models without a matching profile and type, and refresh changed permission grants. Revoke affected sessions in the same audited transaction. A second run makes no further seed changes. |

The migration compares preexisting row counts immediately after DDL, before the audited seed changes. The JSON includes final counts that can reflect new grant, audit and notification rows. A V2 import preserves original class labels and model metrics. The legacy run starts paused and uses the source feed seed and last acknowledged period. The audited manifest records the original import IDs, digests and counts. If the last period was unconfirmed, the previous batch boundary becomes the checkpoint and the unconfirmed interval remains in `pending_review`. Review this interval before any later playback. Old work leases cannot resume. The later master-data and model workflows supply reviewed profile bindings and qualification evidence.

## Save a live copy

Run `aimi backup --home runtime`. This uses SQLite's online backup API to include committed WAL pages. The command prints an archive filename under `runtime/archive/`. Keep its matching JSON file alongside it. The manifest records the schema, run identifier, checkpoint and SHA-256 checksum. The copy is closed and reopened for integrity and foreign-key checks before publication. Only the five newest verified copies count toward automatic retention. Unrecognised or damaged files remain for inspection and never displace a good copy.

Only use archives produced by this installation. Checksums help detect damage. They cannot establish that a file came from an authorized operator. Archived reports must be requested by their original requester with current read permission for every requested group. History also requires current history permission. A hidden or unavailable report returns the same denial.

The verifier requires the complete schema signature, the four manifest fields and a closed copy without WAL, shared-memory or rollback-journal sidecars. A missing run identifier field is invalid even if the database has no active run. When no playback checkpoint has been recorded, the manifest reports the last confirmed feed batch and time. An inconsistent batch or confirmation timestamp stops publication. An unrelated or incomplete database cannot displace a retained copy. A zero-version database with no objects can be initialized directly. For an unmarked V2 file the original marker remains zero in the report and archive.

## Restore a V3 archive

1. Stop the demonstration and all other readers and writers. Select the verified pair by filename and checkpoint. Check disk space for both the replacement and the pre-restore backup.
2. Run `aimi restore .\runtime\archive\<archive-name>.db --home runtime --confirm`, replacing the placeholder with the actual filename. The operation replaces the current database. For a rehearsal use a separate empty `--home`.
3. The CLI validates the selected copy in a temporary directory on the same volume and backs up the live database. It clears sessions, pending feed commands, worker leases and ordinary response-cache rows. An initialized run gets a new UUID, a higher feed run counter and a paused clock. The audit record identifies the archive. A fresh login is required.
4. Run `aimi demo start --home runtime`. Check the paused state, checkpoint and representative historical records. If an archive fails verification, select another intact copy. If a process still holds the database, stop it before retrying.

Manual restore accepts revision 3 only. To inspect an archived V2 file, work on a copy of the sealed archive in a separate local home under the name `aimi.db` and run the upgrade there. Never copy a running database file.

The restore checks the staged run and checkpoint against the selected archive, then verifies the fresh run identity and paused checkpoint after preparation. An unpublished reservation or stage and its temporary import are discarded in the replacement. The original interval stays in the archive. The feed restarts from the previous confirmation boundary. A failed replacement leaves the selected archive and prior retention set intact. Each successful repeat gets a different run identity and a higher run counter.

Valid queued and in-progress inputs for the archived run return to the queue under the new run ID. When a newer revision of the same resource was queued, only the latest revision continues. The worker can finish an already committed batch and render an outstanding report from its original frozen snapshot. The old lease cannot publish. Completed report bytes and the source archive remain unchanged. Restoring an active playback requires a new login and renewed consent to resume. See the [recovery drill](recovery.md) for the interruption points and verification procedure.

## Developer checks

Use `with db.connect(path) as connection` for reads. Use `db.write(path, callback)` for a short SQL-only write. Bind application values as parameters. The callback can be retried up to three times on a busy writer, so keep external effects and slow work outside it. Never commit inside the callback. WAL connections use foreign keys, full synchronization, trusted schema off, recursive triggers and a five-second busy timeout.

Run `python -m pytest -q backend/tests/test_db.py backend/tests/test_db_maintenance.py backend/tests/test_db_recovery.py`. The tests use isolated local files and synthetic rows. Fixtures construct the documented V2 and V3.1 states. No historical customer database is needed. The tests check all table definitions, foreign-key violations, strict typing, conditional and immutable transitions, writer contention, transaction rollback, archive and restore failures, concurrent copies, revoked archive access and compatibility on reopening.
