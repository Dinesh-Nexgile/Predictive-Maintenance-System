# Offline laptop timing round · V3.2 · #82

Reserve the Windows x64 laptop for one evidence run. Finish P11 and freeze the application, schema, lock files, production client, catalogue and operator instructions first. Record the frozen build digest. Use the prepared Python environment and the installed Chrome channel with the offline Playwright package. Disconnect external networking for the measured round. Keep loopback available. Pause unrelated work, including training, matrix tests, presenter runs and recovery drills.

Run from the repository root in PowerShell. Set `$build` to the reviewed build digest. Use a new output filename for each attempt. No demo home or existing database is accepted as an input.

```powershell
.\.venv-qa\Scripts\python.exe -m pytest -q backend/tests/test_benchmark.py
.\.venv-qa\Scripts\python.exe -X utf8 scripts/benchmark.py --build $build --smoke --output .artifacts/timing-smoke.json
.\.venv-qa\Scripts\python.exe -X utf8 scripts/benchmark.py --build $build --output .artifacts/timing-full.json
```

The smoke run performs one start, one reset, a 15-second session and one download. Its classification stays blocked. The full run takes at least 150 minutes plus setup, resets, final polling and export time. Use `--port` only if you need a specific free loopback port. The optional `--reviewer` field records the reviewer identifier. It does not grant approval.

## What is measured

| Check | Measurement | Gate |
| --- | --- | --- |
| Hardware | Runtime versions, locked package and font hashes, processor, browser, installed RAM and disk space | At least four physical cores, 16 GB RAM and 10 GB free |
| Cold start | Five separate prepared June homes, stopped services, new CLI process through health-ready and frontend check. Preparation is recorded separately | Every start ≤30 s |
| Reset | Planner confirms reset in Chrome. Time ends when the sign-in form reappears after a successful response. Check for a new run UUID and equivalent seed | Every reset ≤20 s |
| Playback | Five unique runs, each at 4× for 1,800 seconds, story pauses off. Equipment and Readiness remain open in different browser contexts with planner and leader accounts | No interruption, missing slot, duplicated slot or ordering error |
| Worker | A read-only observer polls the committed and processed sequence every 50 ms. Monotonic clock bounds include sampling delay. Each row retains the two audit correlation IDs | Per-session nearest-rank p95 ≤3 s |
| Visible refresh | Observe rendered assessment times across all three Equipment result pages and both Readiness group ranges. Take the first displayed assessment at or beyond each committed endpoint. Keep both raw series | Slower view ≤5 s after each worker completion |
| Capacity | Sample resident memory of supervised service processes and the Chrome tree about once per second. Log free disk and active task depth. The feed admits one outstanding batch | Peak ≤4 GB, no backlog growth, final queue drained |
| Export | Twenty new sensor PDF requests for 100 hours of ten Fleet South channels. Time from POST through worker completion, download, MIME, length, synthetic marker and checksum checks. Independently verify the stored row count | Exactly 1,000 rows each and nearest-rank p95 ≤10 s |

For 20 attempts the 19th sorted value is p95. The full JSON carries raw observations, sample counts, p95, maximum and gate results. Slot checks compare each persisted import with all 60 channel IDs per hourly slice and the explicit missing entries. A split carries the original eight-hour endpoint into the next reservation. The verification also checks task counts, sequence order, SQLite integrity and foreign keys.

Missing observations block approval. A dropped feed heartbeat, stale pages, unavailable process memory, an interrupted run or an exceeded limit needs investigation. Preserve the original file and describe the reproduction steps, severity, fix and independent retest. Rerun affected checks and the complete release round after any change. The 60-second cadence check in `scripts/verify_feed.py` runs separately.

## Independent review

Save the printed SHA-256 alongside the evidence manifest. Independently verify it with `Get-FileHash -Algorithm SHA256`. Record the build, report hash, evidence path, laptop identity, offline confirmation, reviewer, UTC date, outcome, exceptions and signature in the release record. A successful automated gate by itself does not supply a signature. Release the laptop to #83 only after preserving the measurement record.
