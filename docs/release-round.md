# V3.2 release procedure · P12

Use the [delivery dependencies](delivery.md), [quality procedure](quality.md) and [operator guide](operator.md). The [decision record](release.md) identifies the current status. An ordinary development run of `scripts/verify.py` checks integration. The sequence below is for release evidence on one prepared laptop. Keep raw test results private. Do not publish credentials, session headers, databases or unsanitized captures.

## Before timing

1. Inspect P0–P11 evidence, outstanding findings, versioned catalogue and the tested presenter instructions. Record deferred checks where their integration becomes available. Rehearse the exact version of each command with an independent operator. Any change to sources, settings, fixture, bundle, tests or guides requires affected regressions and a new full round.
2. Rebuild once. Freeze a new folder for each candidate, including a clean retest. The manifest hashes the working sources and generated client, production bundle, migrations, seeds, fixture files, guide set, tests, scripts, lockfiles and API contract. A Git commit alone cannot identify local modifications. For a full demonstration add `--method full --models $bundle` to freeze and pass the same registered model directory with `--models $bundle` to verify and assess. Use the dedicated reviewed bundle folder only.
3. Check that power, physical disconnection, browser staging, trained or formula configuration, verified archives and free disk satisfy the release instructions. Stop unrelated trials. Use the same machine serially. Set the reviewer variable to the person witnessing the measurements. The example folder name must be unused.

```powershell
$python = '.\.venv\Scripts\python.exe'
$round = '.artifacts\candidate-01'
Push-Location frontend
npm.cmd run build
Pop-Location
$build = & $python scripts/release.py freeze $round --method formula
$reviewer = Read-Host 'Witness name'
```

## Collect evidence in order

1. Run [#82](benchmark.md) in full on the disconnected target. The optional smoke run uses another output path and always blocks approval. Preserve every measurement, including outliers. Verify the JSON digest and have the reviewer sign the comparison.
2. For [#83](recovery.md), use `--disconnected` only when an operator has physically verified that condition. Otherwise omit the flag and keep the result blocked. The driver uses a fresh directory, injects failures on disposable databases, captures a browser log and restores a clean seed. Copy the resulting JSON to the root alongside the raw evidence directory. Retain failed attempts.
3. Run #84 on a fresh, equivalent home. The release verifier checks the preceding reports and frozen inputs before it starts. It rechecks the contract, production bundle, runtime, lint, Angular, backend branch coverage and browser suites. Verification seals the output checksums after another build check. A changed bundle, failure, interrupted check or omitted suite leaves the round incomplete.

```powershell
& $python scripts/benchmark.py --build $build --reviewer $reviewer --output "$round\benchmark.json"
& $python scripts/verify_recovery.py --build $build --reviewer $reviewer --disconnected --out "$round\drills"
Copy-Item -LiteralPath "$round\drills\recovery.json" -Destination "$round\recovery.json"
& $python scripts/verify.py --release $round --port 18791
```

Stop at any failed prerequisite for the formal run. Continue independent diagnostics on a separate home. The [playback procedure](playback.md#cross-journey-evidence) supplies the journey matrix, interruption checks and separate timed browser commands. Keep the matrix in `matrix.json` under the round, with all sixteen case IDs. Link the independent review for each applicable row and set `independent_review` to `passed` only after the presenter verifies it. Use the actual method, including the first detector and selected lifetime method. A fast replay can verify deterministic outcomes only. Attach the six real-time June presentations and baseline separately. Use [domain rehearsals](domain-rehearsal.md) for untreated controls and [matrix commands](wave-4-5.md#repeating-the-evidence) for the 20 profiles, five horizons and three speeds. Keep locked model metrics and stress data separate.

## Diagnostics on an ineligible host

Run `& $python scripts/verify.py --diagnostic $round --port 18791` to test a frozen client when the host or physical isolation prerequisites cannot pass. This checks the exact build before and after the run. It writes the suites, branch coverage, browser details and hashes under `diagnostic`. Keep these results separate. The decision tool rejects diagnostic results as release approval. Browser checks include signed-out deep links, denied navigation, cold API failures and recovery of live data with keyboard and width checks.

## Independent review and decision

Open the generated `review.json` locally. It includes the 115 source-plan cases, a screen-by-role checklist, route inventory, phase handoffs and evidence requirements. A full review includes all 440 [GitHub acceptance items](acceptance.json) from the published handoffs. Each identifier gives the issue number and one-based checklist position, for example `#65.1`. Use the same checklist to track deferred model cases separately on a formula rehearsal. For each row record the actual fixture and SHA-256, UUID, correlation ID, reviewer, steps, method, observed behavior, local evidence path and status. Retain the original expected behavior. Use `passed`, `failed`, `blocked` and `not run` distinctly. Manual screen and PM checks require a manual pass. A correct denial can be a passed access test. Missing access to a required task is a blocker.

The release run sets `AIMI_SCREEN_REVIEW=yes` to test each role on every PM and administrator route with the data endpoints unavailable. This exercises access controls and cold-load behavior in the production client. Independently check a stopped API, pending, empty, partial, error, no-access and live states. Try each command, link, sort, filter, dialog, Cancel and Back. Compare units, time and evidence basis with API and database records. Check inline validation, signed-out drafts, first load and failed refresh, scoped totals, no foreign data, on-screen keyboard focus, zoom at 200%, minimum width and reduced motion. Check the synthetic banner, zero external requests, browser storage, console and the five-second live refresh with unfinished edits. Repeat with hidden tabs and metadata-only administration. Capture feedback from each role, an engineer and a new presenter working unaided.

List `tests_added` and preserve every finding with severity, steps, affected screens, developer, regression name, independent retester, result and disposition. Keep change requests separate. For a formula-only review, include an exception with `scope` equal to `trained`, `status` equal to `blocked` and the actual reason. Full review additionally requires the locked bundle, verified activation of all twenty profiles, all DR-04 tests and both methods. Supply dated approvals for the named roles in `sign_off`. Only the product owner records `decision` as `formula` or `full` after a clean round. Record `decision_date` as YYYY-MM-DD. Keep `clean_rerun` false until a complete independent retest has passed.

```powershell
& $python scripts/release.py assess $round
```

The output `decision.json` records blockers, classification, build and checksums for the evidence set. A hold exits nonzero. A reviewer must inspect the referenced artifacts and verify signatures. The checker cannot authenticate human identity or physical disconnection. Keep #87 open until the product decision and its supporting evidence have been reconciled.
