# Offline operator guide · V3.2 · P12

Use this software only to demonstrate decision support on invented equipment. Predictions are estimates for the selected synthetic profile. People approve work. A forecast change flags the booking for review and leaves its dates intact. Supervised playback creates real records in the selected demonstration after explicit consent. The controls have no accreditation for live maintenance, and measured results imply no real-world performance.

## Prepare a presentation

Use a private local folder on a Windows x64 laptop. Budget four physical cores, 16 GB RAM, at least 10 GB free space and up to five simultaneous sessions. Connect power and prevent sleep or scheduled restarts during the demonstration. Protect local storage, including the cache, account file, logs, PDF/CSV downloads, models and archives. Follow the [offline staging and installation steps](../README.md#prepare-a-new-laptop) on a connected staging machine first. Keep the locked dependencies and the last verified kit. The installation uses only loopback HTTP. Disconnect external networking before the offline rehearsal and record that independently.

Run these commands from the repository root in PowerShell. The first start initializes June. Choose an unused home and port. Reopening an existing home resumes its records. A command refusing an occupied home or port is a reason to check the running instance, never to remove its lock.

```powershell
$aimi = '.\.venv\Scripts\aimi.exe'
$demo = '.artifacts\presenter'
Get-PSDrive -Name C
& $aimi demo validate-catalogue Documentation\PIMS_V3.2_Equipment_Catalogue.json
& $aimi demo start --home $demo --port 8795
Invoke-RestMethod http://127.0.0.1:8795/health
```

1. Verify the [catalogue](fixtures.md) against its digest, 20 profiles, 40 diagnostic mappings, 41 signals and five fixtures. Confirm the API and worker are ready at the printed address. Look for the synthetic banner. First-start accounts are in `demo-accounts.txt` inside the chosen home. Keep credentials and session material out of notes, screenshots and commands.
2. Use separate browser profiles for planner, technician and leader. A reviewer can inspect scoped decisions. The auditor reads the platform audit. An administrator manages accounts, settings, fixture reset and model activation. The ingest service belongs to the feed. Administrator access alone grants no operational fleet view.
3. Check the opening pause, fixture, UUID, profile revision, processed interval, worker and expected asset count. The synthetic clock opens on 1 June 2026 at 06:00 India time after 60 days of history. Timestamps with Z are UTC. Original observation, central visibility and actual entry times can differ. Real time governs session expiry, feed liveness and elapsed measurements. A three-second request spans up to 2, 4 or 8 synthetic hours at 1×, 2× or 4×. Wait for split intervals and processing to complete.
4. Open **Models** and record the actual active revision, eligibility, detection source, selected lifetime method and any fallback. Check the story once and reset before presenting. Use the [four scripts](presenter.md). A failed check must remain visible even after a successful repeat.

## Stop, preserve and reset

Pause the feed, let any reserved interval finish and preserve the summary first. Use these commands on the selected demonstration only. A backup can also run online. Each reset or preparation replaces the entire working state, creates a verified archive, changes the UUID and signs everyone out. Enter the authorized operator details at the prompts. Use **one** of reset or prepare between starts.

```powershell
& $aimi backup --home $demo
& $aimi demo stop --home $demo
& $aimi rebuild-projections --home $demo --check
& $aimi demo reset --home $demo --confirm
& $aimi demo start --home $demo --port 8795
```

To select another fixture, stop the instance again and use the following sequence. Valid choices are `june`, `land-extra`, `factory`, `air` and `marine`. Use a platform administrator when crossing group scopes.

```powershell
& $aimi demo stop --home $demo
& $aimi demo prepare --home $demo --fixture factory --confirm
& $aimi demo start --home $demo --port 8795
```

Verify a new login, new run ID, paused opening clock, catalogue digest and expected group counts. Retain the five most recent verified archive pairs in the home’s `archive` folder. Handle damaged pairs separately. Never copy just the live database while writers are active. Use [migration and restore](database.md) before upgrades or after damage. On a stopped copy, use `& $aimi migrate --home $demo` for legacy conversion. For recovery select a verified revision 3 archive and its matching JSON. In a separate home use `& $aimi restore $verifiedArchive --home .artifacts\recovery --confirm` with the selected archive path. Start the recovery home on a free port, sign in again, compare the checkpoint, history, last confirmed batch and slot counts, then stop and check projections. Keep the source unchanged until this succeeds.

## Troubleshooting and upkeep

| Observation | Operator response |
| --- | --- |
| Startup or health failure | Check pinned SQLite, bundle, disk, port and the local logs. Use the printed correlation ID. Resolve the cause before restarting the same home. |
| Feed not responding or an unchanged clock | Check pause settings, pending work and last contact. Allow a batch to drain. Restart the same home to resume an unfinished interval. Do not send substitute readings. |
| Actor revoked, work reassigned, no forecast or conflicting supply | Pause. Recheck effective access, job, evidence, stock and crew. Renew consent only with valid sessions. Keep blocked dates unchanged. |
| Checksum failure or inadequate disk | Keep the prior database paused. Verify the file against the producer’s digest or use an intact archive. Make space before attempting replacement. |
| Missing model or unsupported inputs | Record the independent statistical result and reason, or explicit unavailability. Do not infer a trained pass from the fallback. |
| Lost response | Refresh and compare the recorded command or import ID before making any changes. Retry identical requests with the original key. |

Before each session check disk, power, health, the model version and a short story. After each rehearsal preserve the tested exports, record defects and back up. Before upgrades rehearse restore on a disposable copy. Rebuild from the locks and rerun the complete round after any library change. A numerical or ML change additionally requires fresh generation, training, independent evaluation, registration and explicit activation of eligible revisions.

The [training guide](training.md) explains the 8,800 synthetic histories, three estimators, shared radius, separated stress set and sealed results. Run the generate, train and evaluate commands in order against a stopped local home with one recorded seed. The [previous qualification record](wave-4-5.md#remaining-release-checks) for seed 731905 lists A02, L02 and M03 as eligible. The other 17 were blocked, including L01, M01, A04 and N03. Verify activation independently on the selected installation. A formula-only rehearsal requires its own clean round. Full demonstration requires all 20 current revisions and all four journeys on both paths.

Read the [decision, risk and control register](demo-limits.md) before presenting. Keep the [review and evidence procedure](quality.md) with the operator kit.
