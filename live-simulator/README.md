# Live fleet simulator

The local simulator supplies 40 synthetic units to the main application. Live monitoring reads the simulator over loopback. Its readings, alerts and jobs live in memory and use their own clock. Playback keeps its own database and clock. Keep this directory next to the existing backend, frontend, Python environment and approved model files.

## Start and stop

Double-click **Start Simulator.cmd**. The first launch verifies the model files and prepares the sample histories. The dashboard opens at [127.0.0.1 on port 19915](http://127.0.0.1:19915/). Launching the shortcut again opens the existing run.

Double-click **Stop Simulator.cmd** to end only this simulation. Closing the browser leaves the simulator running. Restarting the server clears both in-memory fleets. The live monitor and manual lab have independent clocks and histories.

## Present the integrated demo

1. With the local [main application](http://127.0.0.1:19895/) and simulator running, sign in as **pm_planner** and open [Live monitoring](http://127.0.0.1:19895/pm/live). Check **Feed online**. If the simulator starts later, the application reconnects automatically.
2. Open **All categories**, select **Factory**, then choose **Ready for demo** and a healthy CNC spindle. Note the unit ID. **Equipment and sensor IDs** shows the mapping. To show the source alongside the model, select the same category and unit in the [equipment simulator](http://127.0.0.1:19915/). Both pages show the same simulated hour, subject to refresh delay.
3. Select **Vibration** and **Start fault demo** in Live monitoring, or start the drift on the simulator's Equipment screen after selecting the sensor. Use one control only. Select **Speed up to 4×** to advance the whole live fleet faster. The simulator changes measurements gradually. The main application scores the readings independently. Watch the chart, alert status, explanation, remaining-life range and **RUL history**. Wait for a confirmed warning. Some readings do not support an estimate.
4. Select **Acknowledge alert**. For a one-person presentation, select **Run simulated repair**. The simulated crew takes six operating hours. For a two-role presentation, select **Assign to PM Technician**. In a separate browser profile sign in as **pm_technician**, find the unit under **My jobs → Live assignments**, and select **Open assignment**. Use **Start repair** and **Complete repair**. The technician's completion restarts the unit in the simulator.
5. Watch the unit collect 72 steady readings. Startup readings do not count. Verify **Healthy** and the verified work order. Select **Return to 1×**. You can reopen the live lists from **Alerts → Live alerts** and **Schedule → Live jobs**. Leader and reviewer access is read only and scoped to assigned groups.

To show a stopped unit immediately, open **Critical** in the equipment list. In a fresh simulator run, **CNC-06** reaches its measured limit during the preloaded hours and stays stopped until a repair begins. The planner can start a simulated repair or assign the work to a technician.

The API starts one background connector when an authorized user first visits Live monitoring. It follows the source session and sequence number at `/api/stream`, validates measurements using the application reading rules and runs the registered models locally. It can replay up to 192 buffered packets after a gap. A new simulator session discards the previous in-memory run. Commands include the session, unit, incident and service cycle. The source rejects stale requests. A manually triggered fault waits for an explicit service decision at the limit. Only the standalone **Manual lab** uses a different fleet.

Each of the 40 units has a stable asset ID and component ID. The 90 sensor IDs derive from unit, profile and signal code. AIR units use Aircraft, CNC uses Factory, SEA uses Vessels, and LND units 01–05 and 06–10 use Fleet North and Fleet South respectively. These identities are separate from Playback fixture assets. Live jobs do not book parts or crew in the Playback schedule. Restarting the simulator clears live jobs, alerts and history.

## Follow one unit across three screens

Open the [Equipment simulator](http://127.0.0.1:19915/). The simulator uses the main application's theme, IBM Plex Sans and equipment artwork directly from the local frontend. The live feed and model checks run automatically for all 40 units, even when you switch pages. At normal speed one second represents one simulated operating hour. The first 148 hours are preloaded.

1. **Equipment** shows what the machine is reporting. Choose **Alerts** in the fleet directory and select a unit with a warning. On a phone, tap **Change unit** to open the directory. Select a sensor marker on the image or a sensor card to highlight its recent readings. On phones, the table shows the selected sensor.
2. Select **AI monitoring** above the equipment details to follow the same unit. **Degradation** shows the sensor history and operating limit. **RUL history** shows how the estimated remaining useful life changed. Gaps can mean the model withheld an estimate or a new service cycle began. Open **Why this result?** to see the readings behind the latest model check.
3. Select **Maintenance** above the unit details. You play the PM Planner. For an open warning, select **Review alert**, then **Acknowledge alert** and **Create work order**. Confirm the repair. A simulated technician completes the six-hour service. The model then checks for recovery after 72 steady readings, usually about 80–100 seconds. Follow the handoff in **Maintenance progress** and the events in **Activity**.

Open **Roles** in the header for the role guide. The unit stays selected across all three screens until you choose another. The clock, readings and events use simulated hours.

The standalone page explains the main application's roles. It does not sign users in or assign real work. In the main application, the PM Planner approves and schedules actions and assigns work. The PM Technician performs assigned work and records completion. The PM Leader and PM Reviewer have read-only access within their assigned groups. The Platform Admin manages configuration, users and model activation. The Security Auditor reviews the audit trail. The ingest service supplies measurements and availability automatically.

The local equipment generator publishes a new [40-unit telemetry packet](http://127.0.0.1:19915/api/telemetry) each second. The monitor consumes the same packets in memory. [Unit details](http://127.0.0.1:19915/api/monitor/LND-05) include independent model results and work history. The standalone monitor runs alongside the generator. The main app runs a second, independent assessment of the same readings. No physical sensors or external API credentials are involved.

New wear scenarios start at staggered intervals with varying duty cycles. If an asset reaches its measured limit, it stops. A simulated crew handles unattended background faults after 45 simulated hours stopped. Controlled faults and technician assignments wait for explicit action. Healthy units receive routine service at 1,450 operating hours. All jobs and alerts are local to this demonstration. Sensor locations on the equipment images are illustrative.

## Manual lab

Use [Manual lab](http://127.0.0.1:19915/lab) for repeatable tests. Its reset button affects only the lab.

1. Open **AIR-01**. Four units start with different simulated faults. Look at the cyan reading, green normal range, and red limit. Select another sensor to change the chart. Hover over the line for individual readings.
2. Click **Pause**. Select **LND-02** and **Pressure drop**. Click **Advance 24 h** and compare the warning, estimated operating hours, and recent activity with **LND-03**.
3. Select **Sensor outage**. Readings and the prediction become unavailable. **Restore feed** resumes data collection without filling in the gap.
4. Use **Service unit** to clear the selected unit's simulated fault. Advance four or five 24-hour steps to collect a fresh baseline. Startup readings are excluded from the 72 comparable samples. A healthy unit has no confirmed fault, so it has no numeric remaining-life estimate.
5. Click **Resume**. Change the dropdown to speed up or slow down the fleet. Select a summary card to filter the list, or select a unit in Activity to inspect it.

## How the demo works

Each unit has an independent random stream, load cycle, wear history, sensor window, and detection state. In the manual lab, a tick adds two simulated operating hours every five seconds by default. The lab clock starts on the first lab data request at simulated hour 136.

| Units | Demo equipment | Playback profile | Sensor channels |
| --- | --- | --- | --- |
| AIR-01 to AIR-10 | Turbofan engine | A03 Engine condition demonstrator | Heat index, deviation index |
| SEA-01 to SEA-10 | Seawater pump | N01 Auxiliary circulation pump | Pressure, vibration |
| LND-01 to LND-10 | Coolant pump | L01 Cooling pump | Vibration, pressure, temperature |
| CNC-01 to CNC-10 | CNC spindle | M01 Spindle bearing | Vibration, temperature |

The equipment names illustrate the application. A03 and N01 stand in for the turbine and seawater pump. These synthetic demo profiles have no validation for physical equipment.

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
