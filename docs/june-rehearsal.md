# June rehearsal for LV-07

Use the **June** fixture and synthetic accounts for this exercise. The aim is to decide whether a cooling pump needs service, schedule a feasible stop and verify the effect of the work. All times below are site time in India (UTC+05:30). Evidence files use UTC.

## Prepare an isolated run

Follow the [installation instructions](../README.md) and use the rebuilt client. From the project root, choose an unused local directory and port. The commands below assume the default environment. Substitute `.venv-qa` if that is the installed project environment.

```powershell
git rev-parse HEAD
git status --short
.\.venv\Scripts\aimi.exe demo start --home .artifacts\june-presenter-a --port 8795 --fixture june
```

Wait for the local address. Open it in **three separate browser profiles**. Use the planner, technician and leader accounts from the new home's private `demo-accounts.txt`. Tabs sharing a session will interfere with role changes. Keep generated accounts, databases, archives and unredacted logs local.

Use the default statistical method in a fresh home with no active model. Record the revision, any local changes, run ID, fixture version, method, fallback reason, browser and presenter. Turn on **Pause at story steps**. Check that the worker has processed the last committed batch before judging a result. At each pause write down the clock, actual update time, processed sequence, relevant evidence IDs and any differences from the expected result. Recheck the feed after a command since it can pause automatically.

## Walk through the service decision

1. **Planner · Readiness** — Confirm the synthetic banner and 1 June 2026 at 06:00. North should have 9 of 10 available against a minimum of 8. Start at 1×. The first batch advances two hours and should show 120 expected readings, 118 received and 2 missing.
2. **Planner · Equipment** — Inspect LV-03 under high load, LV-05 with a missing temperature channel and LV-07. Expect Healthy, Unassessed and Healthy respectively. Open the LV-07 cooling pump.
3. **Planner · Alerts** — Use 4× after the first batch to follow the automated run. Let the feed pause on the first warning. Record the alert ID, onset, identification and visibility times, actual method and severity. Keep the earliest warning visible even if its cause is unclassified.
4. **Planner · Alert details** — Read the observed values against the correct load bands. Record any measured ranking, uncertainty, provisional cause and missing evidence. Resume on the same alert when more observations are needed. Pause manually for the decision by **10 June at 08:00**. Slow down in advance if needed. Preserve the observed order and any changes in the forecast.
5. **Planner · Alert details** — Acknowledge, select a scoped owner, set 11 June as the review date and record the next action. Check the current recommendation, evidence and inspection instructions. Approve **Replace pump** only if supported. Bearing wear remains provisional until checked. A revised recommendation requires reviewing the changes before deciding again. Record the job ID.
6. **Planner · Schedule and My jobs** — Compare all three windows. On 9 June LV-04's planned stop would reduce North to 7. That window may already have passed. The 11 June slot should keep 8 available and permit a full day of preparation. Check whether 16 June violates the actual forecast. Assign the technician and confirm 11 June from 08:00 to 11:00 only on a valid evaluation. Verify the reservation of one pump kit.
7. **Leader · Readiness** — Confirm projected North availability of 8 and zero shortfall on 11 June. Ask the planner to resume through the stop. Watch for further updates to the original alert or a booking review.
8. **Technician · My jobs** — At the 11 June 08:00 pause, choose the assigned job and start it. The planner returns the feed to 1× and resumes. Confirm In Progress and current North availability of 8 with the leader. Pause at the effective end of work.
9. **Technician · Job details** — At 11:00 record confirmed wear, corrective work performed, actual 08:00–11:00 downtime and a passed check at 11:00 with its reference. Use INR 1,250 in the parts field for this rehearsal. Leave unknown costs blank. Complete the job. The initial result should be Awaiting Evidence.
10. **Planner · Job details** — Resume the feed, including any pause after completion. Compare the vibration readings before and after the work. Resolution requires the passed check, five fresh comparable healthy readings and no current warning. Confirm LV-07 is Healthy and North is back to 9 available.
11. **Planner · Alerts and Decision history** — Close the resolved alert with **Confirmed resolution**. Trace the warning, decision, booking, finding, outcome and closure with their actors, timestamps and reasons. Keep the original evidence and any revisions.
12. **Leader · Cost impact** — Have the planner supply a breakdown alternative for the same group and equipment type with 600 minutes of assumed downtime. Compare LV-07 for June. Confirm 180 observed minutes and 420 estimated minutes avoided. Unknown rates and costs leave the monetary comparison incomplete.
13. **Planner · Feed** — Preserve the evidence first. Confirm **Reset demo** only in this disposable home. Sign in again, check 1 June at 06:00 and verify the previous run was archived. Repeat from an equivalent fresh home with a distinct run ID.

**Stop conditions** — If the recommended work lacks support, the act-by date is absent or outside 11–15 June, preparation would start late, or a capacity or resource check fails, pause the booking branch and record the reason. Preserve the failed run for investigation. Never backdate approval or change a forecast to fit the exercise.

Stop the isolated demonstration after the run.

```powershell
.\.venv\Scripts\aimi.exe demo stop --home .artifacts\june-presenter-a
```

## Check the other endings

Use an independent start for each alternative. Retain the original method and feed settings.

- **Delayed entry** — Repeat the replacement but let time reach noon before recording it. Keep the actual end and check at 11:00. Confirm separate recording and effective times, a single return to availability and the later evidence checkpoint.
- **Inspection only** — Choose the inspection alternative with a reason, verify no kit is consumed, and record inspection from 08:00 to 09:00. The original wear should persist. A fresh abnormal reading should return the same alert to Acknowledged with Follow-up Required.
- **Unattended** — Continue the original warning without scheduling any service. Capture the threshold crossing and verify the alert ID stays the same.
- **Qualified model** — Check the [qualification record](training.md) before an independent trained run. Record the active revision, actual measured ranking, first alert origin and any corroboration by 8 June. A known pattern needs three eligible checkpoints eight operating hours apart. Continue the feed between checkpoints. Preserve whichever warning arrived first. Do not infer a temperature contribution from the scenario. Record a blocked check when the required qualification is unavailable.

## Repeat the service checks from PowerShell

Use fresh output directories. Each invocation provisions a new June database and exercises the HTTP routes, API-only feed client and worker in process. The script takes separate database snapshots at the decision point and before entering the delayed completion. It asserts archive integrity after reset. No running demo is required.

```powershell
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -m pytest -q backend/tests/test_alerts.py backend/tests/test_jobs.py
.\.venv\Scripts\python.exe backend/tests/june_journey.py .artifacts/june-a
.\.venv\Scripts\python.exe backend/tests/june_journey.py .artifacts/june-b
.\.venv\Scripts\python.exe backend/tests/june_compare.py .artifacts/june-a .artifacts/june-b
```

Inspect `evidence.jsonl` in each run and in its `replacement`, `delayed`, `inspection` and `unattended` directories. The comparison verifies independent run IDs and matches fixture digests, the forecast trajectory, window checks, allocations, effective and recorded service times, verification, downtime figures and threshold timing. It excludes generated record IDs and wall-clock differences.

## Findings and handoff

Two local formula runs produced the same business values. The frozen fixture digest starts with `3d23f55d35e5` and the script digest with `8a4826c6239b`. These are observations from the service checks. A presenter should record actual UI observations separately.

| Check | Observed in both runs |
| --- | --- |
| First Watch | 4 June at 16:00, sequence 11. Detected change began at noon. Statistical method with no active model. |
| High-load evidence | Vibration 3.107 mm/s exceeded the 2–3 band. Pressure 209.29 kPa and temperature 64.77 °C stayed in their respective 200–220 and 60–70 bands. |
| Supported decision | 10 June at 08:00, sequence 28. Remaining hours 51.48 / 55.16 / 57.44, act by 14 June. |
| Windows | 9 June passed and below minimum. 11 June feasible with zero spare vehicles above minimum. 16 June too late. |
| Replacement | Resolved 11 June at 16:00 after five healthy readings. Three hours observed, seven hours estimated avoided. |
| Noon entry | Effective end 11:00. Resolved 12 June at 08:00. |
| Inspection | Follow-up required 11 June at 10:00. |
| Unattended | Maintenance threshold 17 June at 08:00, sequence 49. |
| Reset | Original run verified in archive and original fixture digest restored. |

Both Wave 3 candidates were blocked for L01. The controlled test `test_confirmation_orders_and_replay` supplies detector scores to exercise statistics-first and classifier-first order, three checkpoints, duplicate delivery and one alert. A trained L01 demonstration, browser playback and independent presenter sign-off each require separate evidence.

For the handoff, record one row per pause for each run and attach any discrepancy to its run and checkpoint. Separate observed differences from expected changes to generated identifiers and wall time.

| Presenter and run | Step and role | Site clock and update time | Processed sequence | Method and evidence IDs | Observed result or hold reason |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

## Operator reference for other findings and follow-up

All paths below are relative to `/api/v1/pm`. Use the signed-in role for each operation. When a version changes while a form is open, refresh it and compare the evidence before submitting a new decision.

| Task | Where to look | What to check |
| --- | --- | --- |
| Prioritize | Alerts · `GET /alerts` | Filter by group, owner, urgency or state. Default score is three times time pressure plus twice the effect on availability plus operational importance. A missed deadline or breached threshold forces Urgent. Review dates, first missed obligations and increases in urgency remain visible. |
| Investigate | Alert details · `GET /alerts/{id}/recommendations` | Compare versions, recorded observations, uncertainty, gaps and alternative explanations. An unclassified warning supports an inspection. A provisional cause still needs its listed check. |
| Approve | Alert details · `POST /recommendations/{id}/decisions` | Confirm the action, duration, parts, skills and owner. Give a reason for choosing a different option. Review a superseding recommendation before approving it. The original approval remains linked to its evidence. |
| Assign and execute | My jobs · `GET /jobs?assigned=me` and `GET /jobs/{jid}` | The planner assigns the technician. The assigned technician starts and completes the job. Record what actually happened, including inspection alone, a different condition, no issue found or an unverified finding. Keep unknown costs blank and enter a shared expense only once. |
| Correct a finding | Job details · `POST /jobs/{jid}/completion-corrections` | Select the latest completion. Supply the updated finding or check with a reason. Keep the effective interval, work type and original cost lines. Earlier versions remain visible. |
| Review the outcome | Job details · `POST /jobs/{jid}/outcome-overrides` | A failed check or abnormal reading requires follow-up on the same alert. Missing checks keep verification open. A planner with schedule confirmation permission can record an override with a reason. Keep the recorded evidence with the decision. |
| Close or link | Alert details · `POST /alerts/{id}/close` | Choose confirmed resolution, expected behaviour, duplicate or other. For a duplicate select a distinct original alert in scope. For other provide a note. Later recurrences retain the link to the earlier issue. |

For **M03** record the calibration reference, inspector, both deviation values in the profile unit and check time. For **M04** record the sample ID, observed Q, unit, disposition and time. An outstanding disposition leaves the check pending.

For **A04** or **N05**, record the subsystem self-test on the applicable component using `POST /components/{cid}/subsystem-status`. Supply the observation time, check ID, status and reason. Link the returned event ID and the same self-test reference and time to the completion. To correct an event, identify the superseded event in a new entry. Read `GET /components/{cid}/subsystem-status` with an offset-qualified `as_of` time to inspect what had been received at that instant. A report older than 24 synthetic hours becomes Unknown and retains its source. The parent asset has its own availability record.
