# AIMI Predictive Maintenance demo guide

## Start with this explanation

> AIMI helps maintenance teams decide what to inspect, when to schedule a repair, and how to verify the result. It reads sensor data from land vehicles, factory equipment, aircraft, and vessels. When the evidence shows a concerning change, it explains the warning and estimates the remaining operating hours when it has enough data. The planner chooses the work and books a feasible window. The technician records what was done. The team then checks fresh readings, availability, and the decision history to see what actually happened.

Select one asset, follow one warning, show one maintenance decision, then show how the team checks the outcome. Keep the same asset tag and component on screen as you move between pages.

## How the application works

| Step | What the system does | What to point out |
| --- | --- | --- |
| 1. Collect readings | The local simulator or Playback feed produces readings. Each observation belongs to a specific asset, component, sensor, time, and operating context. | A vehicle or aircraft is a parent asset. A pump or avionics unit is a component. Vibration, temperature, and pressure are examples of sensor channels. |
| 2. Assess condition | The system compares readings with the expected band for the current operating conditions. It distinguishes persistent drift and measured limit crossings from isolated changes. Qualified models can also classify supported patterns. | A higher reading can be expected under heavier load. Show the trend, expected band, operating limit, and any data gaps. |
| 3. Estimate remaining life | With enough comparable evidence, the system estimates the operating hours until a threshold crossing. A reliable usage plan can translate those hours into calendar dates. An eligible forecast can produce an **act-by** date that allows for preparation. | Point to early, expected, and late estimates. An estimate of 100 operating hours takes about 10 days at 10 hours of use per day before accounting for idle days or preparation. |
| 4. Decide and schedule | The alert ranks the case and links the evidence to recommended work. The planner acknowledges, reviews the action, assigns a technician, and confirms a window that fits the timing, parts, crew, commitments, and fleet minimums. | Approval creates planned work. Booking confirms the window and reserves resources. These are separate decisions. |
| 5. Perform and verify | The assigned technician records the actual start, completion, findings, and applicable check reference. Comparable readings after service support verification. | **Completed** describes the work order. **Resolved** describes the evidence after repair. Show the recorded outcome before closing the alert. |
| 6. Review impact | Readiness shows availability and projected shortfalls. Cost impact compares recorded or planned work with an assumed alternative. Decision history and exports show the evidence and who acted. | Quote recorded downtime and estimated savings separately. Use the same equipment, date range, and cutoff when comparing figures. |

The browser interface is built in Angular. FastAPI checks role and group access and serves the data. In Playback, the feed publishes readings, the background worker performs assessments, and SQLite stores the run, jobs, and decisions. The two operating paths have separate clocks and records. The application demonstrates this workflow with synthetic equipment, measurements, and limits. [System overview](../README.md) · [Forecasting and processing](forecasting.md) · [Platform operation](platform.md)

### Pick the right demo path

| Screen | Best use during the demo | How it behaves |
| --- | --- | --- |
| **Live monitoring** | Compare a healthy unit, gradual wear, recurring wear, and repair verification. | Follows a separate 40-unit local simulator with ten units per category. The main app scores incoming readings independently. Live alerts, jobs, and history stay in memory. A simulator restart clears the live run. Live jobs use the live simulation clock. |
| **Playback** | Inspect equipment, model results, and the repair workflow using a prepared dataset. | Loads or resumes a synthetic dataset. The page shows simulation settings, processed results, anomaly, remaining life, maintenance action, and repair evidence. Records feed the regular Schedule, Readiness, and Decision history pages. |
| **Supervised playback** | Show the complete approval-to-report workflow with a repeatable guided story. | An authorized planner starts a prepared single-domain journey and supplies separate technician sign-in and consent. The guided run uses the normal business checks, creates demo records, and can pause when review is needed. |

Use **Live monitoring** for a short, visual opening if you have rehearsed it. Use **Playback** to explain durable records, resource reservations, audit history, and reports. When you change between them, say, “I’m switching to the prepared Playback dataset now. It has its own equipment records and clock.” [Live simulator guide](../live-simulator/README.md) · [Supervised playback guide](playback.md)

## Prepare before you present

1. Open the [main application](http://127.0.0.1:19895/). Use the existing workspace data in `.artifacts/unified-playback`. If the application is stopped, follow [AGENTS.md](../AGENTS.md) and run the following from the workspace root in PowerShell.

   ```powershell
   .\.venv\Scripts\python.exe -m aimi.cli.main demo start --home .artifacts/unified-playback --port 19895
   ```

2. Prepare the accounts privately. The demo home contains `demo-accounts.txt`. Keep the password file out of the shared screen. Use separate browser profiles for Planner, Technician, and Leader or sign out before changing roles. Ordinary tabs in one profile share the sign-in.
3. Check the current dataset, playback state, and **synthetic time** first. Choose a single asset and a sensor chart you can open quickly. Use dates that include that synthetic run. Last updated and recording times can show the real clock while observations, repairs, and forecasts use site time, Asia/Kolkata.
4. If you want Live monitoring, start [Start Simulator.cmd](../live-simulator/Start%20Simulator.cmd) and check **Feed online** in the main app. Open the [standalone simulator](http://127.0.0.1:19915/) only if you want to show the data source beside AIMI. Keep Playback ready as the fallback.
5. Rehearse the exact job handoff, field values, and report range before presenting. A full supervised story needs a fresh, supported dataset and authorized accounts. Prepare that separately from work you want to keep. A confirmed reset archives the current run, replaces its working records, and signs users out.
6. Have a short backup route ready. **Equipment → Sensor history → Alerts → Readiness → Decision history** still explains the product when a new warning takes time or a forecast is unavailable.

### What is available in the saved workspace

The last saved state I inspected was **Aviation**, paused on **1 June 2026 at 14:00 IST**. It contains **five assets**: three Aircraft and two Support units. The Aircraft group has two Healthy and one Watch. The Support group has two Healthy. All five have recorded availability. There is a **closed A-04 alert** with a confirmed-resolution closure reason, and this database snapshot contains **zero Playback work orders**. It records **20 active model versions marked qualified**. Check the actual method on each assessment and the artifact status in Models before saying that a particular result used a trained model.

This saved state is suitable for a read-only presentation. Open **A-04**, select its avionics component, and then show **Alerts → Closed** and **Readiness → Aircraft → View details**. The closed alert and absence of a work order are facts about this saved run. Use a rehearsed Live or supervised story if you want to show a new job moving through repair. The app and simulator URLs were unreachable during this source and database review, so confirm that both pages load before presenting. The saved database was read without changing it.

## A 12-minute presentation you can deliver

| Time | Screen and action | What to say |
| --- | --- | --- |
| 0:00–1:00 | Sign in as **PM Planner**. Open the **Planner dashboard**. | “This is the planner’s starting point. It shows available equipment, active alerts, approaching deadlines, and work already in service. The planner can go directly to the most urgent decision.” |
| 1:00–2:00 | Open **Categories** and identify the active dataset. Open the matching **Equipment** view. | “We group equipment by domain. Each card identifies the component providing the displayed readings. A preview uses sample data. An active dataset provides the latest readings for its loaded equipment.” |
| 2:00–4:00 | Open the chosen asset. Select a component and **Sensor history**. Point to the trend and then open **Maintenance** or the linked alert. | “Here is the measurement behind the decision. This is the component and this is the sensor. The system checks the reading in the context of how the machine was operating. The warning tells us what to inspect and the forecast tells us the possible timing.” |
| 4:00–5:30 | Open **Alerts** and select the same issue. Show the detection evidence, **Act by**, and **Maintenance action**. | “The recommendation is an input to the planner’s decision. The planner can review its evidence, acknowledge the issue, and approve supported work.” For the saved A-04 case, use **Closed** and describe the record in the past tense. |
| 5:30–7:15 | Open **Schedule** and **Resources**. In a rehearsed run, compare two windows for the same job. | “One window can miss the required fleet minimum, overlap a commitment, or lack crew or parts. This is how the planner chooses a feasible window before booking.” On the saved run, show how the panels work without claiming A-04 has a booking. |
| 7:15–8:45 | Switch to **PM Technician → My jobs**. Open the assigned job in a rehearsed run, or show the assignment view on the saved run. | “The technician sees their assignments. They record what they found and what they did, with actual times and check evidence. The job can be completed while the system is still waiting for fresh readings.” |
| 8:45–10:15 | Switch to **PM Leader → Readiness**. Open the affected group and select a day. | “This answers whether the group can still meet its minimum while equipment is out. Recorded availability, projected capacity, and forecast exposure each answer a different question.” |
| 10:15–11:30 | As **Planner** or **Reviewer**, open **Decision history**. Expand a related entry and show **Compare previous and new values**. Open **Export a report** on Readiness if time permits. | “A reviewer can trace what evidence was available, who made the decision, and what changed. The report captures the selected groups and evidence cutoff.” |
| 11:30–12:00 | Return to the outcome or Readiness. | “The value is earlier visibility of problems, a repair window the team can actually support, and evidence that the equipment recovered.” |

**If you have only five minutes**, show Dashboard, one equipment sensor trend, the corresponding alert, and Readiness. Summarize the planner-to-technician handoff verbally. Keep the role and page guide below for questions.

### Optional live sequence

1. As Planner in [Live monitoring](http://127.0.0.1:19895/pm/live), filter to **Factory**. Compare **CNC-01** (healthy reference), **CNC-02** and **CNC-08** (wear in progress), and **CNC-06** (recurring wear). To show wear beginning from healthy readings, select a sensor on **CNC-05** and choose **Start gradual wear**. Use **CNC-06** for the repeat repair sequence.
2. Use **Speed up to 4×** if you rehearsed it. Watch for the confirmed warning, show the sensor trend and limit, then show **Estimated remaining life** and **View RUL history** when available. Explain **Forecast unavailable** by reading the displayed reason.
3. Select **Planner review** and read the automatic inspection. Choose **Assign work** and set the work type, priority and due hour. In the technician account, use **My jobs → Live assignments → Open assignment** to open the work order. Rotate the inspection model and select the flagged sensor to locate it. Review its last available reading, normal range and operating limit. Start the work, then submit findings, work performed and the check result.
4. In the planner account, open **Live monitoring → Technician reports** and select the same unit. Show the submitted findings and follow **Verifying** and the fresh-sample counter. Live waits for 72 steady readings after repair and excludes startup readings. Use **Confirm return to service** when the model recommends it. On a recurring unit, wear starts again after 36 operating hours following release. [Live operating steps](../live-simulator/README.md)

If you show the standalone simulator, keep one unit selected as you move through **Equipment** for its readings, **AI monitoring** for the evidence and life range, and **Maintenance** for its simulated work order. **Roles** explains who would act in the main application. The separate **Manual lab** lets you rehearse a sensor outage or repair with its own clock and fleet.

### Optional supervised sequence

For a clean, authorized run, **Factory M-01** is a straightforward bearing example. Say, “We’ll compare a production commitment with a feasible service window, then verify the repair.” Open **Playback → Supervised playback → Run settings** and confirm the target, mode, and eligibility. Use the named technician’s separate sign-in, check the run-specific consent, and start. Stop at **Evidence**, **Service window**, and **Verified results** to explain what the driver checked. In the documented factory rehearsal the group dropped from **5/5 to 4/5** during four hours of service and returned to **5/5** afterward. Treat those as rehearsal examples and read the actual result during the demo.

Other prepared stories are **LV-07 cooling pump** for Land, **A-04 avionics self-test** for Aviation, and **N-01 propulsion** for Marine. The **All equipment** fixture is useful for browsing or manual simulation. The guided journey uses an individual dataset. [Guided run setup and checks](playback.md) · [Recorded rehearsal examples](domain-rehearsal.md)

## Explain every role

The sidebar reflects the job each role usually performs. Actual permission checks use the grant and, for maintenance roles, its assigned asset group. Write actions such as completing a job also check assignment where applicable.

| Demo sign-in | Responsibility and authority | Show this in the demo |
| --- | --- | --- |
| **PM Planner** · `pm_planner` | Coordinates maintenance in assigned groups. Reviews and acknowledges alerts, approves actions, assigns and schedules work, manages planning inputs and resources, reviews cost assumptions, records fleet findings, and controls Playback. | Start on **Dashboard**. Show **Alerts → Review action**, then explain that **Schedule** confirms feasible dates and resource coverage. |
| **PM Technician** · `pm_technician` | Reads permitted equipment and the schedule. Starts and completes assigned work, records findings, actual times and checks, and can make a linked correction. | Start on **My jobs**. Show the original approved work beside **Work history** and **Outcome**. Use **Live jobs** for the separate live path. |
| **PM Leader** · `pm_leader` | Has read access in assigned groups. Reviews current availability, capacity, maintenance exposure, alerts, schedules, cost impact, and shared issues. | Start on **Readiness**. Open one group and explain whether planned work could take it below its required minimum. |
| **PM Reviewer** · `pm_reviewer` | Reads scoped evidence, decisions, model metadata, forecast outcomes, recurring issues, and reporting continuity. | Opens on **Alerts**. Go to **Forecast review** or **Decision history** and show how the conclusion links back to the original evidence. |
| **Platform Admin** · `platform_admin` | Manages accounts, grants, urgency settings, and master data. Reviews model qualification, can activate or roll back eligible registered versions, and can perform administrative dataset resets. | Start on **Users & roles**. Show a group-scoped assignment, then **Models → Inspect**. Leave activation and reset for a prepared administration exercise. |
| **Security Auditor** · `security_auditor` | Reads the administrative audit trail with its own global grant. Inspects recorded actors, actions, reasons, and changes. | Start on **Audit trail**. Filter by actor or action and expand an entry to show previous and new values. |
| **Ingest Service** · `ingest_service` | Integration identity for authorized readings and recorded availability. Runs the feed batch protocol. It has no maintenance sidebar and signs in to **My account** if opened in the browser. | Explain it while showing the simulation clock. Human operators make planning decisions while the service identity supplies the data. |

[Role permissions in the application](../backend/aimi/core/permissions.py) · [Sidebar and landing page logic](../frontend/src/app/core/navigation.ts) · [Account and scope guide](identity.md)

### Sidebar reference for the standard demo accounts

| Role | Pages in the sidebar |
| --- | --- |
| Planner | Dashboard, Live monitoring, Categories, Alerts, Equipment, Readiness, Continuity, Schedule, Planning inputs, Resources, What-if planning, Cost impact, Decision history, Recurring issues, Forecast review, Models, Playback. |
| Technician | My jobs, Live monitoring, Equipment, Schedule. |
| Leader | Readiness, Live monitoring, Equipment, Alerts, Schedule, Cost impact, Recurring issues. |
| Reviewer | Forecast review, Decision history, Recurring issues, Models, Equipment, Live monitoring, Alerts, Continuity. |
| Platform administrator | Users & roles, Settings, Master data, Models. |
| Security auditor | Audit trail. |
| Ingest service | My account via sign-in and the profile menu. |

## Page-by-page reference

### Operations

| Page | What you see and do | Why it helps |
| --- | --- | --- |
| **Dashboard** · `/pm/dashboard` | Planner fleet summary, active alerts, due-in-seven-days count, work in service, fleet maintenance outlook, priority work, sensor trend, and latest verified maintenance when recorded. | Helps the planner choose what to investigate first. |
| **Categories** · `/pm/categories` | Loaded dataset and Playback state, cards for Land, Factory, Aviation, and Marine, actual reading-source labels, and **Preview** or **View** links. | Helps the presenter distinguish the domain catalogue from the loaded assets and reach the relevant equipment. |
| **Live monitoring** · `/pm/live` | Live fleet filters, unit and sensor selection, trend, AI evidence, remaining life and RUL history, recent activity, live alerts and jobs. Planner and technician controls appear where authorized. | Shows an end-to-end change as the simulator sends fresh evidence. |
| **Equipment** · `/pm/assets` | Current equipment and other domain previews. Search by asset tag or filter by site, group, type, component, profile or method. See condition, driving component, assessment time, and availability. Preview catalogues offer **Compare readings**. | Finds the right machine and shows whether the issue belongs to the parent or a specific component. |
| **Equipment details** · `/pm/assets/:aid` | Open an asset tag. **Overview** gives condition and recommended work. **Sensor history** shows readings, ranges and gaps. **Maintenance** shows forecasts and work. **Technical evidence** links evidence to method and decision. Choose the component before interpreting a chart. | Explains the evidence behind a summary and gives the team one place to inspect an asset. |
| **Alerts** · `/pm/alerts` | Active and Closed lists, priority and filters, preview, ranking reasons, and a **Live alerts** link for monitoring. | Brings the highest-priority issues into one ranked worklist. |
| **Alert details** · `/pm/alerts/:id` | Open the selected alert. See the detected change, evidence and timeline, remaining-life range and act-by date where supported, recommendation, alternatives, technician report where available, and alert activity. Authorized users manage, approve or close it. | Shows why the team acted and what outcome supports closure. |
| **My jobs** · `/pm/jobs` | Assigned work, related asset and component, filters, and **Live jobs** shortcut. Assigned technicians can act on eligible work. | Makes the planner-to-technician handoff explicit. |
| **Job details** · `/pm/jobs/:jid` | Open a work order. See approval and original evidence, assigned technician and booking, start and completion, findings and check references, before-and-after evidence, costs and outcome history. | Records what actually happened and separates completion from recovery. |
| **Readiness** · `/pm/readiness` | Group by asset group, site, fleet, or equipment type. Apply the period, open population details, inspect availability and condition, then select a day for projected capacity, forecast exposure and contributors. | Shows whether current and planned availability meet the minimum. Each parent asset counts once even when it has multiple jobs. |
| **Continuity** · `/pm/continuity` | Reporting-group freshness, last contact, observation age, coverage and gaps. Authorized ingest users can import an approved demo site file and inspect accepted or rejected rows, changed alerts and bookings flagged for review. | Shows how the team handles late evidence. Original observation time, central receipt time, and existing booking history remain distinguishable. |

### Planning

| Page | What you see and do | Why it helps |
| --- | --- | --- |
| **Schedule** · `/pm/schedule` | Calendar by equipment, bookings for review, unresolved or provisional plans, and **Compare windows**. Open a job to assign a technician, inspect reserves, confirm, reschedule, or compare a shared stop where supported. | Shows whether work can fit before the deadline with the crew, parts, commitment, and readiness constraints. |
| **Planning inputs** · `/pm/planning-inputs` | Edit windows, downtime, commitments and minimum availability. Planned usage lists the expected hours per day and reliability for each period. | Supplies the rules and expected usage behind calendar conversion and feasibility checks. |
| **Resources** · `/pm/resources` | Filter by group, site, date, part, or skill. Shows shortages, daily demand, stock, deliveries, crew minutes, and active reservations. | Explains why a proposed date can be provisional or infeasible even if it looks open on the calendar. |
| **What-if planning** · `/pm/what-if` | Open **Saved options**, create or edit a scenario, then **Evaluate** a change in job dates, commitments, minimums or crew. Compare projected availability, conflicts, lateness, downtime and cost. | Tests a proposed plan before making a commitment. **Apply job dates** explicitly rechecks and changes approved dates. Official minimums and crew changes go through their own pages. |
| **Cost impact** · `/pm/costs` | Compare the same equipment and period with a breakdown or fixed-interval assumption. Inspect planned and recorded costs, versioned assumptions, and saved comparisons. | Shows the value and uncertainty of the decision. Recorded downtime comes from actual intervals. Avoided downtime and savings depend on the named comparison assumption. |

### Analysis and simulation

| Page | What you see and do | Why it helps |
| --- | --- | --- |
| **Decision history** · `/pm/decisions` | Filter by asset, job, actor, or action. Open an entry for synthetic time, recording time, reason, related records, and previous and new values. `/pm/history` also opens this page. | Reconstructs the maintenance decision with a scoped record of evidence and changes. |
| **Recurring issues** · `/pm/recurring` | Select or define a comparable group and period. **Current evidence** shows assessed coverage and supported patterns. Expand **Assessment coverage** or **Supporting evidence**. | Shows whether several comparable assets share a pattern and whether the data supports a group response. |
| **Shared finding details** · `/pm/recurring/:id` | Open an item from **Saved findings**. Review the saved pattern, affected assets, supporting evidence, and follow-up record where available. | Gives the team an auditable group investigation with a defined population and evidence. |
| **Forecast review** · `/pm/forecast-review` | Filter by group, dates, method, and calibration. See warning confirmation, measured threshold crossings relative to the forecast range, and independently recorded faults. | Shows how predictions performed against evidence. Early service can confirm a warning while leaving the actual crossing time unknown. |
| **Models** · `/pm/models` | Qualified, Blocked, Pending, and Active totals, with five version rows per page. **Inspect** opens comparison metrics, sample counts, calibration and failed checks. Administrators can review an eligible activation or rollback. | Explains which revision may supply a trained result and what supports approval. Registration, qualification, activation, and actual use are separate. |
| **Playback** · `/pm/playback` | Equipment simulation, dataset load or switch, speed, feed controls, results, model visualization, and repair verification. The older `/pm/playback/visualization` address opens Playback. | Shows the relationship between a simulated measurement, assessment, and saved maintenance record on one screen. |
| **Supervised playback** · `/pm/playback/supervised` | Guided journey, run settings, technician sign-in and consent, evidence, service-window checks, verified results, recorded actions, and summary PDF when finished. | Gives the presenter a staged example that traverses the same checks used by the regular workflow. |

### Administration and common pages

| Page | What you see and do | Why it helps |
| --- | --- | --- |
| **Users & roles** · `/admin/users` | Find users, create accounts, manage status, and grant or revoke roles with the appropriate scope. | Separates responsibilities. A technician can be allowed to perform work in one group while a reviewer can read evidence in another. |
| **Settings** · `/admin/settings` | Versioned urgency weights and priority thresholds, with reason and review before saving. The administrator has dataset reset controls. | Makes prioritization policy visible and controlled. |
| **Master data** · `/admin/master-data` | Sites, fleets, groups, assets, types, components, signals, conditions, rules, expected bands, and thresholds. | Defines what the system monitors and which measurement ranges apply. |
| **Audit trail** · `/admin/audit` | Auditor view of recorded actors, actions, reasons, timestamps, and previous and new values. | Supports oversight across administrative and operational actions. **Decision history** serves the maintenance team's scoped workflow. |
| **Sign in** · `/login` | Local sign-in sends users to their role-specific landing page. | Lets the presenter demonstrate how the same application changes with the user’s responsibility. |
| **My account** · `/account` | Identity, assigned roles and groups, effective permissions, session details, and password controls. | Gives each user a way to confirm which access they have. |
| **Change password** · `/account/password` | Dedicated form for a required password change before using the workspace. | Keeps initial credentials separate from ongoing access. |
| **Access denied and Page not found** | Restricted links open **Access denied** at `/denied` when a route permission is missing. Unknown addresses show **Page not found**. | Lets you distinguish an access issue from an incorrect address. |

**Export a report** is a shared dialog on **Equipment, Readiness, Cost impact, and Decision history**. Choose a report kind, PDF or CSV, the allowed groups, period, and cutoff. During a demo, **Readiness → Journey summary** suits a completed supervised story. For the existing Aviation snapshot, **Readiness and projections** is a clearer report. Confirm the selection covers June 2026 if you want the saved synthetic data. [PM routes](../frontend/src/app/pm/routes.ts) · [Report types and interpretation](reports.md)

## Questions you are likely to get

| Question | Answer you can say |
| --- | --- |
| **What makes this predictive?** | “We use changes over time, operating context, and an eligible statistical or trained method to estimate when a measured limit may be reached. That gives a planner time to investigate and prepare service.” |
| **What is the difference between anomaly, alert, and forecast?** | “An anomaly is the detected change. The forecast estimates when the relevant threshold could be crossed. An alert is the operational record that someone can review, assign and close.” |
| **Why is the forecast blank?** | “The app is showing its evidence limit. Missing signals, insufficient steady history, an unsupported operating context, or an unstable trend can leave the range unavailable. An inspection can still be appropriate.” |
| **Is every result from AI?** | “Playback can use a qualified model when the active revision and readings are eligible. It has a statistical approach for other cases. The evidence shows the method actually used. I check that field before calling a result model-based.” |
| **How does a model work here?** | “The system uses features from recent readings, expected ranges, and usage. The model checks for a known pattern or unusual behaviour and estimates operating hours when the evidence qualifies. Independent evaluation is visible under Models.” |
| **Does it schedule or repair by itself?** | “In the regular workflow the planner approves and books, and the assigned technician records the work. The guided synthetic journey automates those same steps after explicit demo consent with the named accounts.” |
| **Can available equipment have a warning?** | “Yes. Condition describes the assessment. Availability is a recorded operating status. A machine can still be available while maintenance is being planned.” |
| **How do you verify a repair?** | “We compare the readings before and after service and check the required evidence. The guided Playback example looks for five comparable healthy readings and a passing check. Live has its own recovery process and waits for 72 steady readings.” |
| **Did this save money?** | “We can report observed service time and costs where recorded. Avoided downtime and savings are estimates against an explicitly stated alternative. Unknown costs are shown as missing.” |
| **Is this ready for real equipment?** | “This is a local, synthetic decision-support demonstration. Real use would need validated equipment-specific limits, operating policies, security, and independent acceptance.” |

## Recover smoothly during the demo

- **Live feed offline.** Check the simulator status, then use the saved Playback route. Explain that Live and Playback use independent clocks.
- **No warning yet.** Show the trend and explain what counts as evidence. Use the saved closed alert while the live scenario develops.
- **No remaining-life estimate.** Point to the displayed cause and the recommended next action. An evidence gap is a valid result.
- **No feasible booking or a review flag.** Open the window comparison and explain which check needs attention. In a guided run, pause and review the current evidence.
- **Empty comparison or report.** Check the selected group, date range, and evidence cutoff against the synthetic clock. The existing Aviation snapshot is in June 2026.
- **A button is missing.** Check the account, assigned group, and, for job actions, the assigned technician. Open **My account** to confirm.
- **Stale data or a changed run.** Refresh and compare the latest record before retrying. Resume a guided run only after reviewing its state and renewing consent where requested.

The repository’s recorded release decision concerns formal acceptance of a specific build. Frame your walkthrough as a demonstration of the workflow and describe measured results only for the run you can show. [Release record](release.md) · [Demonstration limits](demo-limits.md)
