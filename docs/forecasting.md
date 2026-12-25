# Anomalies, remaining hours and intervention timing

All information in these screens comes from synthetic equipment. Hours and dates are estimates for the demonstration. An observed threshold crossing is a separate operational event. A pattern match is provisional evidence and still requires an inspection.

## Read a component

Sign in as a planner, technician, reviewer or leader with access to the parent group. Open an asset and select a component. The equipment history gives the raw values and times that support a change. The forecast history lets you compare issue time, consumed hours, method, coverage, driver, sensitivity range and deadlines.

The service uses the following routes under `/api/v1/pm`.

| Request | Access | Result |
| --- | --- | --- |
| `GET /components/{cid}/forecasts` | Scoped `pm.asset.read` | Newest-first revisions, anomaly IDs, local timezone and current usage plans |
| `GET /anomalies/{id}` | Scoped `pm.asset.read` | Original onset, detection, issue group, first method and result ID, current severity and ordered history |
| `POST /assets/{aid}/usage-plans` | Scoped `pm.planning.manage` | An accepted plan, with reassessment queued in the same transaction |

Use `limit` from 1 to 200 and the returned `next_cursor` on the forecast endpoint. Unknown and inaccessible IDs both return 404. Use the session cookie, CSRF header and one idempotency key per plan command. Send inclusive site-local dates in the form below.

```json
{
  "from_date": "2027-01-01",
  "to_date": "2027-01-31",
  "daily_usage": 8,
  "is_reliable": true
}
```

A plan must use 0 through 24 hours per day, and its dates cannot overlap another plan for that parent. The fixture already includes an operating schedule. Review its last date before adding a new interval. The server reports overlap on `from_date`. A retry with the same key and body returns the original result. A different payload under that key fails with 409. Refresh after the worker reports completion.

## Follow a warning

The statistical detector uses the matching operating band in priority order. Master conditions may specify exact context values or inclusive numeric limits such as `temperature_min` and `temperature_max`. An unsupported measurement remains visible with a reason. Startup uses its own allowance, stopped intervals contribute no comparable operating points, and each steady load has its own expected band. The L03 high-altitude case shifts the bands and thresholds by the same two synthetic points.

Distance outside the band divided by its width is zero inside the band. Four of the latest five steady observations must deviate. Three of five suffice for each of two channels in the same issue group with matching timestamps. A median distance of at least 0.5 is Critical. A smaller persistent deviation is Watch. Reaching an applicable raw limit is immediately Critical, including on the first sample.

Read the time of first unbroken deviation separately from first confirmation. Worsening and improvement preserve the episode and its original evidence. Later methods can corroborate it. The detector keeps independent issue groups separate. Five healthy observations on the contributing channels and clearance of active trained warnings allow inactivity. Resolution requires explicit alert closure in the later maintenance workflow.

## Interpret hours and dates

The formula uses the latest 20 to 72 steady readings in one service epoch with matching units, finite values and strictly increasing cumulative operating hours. Duplicate usage makes the trend ineligible. It subtracts the healthy load offset from the value and applicable limit. The level is the median of the last five comparable readings. SciPy computes Theil–Sen bounds at 80% confidence. Directional velocity must remain positive above the configured epsilon even at the slow bound. The fastest, central and slowest slopes give early, expected and late hours. These are sensitivity bounds. Only a separately qualified and calibrated model may carry a prediction coverage claim.

A current observed crossing gives three zero bounds and requires immediate inspection. A zero estimate without an observed crossing asks for a timing review. Otherwise the earliest eligible lower bound wins, breaking ties by component signal ID. All three hours come from that same driver. Missing coverage stays visible even when another channel provides a valid forecast. An unavailable forecast supplies a reason and inspection action.

Calendar conversion consumes reliable shifts from 06:00 in the site's timezone, including just the remaining part of a shift already underway. Zero-use days contribute no hours. Unknown or exhausted use leaves the affected date empty and preserves its hours. The early display date rounds down, the middle to the nearest planned day and the late date up. The conservative finish instant retains the interpolated time. Apply preparation lead to the early date once. A tighter independent formula deadline remains visible alongside a retained model forecast. Preserve prior overdue obligations when a new version arrives.

For a 120–180 hour estimate issued at the start of 1 March with five preparation days, daily usage of eight hours gives 16–24 March and an 11 March act-by date. At sixteen hours per day the corresponding dates are 8–13 March and 3 March. The booking consumer can call `aimi.pm.calendar.timing` to check preparation, start and finish separately.

## Processing and recovery

The worker evaluates only measurements observed and received by a decision cutoff. On a committed feed batch the existing `pm.batch` handler performs the time sweep over each intermediate hourly cutoff, including silent intervals. It advances the processed checkpoint after all stages succeed. Manual readings, delayed reports and usage changes enqueue `pm.reassess_component`. The same transaction-level adapter is available for future completion workflows. A prior-epoch delayed observation receives historical audit evidence without restoring the old trend. Model scoring and independent trend fits are prepared on the worker's read snapshot. The write step fences stale inputs and commits results, assessment history, the asset projection, scoped notices and task completion together.

If a stage fails, the previous successful assessment and its timestamp remain visible. The worker retries under its lease and the asset reports a failed reassessment if the task exhausts retries. Check `GET /health` and the local worker log. Reassess after correcting the cause. The next feed reservation waits for the processed checkpoint. A projection integrity check is available through `aimi rebuild-projections --check`.

## Acceptance evidence and boundaries

Run the focused suite from the repository root with the locked Python environment.

```powershell
python -m coverage run --branch -m pytest -q backend/tests/test_forecasting.py backend/tests/test_forecast_pipeline.py
python -m coverage report --include="*/pm/detection.py,*/pm/forecasting.py,*/pm/calendar.py"
python -m pytest -q "backend/tests/test_simulator_api.py::test_hourly_reconciliation_backpressure_and_pause[4]"
```

| Issue | Automated checks |
| --- | --- |
| #27 | Startup and stopped exclusions, aligned 3/5 and 4/5, exact Critical boundary, multiple groups, priority and altitude contexts, onset, worsening, inactivity, reactivation, novelty refinement and protected reads |
| #28 | Rising and falling directional examples, 19/20 and 72-point caps, nonfinite and reversed triples, immediate breach, intact driver selection and batched versus individual SciPy results |
| #29 | March example, partial and overnight shifts, zero or unreliable utilization, exhausted schedules, preparation and finish checks, overlap races, retries, version history and overdue retention |
| #30 | Observation-order replay, old service evidence, atomic rollback, stale computation rejection, retained failure state, intermediate crossings, silent intervals and a 4× feed reconciliation |

The focused implementation run passed all 17 cases. Branch collection covered 18 of 18 detection branches, 36 of 36 forecasting branches and 32 of 34 calendar branches. The two uncovered calendar paths guard the end of the representable calendar. A separate seeded 4× reconciliation check passed. A subsequent three-batch June worker measurement at eight hourly slices per batch took 3.153, 2.123 and 2.848 seconds for computation and persistence. These measurements exclude transport, fixture preparation and browser rendering.

The pipeline exposes separate recommendation, urgency, schedule-review and verification callbacks. Their production consumers, alert closure and booking exception approval belong to the later alert and maintenance wave. Formula validation and a successful simulator batch do not establish trained-model qualification or end-to-end laptop throughput.
