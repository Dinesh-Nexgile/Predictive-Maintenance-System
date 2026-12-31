# Supervised playback

This demonstration uses a disposable synthetic installation. It creates actual planning decisions, allocations, bookings, completion records and a report. Run the API, feed and background worker together. The presenter runs in the API process. The browser can close without stopping playback.

## Present a journey

1. Sign in as `pm_planner` with access to every group in the current fixture. Choose **Supervised playback** from Playback or from the simulation panel, or visit `/pm/playback/supervised`. The **Equipment simulation** link returns to the manual dataset and repair controls at `/pm/playback`.
2. Choose a fresh fixture. If the clock or a scenario has already advanced, open **Switch or reset demo dataset** on the supervised screen. Reset verifies the archive, replaces the current records and signs everyone out. A platform administrator can switch to a fixture outside the planner's group assignments.
3. Check the journey, target, fixture digest, profile revision, script SHA-256 and both account IDs. Use only the named synthetic accounts. Both must be active, have their initial password steps completed and hold their own restricted roles. Enter the **pm_technician** password from this installation in the second sign-in field. The application uses a separate normal technician session and clears the input on submission, loss of access or an actor change.
4. Select the presentation, check the consent box and choose **Start playback**. The box authorizes this run only. A held run needs a fresh technician sign-in and renewed consent.
5. The current phase, completed interval and synthetic clock track published results. Recorded actions show the actor and both the synthetic time and receipt time. Open the alert or job for more detail. A successful presentation ends with a verified PDF that the signed-in planner can download.

| Journey | Fixture | Parent and profile | During service | After return |
| --- | --- | --- | --- | --- |
| J1 | june | LV-07 · L01 | 8/10 | 9/10 |
| J2 | factory | M-01 · M01 | 4/5 | 5/5 |
| J3 | air | A-04 · A04 | 2/3 aircraft | 3/3 aircraft |
| J4 | marine | N-01 · N03 | 2/3 vessels | 3/3 vessels |

Counts refer to the affected parent group. A subsystem check on A-04 is independent of the aircraft's return to service. The supplementary `land-extra` fixture has no supervised journey.

| Presentation | Speed | June target and acceptance range | Detail |
| --- | --- | --- | --- |
| Quick | 4× | 180 s, 144–216 s | Action summaries |
| Standard | 2× | 300 s, 240–360 s | Forecast history and feasible windows |
| Technical | 1× | 900 s, 720–1080 s | Fallback reason, failed checks and history |

The other journeys run in Standard mode and have separate elapsed-time records. Active time includes automated evidence and planning reviews. Manual holds are recorded separately. If processing is slower than expected the review budget contracts. The script never advances beyond a decision point to recover lost wall time.

## What each phase verifies

- **Healthy** checks S01, the frozen fixture and profile revisions and the opening condition of the selected parent.
- **Monitoring** follows the configured feed. June uses the installed signed script. Factory, air and marine create the directional S05 writer on the profile's primary signal for 30 days at the untouched opening boundary.
- **Warning** follows the first actual alert for the component, preserving its source and visibility time. A classified alert can keep accumulating evidence. Missing classification offers inspection and waits for planner review. June requires a supported act-by date between 11 and 15 June before the preparation cutoff on 10 June at 08:00 site time. Read **First detector**, **Evidence at approval** and **Selected forecast** separately. A statistical warning can precede a trained forecast. The fallback reason explains unavailable inference.
- When a low or medium warning first arrives with a supported formula and two consecutive eligible model observations, playback can compare one further interval before approval. This requires a pending class, no critical severity, no overdue date or gap, room before the intervention boundary and an act-by date more than three calendar days beyond the next batch. Playback rereads the alert, forecast and recommendation. It neither changes the confirmation policy nor guarantees a trained result. A later formula selection still counts as a missed trained case.
- A trained-model warning can arrive while the sensor values are still within their catalogue bands. Playback checks one interval at a time for the measured directional evidence needed to recommend corrective work. This applies to confirmed, classified model warnings with an available model forecast, consistent current evidence and more than three days remaining beyond the next interval. During an idle period the forecast can keep its earlier issue time, while the current recommendation can still show the confirmed diagnosis. Urgent, critical, contradictory, incomplete or overdue cases require review. The planner approves only a supported option, and the scheduler must still find a bookable window.
- If processing has not advanced for 30 seconds, playback checks the next batch for its own run. A worker with a live lease gets the remainder of that attempt to finish. Playback pauses with a diagnostic if the batch is missing, queued, failed or still unprocessed after the allowed wait.
- **Proposed** re-reads the current recommendation and forecast. The planner acknowledges the alert, chooses an available corrective option, assigns the named technician and evaluates windows. Allocations and the booking recheck resource constraints. Playback never supplies an exception reason to force a booking.
- **Booked** reads the current reservation again after a hold, including any changed dates on the same booking. At the reserved start it checks the confirmed planner, window, stock and crew allocations and current timing constraints within the technician transaction. A past review flag stays in the history even if the latest observations restore forecast support. Exception bookings and unresolved conflicts require manual review. **Working** requires the assigned technician. The technician records work over the actual interval and submits the applicable synthetic check. A-04 additionally requires a separate recorded subsystem check.
- **Evidence** waits for the normal verification service. Persistent abnormality enters **Review** and presents a fresh proposal when available. Only verified resolution and a healthy parent allow closure. Scheduled work never determines the verification outcome.
- **Summary** requires a closed alert, recorded readiness, the job's decision history, observed service minutes and estimated savings relative to a labeled 600-minute breakdown assumption. It checks the latest completion against five comparable healthy readings and a passed check. A planner override cannot satisfy this condition. The driver requests a PDF for the affected group through the standard report service and checks the returned file's run, origin, type, byte count and SHA-256 against the authorized report. A missing or damaged file holds playback.

## Recover safely

- **Pause playback** immediately fences the next action. A reserved interval finishes and publishes before the feed stops. Wait for that interval before resuming.
- **Resume playback** repeats account, permission, assignment and evidence checks. Previously committed actions have durable receipts. A stale proposal, resource conflict, changed assignment, revoked session or missing evidence blocks the affected action. Restore authority and review the current records before consenting again. Never substitute a different actor.
- A manual operational change invalidates pending actions. If the process restarted, renew consent. After 30 real seconds without processing progress, inspect feed and worker health and the stated hold reason. A new command after a version conflict must use the latest version.
- **Stop playback** ends orchestration for this script. Accepted records remain, and a running feed may continue independently. Pause it separately when required.
- **Replay** is available after a stop or successful summary. Provide a reason, confirm archival and sign out. After the archive is verified, the new run receives a fresh UUID. Sign in again, verify the original mode and script, and consent again. Replay compares action times and a digest of measured business results. Audit times, UUIDs, session material, decisions and predictions are never copied into the new working records.

## API and transaction boundaries

Paths are relative to `/api/v1/pm`. All three routes require `pm.feed.control` across the entire run. Use the authenticated session and synthetic-origin response checks. Send `X-CSRF-Token`, a distinct `Idempotency-Key` and the quoted `If-Match` version on commands. Retry an identical uncertain request with its original key. Changes require a new key and current version.

| Route | Input | Response |
| --- | --- | --- |
| GET `/runs/{id}/playback` | Active run UUID from GET `/feed` | `PlaybackView` and ETag. Includes selected accounts, fixture, script, current phase, observations, hold message and the latest 48 steps. |
| POST `/runs/{id}/playback` | `run_id`, `expected_version`, `fixture`, `journey`, `script_digest`, `mode`, `planner_id`, `technician_id`, `consent: true`, `technician_password` | Accepted state. Follow the view for sign-in and worker progress. |
| POST `/runs/{id}/commands` | `run_id`, `expected_version`, `action` of pause, resume, stop or replay. Resume adds `consent: true` and `technician_password`. Replay adds `reason` and `confirm: true`. | Updated state, or `signed_out: true` after a verified replay reset. |

Every operational mutation uses the protected application endpoints with a planner or technician cookie. A process-local dispatch context binds the intended actor, step key, expected version and endpoint. Browser headers cannot assert that context. The transaction rechecks consent, scopes, sessions and assignment. Business changes, the event, presenter and actor identities, replay receipt and checkpoint commit together. Losing the HTTP response leaves a committed receipt to reconcile. Passwords and session cookies are excluded from persisted playback state and audit data.

## Reproduce the checks

Use an isolated, stopped disposable test seed containing `aimi.db` and `demo-accounts.txt`. The trial command refuses an existing output directory. It copies the seed into that directory and performs verified resets there. Keep the outputs private, as they contain disposable databases and operational history.

```powershell
$env:PYTHONPATH = 'backend;backend/tests;.'
.venv-qa/Scripts/python.exe -m pytest backend/tests/test_playback.py backend/tests/test_playback_fences.py
.venv-qa/Scripts/python.exe -m playback_trial $seed $newJuneFolder june quick --repeat
.venv-qa/Scripts/python.exe -m playback_trial $seed $newBaselineFolder june technical --baseline
.venv-qa/Scripts/python.exe -m playback_trial $seed $newFactoryFolder factory standard --fast --interrupt --repeat
```

Repeat the June command with standard and technical. Run factory, air and marine separately in standard mode. The optional `--fast` regression mode removes review delays and feed pacing. Its output cannot qualify as a real-time measurement. `--interrupt` loses a real successful booking response, removes the assignment, verifies denial, restores the assignment and checks for exactly one booking and completion. `--repeat` invokes the real replay command and verifies distinct runs and comparable results.

For browser timing, use a dedicated running test instance. Set `AIMI_TEST_HOME` to its absolute home directory, `AIMI_TEST_PORT` to its loopback port and `AIMI_PLAYBACK_TIMED=1` only when its working records may be replaced. From `frontend`, run `npm.cmd run e2e -- playback.spec.ts --workers=1 --project=chrome --grep "June wall clock"`. The regular suite checks the denied reviewer route, cold failure, failed refresh, keyboard operation, viewport layout and accessibility without initiating playback. Timed cases reset before each presentation. Use Space on the consent box, Enter on Start and Enter on Download PDF. The test records browser version, viewport, wall time through the visible summary and manual hold time. It downloads the PDF and checks the reported digest. Record the reviewer, build, method, seed, profile revisions and results with the test evidence. An independent presenter must still sign off.


### Cross-journey evidence

The matrix collector accepts a stopped formula seed and, when available, a stopped qualified-model seed. It runs each fresh pair through the real service stack, including archive, replay and the rendered PDF. Each fixture uses its own disposable directory. A complete matrix requires sixteen distinct UUIDs. A missing model or unexpected fallback is never a trained pass.

```powershell
.venv-qa/Scripts/python.exe -m playback_matrix $folder $build --formula-template $seed --model-template $qualified --run
```

Omit `--run` to inspect existing output pairs under `formula-june`, `formula-factory`, `formula-air`, `formula-marine` and the corresponding `model-` directories. Omit `--model-template` when qualified artifacts are unavailable. Review `matrix.json`. Each passing pair requires distinct runs, matching fixture digests and profile revisions, confirmation by the expected detector, the expected selected forecast, five verified readings, matching business evidence and a scoped PDF. With `--run`, newly generated trials use accelerated feed intervals. To record real elapsed time, first run `playback_trial` without `--fast` and with `--repeat` in each corresponding output directory. Check each row's `timed` field before using its duration. The collector exits nonzero for any failed, blocked or missing automated case. The reviewer field remains pending until independent presenter review.


## Verification record for this checkout

### Development build on 26 December 2026

The build frozen at 03:21 India time, `663f93eb9325fd015b82343d066d23196a9a6d07a3d24b1c479db3a171057673`, completed the [four formula pairs](evidence/playbacks.json). Each pair used a fresh UUID after archival, five verified readings, a scoped PDF and matching business results. The June matrix pair was accelerated. Factory, aircraft and vessel pairs used real-time Standard intervals.

Separate [Chrome trials](evidence/trials.json) on this build measured Quick at 179.52 and 179.72 seconds, Standard at 300.36 and 299.66 seconds and Technical at 900.27 and 900.30 seconds. All six met their inclusive bounds without a manual hold. The uninterrupted 1× baseline completed 120 intervals over ten synthetic days in 360.19 seconds. A separate factory test dropped the successful booking response and removed the technician assignment. Resuming required restored assignment and new consent. Exactly one booking and one completion remained.

See the [read-only evidence check](evidence/playback-retest.json) for reconciled work, permissions and report receipts. This record covers the tested development build. Later guide and source changes need a new frozen round. All eight trained journey rows remain blocked for seed 731905. Independent presentation and release approval remain outstanding.

### Earlier development observations on 26 December 2026, India time

The isolated backend checks exercise real FastAPI handlers, SQLite transactions, seeded accounts, the feed bridge, the normal processing worker and PDF rendering. Runs use synthetic fixture data. The evidence is automated. Independent presenter and trained-path acceptance remain separate release gates.

The first rehearsal found an early hold when a classified warning had no supported corrective forecast yet. The driver now distinguishes that state from an unclassified warning and waits for the current forecast at published checkpoints. Repeating from the recorded hold reached verified closure and a summary with one booking, 180 observed service minutes, 420 estimated minutes saved and readiness changing from 9/10 to 8/10 and back to 9/10.

Early timing checks under concurrent build and browser load missed their budgets. June Quick completed in 246.8 s, 289.8 s and 220.7 s. Technical completed in 1,206.0 s with an interval that took over 100 seconds. These measurements failed the timing gate, even though the business workflows reached a verified summary. Subsequent checks use persistent ASGI clients, fresh run IDs, and an explanation budget adjusted for time already spent processing.

The earlier formula runs finished in **205.2 s** and **180.4 s** without manual holds. Runs `7782332b-a313-4a23-9877-6b978adad66b` and `74b5a15b-809c-4148-943e-f8a92dc86d61` had distinct PDF IDs, the same business digest `f72f05c1487de35d38c7cc0cd932f3e30e7e60eb0d7131750ca4dfaeb1777930` and exactly one booking and completion each. The second used the replay control, archive, new sign-in and renewed consent. That pair predates the final booking and evidence checks. In a later accelerated regression, the first June interval exceeded the 30-second progress limit during other concurrent checks. The presenter paused with a worker diagnostic. That trial failed. The subsequent isolated matrix on the 03:21 build completed all four formula pairs with the progress limit intact.

The focused SQLite tests cover denied access, stale versions and consent, invalid scripts, user changes, restart, interrupted transport and the verified reset boundary. The additional boundary tests reject a same-ID booking with different effective dates, released stock, overridden evidence, a missing check and fewer than five comparable readings. They check both inclusive endpoints for every script budget. A passing unit check does not establish a real-time result.
