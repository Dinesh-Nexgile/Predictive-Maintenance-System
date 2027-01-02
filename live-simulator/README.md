# Live fleet simulator

The local simulator supplies 40 synthetic units to Live monitoring, ten in each category. Each category has five healthy references, three gradual-wear units and two recurring-wear units. Live monitoring reads the simulator over loopback. Its readings, alerts and jobs live in memory and use their own clock. Playback keeps its own database and clock.

## Start and stop

Double-click **Start Simulator.cmd**. The first launch verifies the model files and prepares the sample histories. The dashboard opens at [127.0.0.1 on port 19915](http://127.0.0.1:19915/). Launching the shortcut again opens the existing run.

Double-click **Stop Simulator.cmd** to end only this simulation. Closing the browser leaves the simulator running. Restarting the server clears both in-memory fleets. The live monitor and manual lab have independent clocks and histories.

## Present the integrated demo

1. With the local [main application](http://127.0.0.1:19895/) and simulator running, sign in as **pm_planner** and open [Live monitoring](http://127.0.0.1:19895/pm/live). Check **Feed online**. If the simulator starts later, the application reconnects automatically.
2. Open **All categories** and select **Factory**. Compare **CNC-01** (healthy reference), **CNC-05** (gradual wear), and **CNC-06** (recurring wear). **Equipment and sensors** shows each unit and its normal sensor ranges.
3. On **CNC-05**, choose a sensor and select **Start gradual wear**. This launches a single wear event. The unit stays healthy until you start it. Select **Speed up to 4×** to advance the fleet faster. Watch the sensor trend, alert status, and remaining-life estimate when one is available.
4. Open **Planner review** to see the automatic sensor inspection. Review the observed reading, the recent steady samples and any suspected fault. Keep watching, request another check, or choose **Assign work** and set the work type, priority and due hour.
5. In a second browser profile sign in as **pm_technician**. Open **My jobs → Live assignments → Open assignment** to see the selected unit's work order. Rotate the inspection model, select a sensor to see its trend, and start the inspection or repair. Submit the finding, describe the work, and record the check result. A failed or incomplete check holds the unit for planner follow-up.
6. Return to the planner account and open **Live monitoring → Technician reports**. Select the same unit to see the submitted findings and review its verification or follow-up status. The model needs a fresh window of 72 steady readings. When it recommends return to service, select **Confirm return to service**. Select **Return to 1×** if the demo was sped up. Leader and reviewer access is read only and scoped to assigned groups.

To show recurrence, repair **CNC-06** and confirm return to service. It then runs for 36 operating hours before gradual wear starts again. The next confirmed finding opens a new planner review. The healthy reference receives no scheduled wear.

The API starts one background connector when an authorized user first visits Live monitoring. It follows the source session and sequence number at `/api/stream`, validates measurements using the application reading rules and runs the registered models locally. It can replay up to 192 buffered packets after a gap. A new simulator session discards the previous in-memory run. Commands include the session, unit, incident and service cycle. The source rejects stale requests. A manually triggered fault waits for an explicit service decision at the limit. Only the standalone **Manual lab** uses a different fleet.

Each unit has a stable asset ID and component ID. Sensor IDs derive from unit, profile and signal code. AIR units use Aircraft, CNC uses Factory, SEA uses Vessels, and LND units 01–05 and 06–10 use Fleet North and Fleet South respectively. These identities are separate from Playback fixture assets. Live jobs do not book parts or crew in the Playback schedule. Restarting the simulator clears live jobs, alerts and history.

## Follow one unit across three screens

Open the [Equipment simulator](http://127.0.0.1:19915/). The simulator uses the main application's theme, IBM Plex Sans and equipment artwork directly from the local frontend. The live feed and model checks run automatically for all 40 units, even when you switch pages. At normal speed one second represents one simulated operating hour. The first 260 hours are preloaded so the units start with different amounts of wear.

1. **Equipment** shows what the machine is reporting. Choose **Alerts** in the fleet directory and select a unit with a warning. On a phone, tap **Change unit** to open the directory. Select a sensor marker on the image or a sensor card to highlight its recent readings. On phones, the table shows the selected sensor.
2. Select **AI monitoring** above the equipment details to follow the same unit. **Degradation** shows the sensor history and operating limit. **RUL history** shows how the estimated remaining useful life changed. Gaps can mean the model withheld an estimate or a new service cycle began. Open **Why this result?** to see the readings behind the latest model check.
3. Select **Maintenance** above the unit details to follow the inspection, planner decision, and technician handoff. Use the review link to open the selected unit in the main application where signed-in planners and technicians record their decisions.

Open **Roles** in the header for the role guide. The unit stays selected across all three screens until you choose another. The clock, readings and events use simulated hours.

The standalone page explains the main application's roles. It does not sign users in or assign real work. In the main application, the PM Planner approves and schedules actions and assigns work. The PM Technician performs assigned work and records completion. The PM Leader and PM Reviewer have read-only access within their assigned groups. The Platform Admin manages configuration, users and model activation. The Security Auditor reviews the audit trail. The ingest service supplies measurements and availability automatically.

The local equipment generator publishes a new [40-unit telemetry packet](http://127.0.0.1:19915/api/telemetry) each second. The monitor consumes the same packets in memory. [Unit details](http://127.0.0.1:19915/api/monitor/LND-05) include independent model results and work history. The standalone monitor runs alongside the generator. The main app runs a second, independent assessment of the same readings. No physical sensors or external API credentials are involved.

If an asset reaches its measured limit, it stops and waits for the planner. Live findings, assignments and reports belong to the current simulation session. Sensor locations on the equipment images are illustrative.

## Manual lab

Use [Manual lab](http://127.0.0.1:19915/lab) for repeatable tests. Its reset button affects only the lab.

1. Open **AIR-01**. Four units start with different simulated faults. Look at the cyan reading, green normal range, and red limit. Select another sensor to change the chart. Hover over the line for individual readings.
2. Click **Pause**. Select **LND-02** and **Pressure drop**. Click **Advance 24 h** and compare the warning, estimated operating hours, and recent activity with **LND-03**.
3. Select **Sensor outage**. Readings and the prediction become unavailable. **Restore feed** resumes data collection without filling in the gap.
4. Use **Service unit** to clear the selected unit's simulated fault. Advance four or five 24-hour steps to collect a fresh baseline. Startup readings are excluded from the 72 comparable samples. A healthy unit has no confirmed fault, so it has no numeric remaining-life estimate.
5. Click **Resume**. Change the dropdown to speed up or slow down the fleet. Select a summary card to filter the list, or select a unit in Activity to inspect it.

## How the demo works

Each unit has an independent random stream, load cycle, wear history, sensor window, and detection state. In the manual lab, a tick adds two simulated operating hours every five seconds by default. The lab clock starts on the first lab data request at simulated hour 136.

| Live category | Start gradual wear | Early and progressing wear | Advanced and recurring wear |
| --- | --- | --- | --- |
| Aircraft | AIR-04 | AIR-02, AIR-05 | AIR-07, AIR-09 |
| Marine | SEA-07 | SEA-03, SEA-08 | SEA-02, SEA-05 |
| Land vehicles | LND-07 | LND-03, LND-08 | LND-05, LND-09 |
| Factory | CNC-05 | CNC-02, CNC-08 | CNC-06, CNC-09 |

The remaining five units in each category are healthy references. Each component keeps its existing signals, normal bands, and limits. Live monitoring switches to those readings and to the selected unit's remaining-life history. In a fresh run, compare AIR-07 avionics deviation with CNC-06 spindle vibration for two different forecast examples.

The simulator loads the existing model bundle under `.artifacts/unified-playback/models` using the repository's verified loader and independently pinned file hashes. It uses the Playback feature matrix, classifier, novelty detector, checkpoint confirmation logic, life estimator, and calibrated bounds. The fault setting and simulated wear duration are excluded from the estimator inputs. The production of live readings uses no external hardware or credentials. The integration keeps live actions separate from Playback.

The model checks steady samples at least two usage hours apart. A forecast requires a consistent, confirmed drift and a feature vector inside the approved support range. Estimates represent operating hours at the indicated checkpoint. Bounds can be wide or start at zero. They do not determine when the synthetic unit will reach its programmed limit. Avoid using this demonstration for real maintenance decisions.

The monitor supports 24, 72 and 144 hour chart windows. The lab chart shows 96 entries. Both modes retain up to 168 history entries and 30 activity records per unit. Everything resets when the process exits. Very long runs can exceed trained usage support.

## Local verification

From the workspace root, run the following commands in PowerShell.

```powershell
.\.venv\Scripts\python.exe -B live-simulator\test_simulator.py
.\.venv\Scripts\python.exe -B live-simulator\test_connector.py
.\.venv\Scripts\python.exe -B live-simulator\server.py --open
.\.venv\Scripts\python.exe -B live-simulator\server.py --stop
```

Manual lab JSON views are available at [lab fleet summary](http://127.0.0.1:19915/api/fleet) and [lab unit with history](http://127.0.0.1:19915/api/units/AIR-01). Each history entry holds simulation hour, usage since service, readings in the listed sensor order, and sample type. The process binds only to IPv4 loopback. The pages use existing local equipment imagery and IBM Plex Sans. No additional packages or external services are required in this workspace.
