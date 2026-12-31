# From a warning to verified work

Use the navigation links to open **Alerts**, **Schedule**, **Planning inputs** or **My jobs**. Tab and Shift+Tab move between controls. Enter follows links and confirms a focused button. Escape or Cancel dismisses an idle editor. At narrow widths the navigation scrolls horizontally. The **Skip to content** link bypasses navigation.

The demonstration uses Asia/Kolkata time. Use the synthetic clock for effective work times. Observation time describes when something happened, while recording or receipt time describes when it reached the system. A failed refresh leaves the last authorized view marked with its update time. A first-load failure shows no equipment values. Check access and refresh before retrying. If the session expires, sign in as the same user with the same access and reopen the same editor to recover a draft. Explicit sign-out clears drafts.

## Review a warning

1. In **Alerts**, choose **Active** for open, acknowledged and planned alerts or **Closed** for past work. Choosing a priority updates the list immediately. Use **Filters** for a group code, owner or active state and choose **Apply filters**. Select an alert to preview its next action or closure reason. Expand **Ranking reasons** to see how time, availability and importance affect its priority.
2. Choose **Open alert** in the preview or use the arrow beside a row. Review onset, first detection, later confirmations and revisions in the detection timeline. The recommendation includes the suspected condition, evidence gaps, alternatives, timing, interruption estimate and confirmation check. Follow a signal link to open the corresponding observation interval. Browser Back returns to the alert, and **Back to alerts** preserves the worklist filters.
3. A planner can use **Manage alert** to assign a group-authorized owner, set the next action and review date, and acknowledge the alert. **Review action** shows the named work and owner. A different action requires an override reason. Approval creates a planned job. Confirmation of a service window marks the alert Planned.
4. Use the comparison selector to see older evidence, including versions used for an approval. A newer recommendation while a decision is open requires a comparison and another selection. The job retains its approved action and evidence.
5. Use **Close alert** when appropriate. A duplicate needs a distinct original in the same group. Other requires a note. Choose **Confirmed resolution** after a resolved outcome has been checked.

## Schedule a job

Open **Schedule** and select a job in the equipment calendar, the review list or the unresolved and provisional list. Use **Assign technician** to select a technician separately from the owner. The same assignment control is available on the planned job.

**Compare windows** shows each interval, proposed finish, window boundary, added downtime, minimum margin and each value checked. Review preparation, act-by date, earliest crossing, crew minutes, part quantities and commitments. Missing evidence is unconfirmed. An unresolved plan has no feasible choice. A planning user can reserve parts and crew for a candidate before confirming it. Booking repeats the checks and reserves supply atomically. An exception requires a written reason and cannot substitute for physical parts or crew.

**Reschedule** records a new reason and revision. A review flag leaves the approved date in place. Compare again if the plan changes or a reservation is lost. A compatible shared stop lists the eligible work for that equipment and interval. Confirm it once for the listed jobs.

Use **Planning inputs** to add or edit service windows, downtime, commitments and availability minima. Choose a scope for a minimum or a commitment. A named asset covers one commitment place. Select equipment under **Planned usage** to inspect existing periods or add a non-overlapping usage plan. Changes may flag an existing booking for review.

## Execute and verify

1. **My jobs** starts with the technician's assignments. Choose **All visible jobs** to read other permitted records. Only the assigned technician can start, complete or correct a job.
2. **Start job** records the actual start. Use **Complete job** to record a later end, finding, work and actual work type. Use the real intervention end even when recording late. Leave unknown amounts blank. Zero records a known zero. Enter amounts in INR and labour in minutes. Use the shared-stop option only for charges covering the entire stop.
3. Select **Include check evidence** if a check is ready. Use a reference and result for a general check, the reference, deviations and inspector for M03, or sample ID, measured Q and disposition for M04. A04 and N05 use the recorded self-test reference. An authorized recorder can add or correct subsystem evidence in equipment or job details. The recorded status, current freshness and parent availability are separate. Evidence older than 24 synthetic hours gives an unknown current subsystem state.
4. **Review work** presents the effective interval and finding before confirmation. **Correct finding** appends a new version with a reason when new evidence arrives. It preserves the original work interval, action and costs.
5. Review the before-and-after values, sample count and check evidence. A failed check or new abnormal evidence requires follow-up. A successful check alone leaves the outcome awaiting evidence. When the required healthy samples and checks are present and warnings have cleared, the outcome can become Resolved. A planner can record an override with a reason. Follow **View alert** to review closure or follow-up.

## Rehearsal in a disposable home

The standard browser suite includes reviewer failure handling and planner validation. The additional June cases change the prepared run. Choose `parts` to include the recorded charge and leader review. Choose `yes` for a technician leaving all amounts unknown. Start each case or browser project in a fresh directory on a free loopback port. After the production build, run these commands from the repository root in PowerShell with the project interpreter activated.

```powershell
$env:PYTHONPATH = 'backend;backend/tests'
$env:AIMI_TEST_HOME = Join-Path (Get-Location) ('.artifacts/' + [guid]::NewGuid())
$env:AIMI_TEST_PORT = '19785'
python -c "import os; from pathlib import Path; from june_journey import Journey, demo; h=Path(os.environ['AIMI_TEST_HOME']); h.mkdir(parents=True); demo.prepare(h); Journey(h,h/'demo-accounts.txt').decision_point()"
if ($LASTEXITCODE -ne 0) { throw 'Could not prepare the June run.' }
python -m aimi.cli.main demo start --home $env:AIMI_TEST_HOME --port $env:AIMI_TEST_PORT
if ($LASTEXITCODE -ne 0) { throw 'Could not start the isolated services.' }
try {
    $env:AIMI_JUNE_BROWSER = 'parts'
    $results = Join-Path $env:AIMI_TEST_HOME 'results'
    npm.cmd --prefix frontend run e2e -- maintenance.spec.ts --project=chrome --grep June --output=$results
    if ($LASTEXITCODE -ne 0) { throw 'The June browser checks failed.' }
} finally {
    Remove-Item Env:AIMI_JUNE_BROWSER -ErrorAction SilentlyContinue
    python -m aimi.cli.main demo stop --home $env:AIMI_TEST_HOME
}
```

The setup advances the local worker to the 10 June 08:00 decision point and stops if the fixture checks fail. The browser test uses three independent sessions. It drives the feed through its control API and submits operational decisions through the browser. Keep generated credentials, the database and browser output in the private disposable directory.

### Verify the impact with a leader

1. After the planner books 11 June, open **Readiness** as the leader. Check the projected count for the day and the minimum. Compare the current count before, during and after the technician's work.
2. For the charged case, the technician enters 1,250 INR in **parts** and adds check evidence in a correction. After closure, the planner opens **Cost impact** and creates a new breakdown assumption for Fleet North logistics vehicles. Use 600 minutes. Leave unknown rates and other amounts blank. Select only LV-07 and save the comparison for 1 through 30 June 2026.
3. As leader, open the saved version under **Cost impact**. Verify the period, equipment, single parts charge and downtime labels. The measured outage is 180 minutes. An assumed 600 minutes minus those 180 minutes gives an estimated 420 minutes, or seven hours, avoided. The monetary comparison remains partial.
4. Open **Decision history** and filter by LV-07, the job code and `job.corrected`. Check the reason and the link to the superseded completion.

## Browser checks

The Chrome 159.0.8154.113 checks used 1366 × 768, 683 × 384 for the 200% reflow equivalent, and 320 × 768. The narrow viewport simulates reduced layout space. The fixture watches for page errors, console errors, unexpected error responses, external requests and records in local or session storage. Failure tests intentionally interrupt requests. The component suite also checks lost assignment, invalid intervals, stale decisions, missing stock, profile-specific evidence and correction payloads.

| Role | Keyboard path and observed behavior |
| --- | --- |
| Reviewer | Enter on Alerts, Schedule and My jobs. Each queue showed a cold error when the request was blocked, then loaded after Refresh. On a blocked refresh it retained the prior authorized results with a warning. No planning or execution actions appeared. |
| Planner | Enter on Planning inputs, choose each category and try to save an incomplete entry. Missing fields and a reversed interval kept the entered note. Cancel and Escape dismissed editors. Back returned to planning inputs. |
| Planner and assigned technician | Follow the alert and its reading link with Enter, return with Back, acknowledge, approve, assign, compare and book. Start and complete the job from My jobs, then add check evidence with a correction. During one run a worker assessment changed the version first. The server returned a conflict, the check and reason stayed in the editor and confirmation was disabled pending review. |
| Leader in a separate session | In Readiness, 11 June projected 8 available against 8 required. The current count changed from 9/10 to 8/10 after the feed reported the stop, then returned to 9/10. Expanding the parent records showed LV-07 healthy with 180 minutes recorded. Opening the saved comparison showed the single charge and estimated time difference. Filtering Decision history by tag, job and correction returned one entry with a reason and a link to the superseded record. |

The June database checks found one booking and a three-hour service interval on 11 June from 08:00 to 11:00 local time in each run. Each retained two completion rows. The unknown-cost run had no charge. The charged run retained one parts line of 125,000 paise after correction. Its saved comparison covered LV-07 alone from 1 through 30 June. It recorded 180 observed minutes, a 600-minute assumption, an estimated 420-minute difference and no monetary difference value. Outcome history progressed from Awaiting Evidence to Resolved at five healthy samples. A planner closed the alert for confirmed resolution. SQLite integrity returned `ok` and the foreign-key check found no violations.
