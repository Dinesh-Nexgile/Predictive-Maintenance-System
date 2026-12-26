# What-if plans and resources

## Compare a plan

Open **What-if planning** as a planner. Choose **New option**, enter a name, select the equipment group and set an inclusive period of up to 366 site days. Include both the approved stop and the proposed stop. Choose one cost assumption version per equipment type where available. Missing estimates remain visible beside a partial subtotal in INR.

Select a change, fill its fields, then use **Add change**. Repeat for each difference. Remove an entry to replace it. A job date comes from an existing approved booking and a service window or downtime period for the same asset. Minimums replace the group minimum only on the selected days. Commitments specify the group or one item of equipment. Crew capacity is an absolute number of minutes for a site, skill and day. A saved option keeps its group, so create a separate option to switch groups.

Use **Save option** and **Evaluate**. Compare daily available equipment, minimums, shortfall days, commitments, late work, other conflicts, downtime and cost. Both sides use the same assumptions. Return to **Saved options** to reopen it. A changed booking, forecast, cost input, supply or other planning dependency marks the result **Out of date**. Review the new inputs, amend the option if necessary and evaluate again.

**Apply job dates** lists every affected booking with its current and proposed times. Confirm the list and enter a reason. Any failed check cancels all moves. Cancellation, saving and evaluation leave the approved plan intact. A minimum-only or other assumption-only option has no apply action. Update the official minimum or commitment in **Planning inputs** and regular crew capacity in **Resources**.

## Manage supply

Open **Resources**. Select the group, site, part, skill and date range, then choose **Show demand**. Without a date filter the range begins at the demonstration clock. The table separates parts in units from crew in minutes. Confirmed quantities include active reservations. Potential requirements use the recommended action for a forecast without a job and do not reduce stock. Check the work basis for dates inferred from a shift, scheduling window or deadline.

Expected deliveries can cover a date provisionally. They become on-hand supply when received. Review the shortage, visible competing jobs, order date and available alternatives. An unreliable or missing lead time has no calculated order date. A constraint outside your scope hides related external identities and quantities. Use **Review schedule** to inspect or reschedule the job. A suggested move or transfer never changes an assignment automatically.

Planners can create or edit stock, expected deliveries and crew availability. Leave the receipt time blank until delivery. Recording receipt increases stock once. Choose **Reserve** on the job to confirm coverage, or **Release** beside a reservation to free it. A delayed delivery, lower crew capacity or release may flag a booking for review. Refresh after a competing edit. Review the updated record before retrying with the preserved draft.

## API and QA

The base path is `/api/v1/pm`. Read access uses `pm.asset.read` in the relevant group. Commands require a session, CSRF header and idempotency key. Send a quoted version in `If-Match` for option edits, evaluation and application. Retrying an identical command with its original key returns the existing result.

- `GET /plan-options` includes scoped equipment and change choices. `POST /plan-options` creates a draft. `GET /plan-options/{id}` returns the current state and version. `PATCH /plan-options/{id}` clears prior evaluation evidence on edit.
- `POST /plan-options/{id}/evaluate` accepts an empty JSON object. Saving and evaluation require `pm.plan.edit`. `POST /plan-options/{id}/apply` requires `pm.schedule.confirm`, the exact list of `approved_job_ids` and a `reason`. A changed input returns HTTP 409 with `PLAN_OUT_OF_DATE`. A booking that fails current scheduling checks returns HTTP 409 with `PLAN_CONFLICT`.
- `GET /resources/demand?from=YYYY-MM-DD&to=YYYY-MM-DD` and `GET /resources/conflicts` accept optional `asset_group_id`, `site_id`, `part_id` and `skill_id`. Supply, reservation and release commands use the existing `pm.planning.manage` routes.

Run `python -m pytest backend/tests/test_options.py backend/tests/test_options_june.py backend/tests/test_demand.py backend/tests/test_scheduling.py` from the project environment. The June regression uses the seeded land calendar with an explicit test job and forecast for deterministic scheduling. It is independent of the end-to-end feed journey. The Angular component tests are in `frontend/src/app/pm/options.spec.ts`. Browser checks are in `frontend/e2e/options.spec.ts` and use real authenticated services.


## Focused verification, 26 December 2026

| Check | Evidence and result |
| --- | --- |
| Planning API | Four tests passed on disposable SQLite. The fixtures covered all four overlay types, forecast staleness, role and data validation, disputed versions, exact retry and a second job losing crew. The failed apply left the original booking, allocations, revisions, audit, events and evaluation rows unchanged. |
| June calendar | One test passed. On the seeded land calendar an explicit approved 11 June pump job and test forecast with a 13 June act-by date produced 7 available against a minimum of 8 on 9 June and a late job on 16 June. Both evaluations retained the 11 June booking. This fixture does not measure the live model's forecast. |
| Resources API | Five tests passed. They covered a two-client race for one kit, delayed delivery with a subsequent feasible move, uncertain lead time, shortages, hidden competition, release and potential work without double counting. |
| Angular components | Four tests passed in the options suite. They checked unavailable pricing, readiness, forecast separation, generic conflicts, read-only controls and stable shift identities. |
| Chrome 159.0.8154.113 | The planner and reviewer checks passed at 1366 × 768, 683 × 384 and 320 × 768. The keyboard path used Enter for navigation, editor controls, save, evaluate, cancel, reopen and refresh. The reviewer had no planner commands. Each role recovered from a failed first load and displayed previous data after refresh failure. The fixture checked layout, accessibility, console errors, external requests and browser storage. |

These are focused results. Keep the suite's logs and any outstanding browser or service failures in the release evidence.
