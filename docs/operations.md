# Readiness, cost impact and decision history

All operational information in this demonstration is synthetic. Dates in the projections and comparisons are inclusive site-local dates. The demonstration sites use India Standard Time. HTTP instants are UTC. Sign in with the relevant scoped account before opening a screen. The server checks the current grant on each request, including retries and reads by identifier.

## Readiness

A leader, reviewer or planner with equipment read access can open **Readiness**, choose an asset group, site, fleet or equipment type and apply a date range of 1–366 days. Choose **Show population** to focus the results. Open **Parent records and subsystem checks** and follow a tag to reconcile the denominator against equipment. Numbers change on a refresh. The selected population survives a refresh and a change of range within the same grouping.

- Current availability comes from the last recorded parent status at the synthetic time. Its source time and the time of the condition assessment are separate. Seven available plus two unavailable plus one unknown is 7/10 or 70%. Empty groups have no percentage. An alarm alone does not change availability.
- Each parent counts once. On the aviation fixture use the aircraft group to exclude ground support. On the marine fixture N01 and N03 share one vessel. A04 and N05 have separate denominators of applicable parents. A missing check or an observation older than 24 synthetic hours leaves the subsystem unknown. Check the prior record and its age before arranging work.
- **Daily capacity** uses site-local midnight boundaries. Available parents and recorded returns by the start of the day count if they have no booking or outage intersecting that day. Unknown and open-ended unavailable parents stay out. Multiple jobs on one parent remove it once. Commitments show separately. Missing or hidden minima are unknown. For overlapping applicable minima the largest applies.
- The striped segment identifies available parents whose early date falls on or before the day and whose affected component still needs a booking. When both estimates exist the earlier date applies. A booking on another component leaves that risk visible. The table gives the same counts without relying on colour. The two shortfalls are the nonnegative deficits against the minimum before and after exposure. Press the date button in the table to show interventions and contributors for that day. Press it again to return to the full period. The contributor list ranks each parent by the number of shortfall days and links affected work. An asset can have booked work and a separate outstanding need.
- Recorded downtime comes from the latest completion revision, clipped to the range and merged by parent. A parent with zero recorded minutes may still have upcoming work. Use the schedule to examine a proposed change before booking. Proposals leave the current record untouched.

On the June fixture North starts with 9 of 10 available against a minimum of 8. Removing LV-07 on 9 June while LV-04 is out leaves 7. The same proposal on 11 June leaves 8. Availability during service changes on the actual stop and return records.

## Cost impact

1. A planner with cost adjustment access opens **Cost impact** and selects **New assumptions**. Choose the scope and equipment type, enter a name, and choose breakdown or fixed interval. Use whole minutes and nonnegative amounts. The demonstration uses INR and stores paise as integers. A blank amount means unknown. Enter zero only when the cost is known to be zero.
2. Enter assumed downtime, labour and rates, parts and other charges. Projected substitutions apply only when the corresponding planned work has no recorded line. Save a reason with each version. To change the rate, **Revise selected version** and supply a fresh reason. If a concurrent revision wins, reload and compare its values before trying again.
3. Choose a version, select matching assets, and apply a common period of 1–3,660 days. **Calculate** gives a live result for an authorized reader. **Save comparison** creates a dated snapshot for the planner. Reopen that snapshot to see the original assumptions and inputs even after a revision, rate change or new work. Recalculate to include changes.
4. The breakdown assumption is one event per selected parent in the period. Fixed-interval estimates start on day one and repeat after each positive interval. These are illustrative assumptions. Recorded work replaces the booking duration. Intersecting intervals on one asset count once and simultaneous stops on distinct assets count independently. Lines recorded against a shared stop apply once. Missing inputs remain visible. A partial total sums known amounts and the cost difference stays unavailable if either side is partial.
5. Both differences are **estimates** computed as alternative minus planned. Two overlapping two-hour jobs on one parent compared with an eight-hour breakdown give six hours estimated avoided. Three recorded hours versus ten assumed give seven. A negative difference favours the alternative. Inspect cost and time independently.

## Decision history

With the history permission, open **Decision history**. Filter by asset tag or ID, job code or ID, actor or action substring. Apply filters, open **Compare previous and new values**, and use **Older entries** or **Newest entries**. Entries run newest first. Read the real recording time separately from the synthetic event time. A decision can refer to an earlier observation.

Use the job filter to follow the originating alert, recommendation, decision, initial booking and any reschedule. Compare the dates, actor and reason. Open the job to inspect its findings and corrections. Earlier records and reasons remain in the history. Corrections are submitted on the source job by an authorized user. A reset starts a new operational run. Retain the restricted archive reference from the reset workflow for earlier evidence. The export placeholder is reserved for the reporting phase.

Use Tab and Shift+Tab to navigate, Enter to open links and apply filters, and Space to toggle checkboxes and summaries. After a failed first request use **Refresh**. A refresh failure labels previous results as stale. Avoid decisions from stale figures. Losing a grant removes access to the affected records.

## API

All paths are relative to `/api/v1/pm`. See the [versioned OpenAPI document](../backend/openapi.json) for request bodies, errors and parameters. Use the same authenticated session, origin, CSRF header and unique idempotency key as the other planning commands. Reuse a key only for an identical retry.

| Operation | Access and meaning |
| --- | --- |
| GET `/readiness` | Equipment read. Group with `by=group\|site\|fleet\|type` and select a visible ID with `filter_id`. |
| GET `/readiness/projection` | Equipment read. Supply `from` and `to` as YYYY-MM-DD and optional grouping and filter. |
| GET and POST `/cost-assumptions` | Read authorized versions and assets. A planner writes a new version, passing `prior_id` for a revision. |
| GET and POST `/cost-comparisons` | Read saved results or calculate from an assumption ID, unique parent IDs and dates. Setting `save` requires cost adjustment access in that group. |
| GET `/history` | History read. Optional `actor`, `action`, `job`, `asset`, `cursor` and `limit`. Each page and its total are scoped. |
