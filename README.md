# AIMI · Predictive maintenance

This Windows x64 application runs the V3.2 synthetic demonstration on loopback. It starts paused on 1 June 2026 with 60 days of readings. No site data or external services are required. The statistical path works immediately. The [forecasting guide](docs/forecasting.md) explains how to inspect estimates and [offline qualification](docs/training.md) explains how to prepare and review a local candidate. An administrator must explicitly activate qualifying revisions. Follow the [maintenance workflow](docs/maintenance-ui.md) to review an alert, book work and check the outcome. The [operations guide](docs/operations.md) covers readiness, cost impact and decision history.

Read the [release decision](docs/release.md) before presenting. The [operator guide](docs/operator.md) covers offline setup, safety limits and recovery. Use the [four presenter scripts](docs/presenter.md), [supervised playback](docs/playback.md), [report exports](docs/reports.md), [what-if planning and resources](docs/options.md), and [site exchange guide](docs/site-exchange.md) to exercise the remaining workflows. The [delivery index](docs/delivery.md) covers all eight waves and their integration dependencies.

## How the system fits together

The system follows a reading from the machine through detection, maintenance and verification. It runs locally with synthetic data.

| Part | What it does | Where to look |
| --- | --- | --- |
| Equipment simulator | Simulates 40 units across aircraft, vessels, land vehicles and factory equipment. Each unit sends measurements such as vibration, temperature or pressure. Its three screens follow the same unit from readings through AI monitoring to maintenance. | [Simulator guide](live-simulator/README.md), [telemetry generator](live-simulator/operations.py) |
| Main application | Angular displays the dashboard, equipment history, alerts, schedules, reports and role-specific controls. FastAPI serves the pages and checks access to data and actions. | [Application routes](frontend/src/app/pm/routes.ts), [API entry point](backend/aimi/api.py) |
| Live monitoring | The main app follows the simulator's local telemetry stream and scores the same readings independently. Live alerts and jobs share the live simulation clock and are held in memory. | [Live connector](backend/aimi/pm/live_connector.py), [live inference](backend/aimi/pm/live_inference.py) |
| Playback | Replays a prepared dataset on its own synthetic clock. The feed sends reading batches, a worker processes them, and SQLite stores the results, work orders and decision history. | [Playback guide](docs/playback.md), [assessment pipeline](backend/aimi/pm/pipeline.py) |
| Detection and forecasting | Compares eligible readings with expected operating ranges and looks for persistent drift. The main Playback pipeline can use statistical assessment and qualified models. Remaining useful life (RUL) is an estimate in operating hours. It can be withheld when the evidence is insufficient. | [Forecasting guide](docs/forecasting.md), [model training and qualification](docs/training.md) |
| Maintenance | The planner acknowledges the alert and decides what work to do. The technician performs and records it. Fresh readings support verification after service. Playback also exercises booking, resources, costs and audit history. | [Maintenance workflow](docs/maintenance-ui.md) |

In this workspace, open the [main demo](http://127.0.0.1:19895/) using the existing `.artifacts/unified-playback` home. The [standalone simulator](http://127.0.0.1:19915/) supplies its **Live monitoring** page. The simulator's [Manual lab](http://127.0.0.1:19915/lab) has an independent fleet and clock for trying faults, outages and repairs. The packaged demo and default CLI addresses are listed below.

## Run the packaged demo on Windows x64

Extract the complete AIMI folder to a private, writable local directory with a short path. Check the ZIP digest against the supplied checksum before launching it. Double-click **Start Demo.cmd**. The first launch verifies the package and installs its locked wheels using the included Python. The production browser client is already built. This path uses no downloads, Node installation or administrator access. Open [the local application](http://127.0.0.1:18765/) when ready. Use the private credentials generated in `runtime/demo-accounts.txt`. Double-click **Stop Demo.cmd** in the same directory when finished. Keep the folder in place and use a new folder for a later package.

The kit starts on the formula path with synthetic data. It contains no prior user database, accounts or approved model registrations. See [release status](docs/release.md) before presenting. To verify an extracted kit again, run `.\.offline\python\cpython-3.14.11-windows-x86_64-none\python.exe scripts/package_demo.py --verify`. The source workflow below uses the default CLI port 8765. The packaged shortcuts use 18765.

## Run on the prepared laptop

From the repository root in PowerShell, use the existing environment and production bundle.

```powershell
.\.venv\Scripts\aimi.exe demo start
```

Wait for the address and open it in the browser. It defaults to `http://127.0.0.1:8765/`. Initial account details are generated in `runtime/demo-accounts.txt` on the first run. The administrator can manage users, roles and scoring settings. Use the separate auditor account to inspect decisions. Keep the file private, even when sharing a screenshot or test report.

```powershell
.\.venv\Scripts\aimi.exe demo stop
```

Sign in as a planner, open **Equipment**, search for LV-05 and open its L01 signal history to inspect the missing temperature channel. Use **Start**, watch the synthetic clock advance, then **Pause**. Read the [catalogue and starting evidence](docs/fixtures.md), [equipment and import guide](docs/equipment.md) and [simulation and reset guide](docs/simulation.md) before switching fixtures.

Use `--home <local-directory>` on each command to isolate a demonstration and `--port <number>` on start to select another loopback port. Reopening an active home is refused. Stopping preserves the run, history and checkpoint. See the [screen guide](docs/ui.md), [accounts and permissions](docs/identity.md) and [backup, recovery and migration instructions](docs/database.md).

## Prepare a new laptop

Use Windows x64, Python 3.12 or later to run the bootstrap, Node 26.15.0 with npm 11.21.3, Git, and local storage. Allow four physical cores, 16 GB memory and 10 GB free disk for up to five simultaneous sessions. Check [measured versions and resources](docs/runtime.json) for the test host. Use a private writable folder. The application refuses network database paths.

1. On a connected staging machine, install uv 0.14.0 and run `python scripts/bootstrap.py --stage`. This provisions CPython 3.14.11, the Windows wheels from the hashed lock, and the npm cache. Stage browser test engines separately using `frontend\node_modules\.bin\playwright.cmd install firefox` alongside installed Chrome and Edge. Keep the Playwright browser cache with the testing kit.
2. Transfer the reviewed source, the complete `.offline` directory and matching Node/browser prerequisites to the offline laptop. Keep the platform-specific cache outside Git. No virtual environment or credentials need to be copied.
3. Run `python scripts/bootstrap.py` to create an editable Python installation and build Angular using only the staged packages. Use `--environment .venv-clean` for a separate Python environment. Run this with the demo stopped, since `npm ci` replaces frontend dependencies.
4. Run `.\.venv\Scripts\python.exe scripts/verify.py` for the complete local automated pass. It builds the client first, exercises disposable databases and creates an isolated browser test home under `.artifacts`. Use `--port` to change its port. Test accounts, databases and raw logs stay private. Real browser tests require the staged browser engines.

The runtime smoke check tests the loaded SQLite version, installed packages, a small numerical fit, and text extraction from an offline PDF using the bundled Vera font. It does not train a product model.

## Development and verification

The [earlier-wave audit](docs/wave-1-5-audit.md), [route matrix](docs/route-matrix.md) and [release procedure](docs/release-round.md) separate development checks from a complete, independently reviewed round. For timed performance checks use the [laptop benchmark](docs/benchmark.md) on an idle, disconnected target. Use disposable homes for all failure and reset drills.

See the [Wave 4 and 5 verification record](docs/wave-4-5.md), [June presenter guide](docs/june-rehearsal.md), [domain rehearsals](docs/domain-rehearsal.md), [Wave 3 verification record](docs/wave-3.md), [Wave 2 follow-up QA report](docs/wave-2-qa.md), [Wave 2 verification record](docs/wave-2.md) and [Wave 1 QA report](docs/wave-1-qa.md) for automated results, recovery drills and outstanding manual checks.

- Read the [wave guide](Documentation/WAVE_EXECUTION_GUIDE.md) and [Wave 1 verification record](docs/wave-1.md). The [source plan](Documentation/IMPLEMENTATION_PLAN_Predictive_Maintenance_V3.2_FINAL.md) and [equipment catalogue](Documentation/PIMS_V3.2_Equipment_Catalogue.json) retain the original requirements.
- `backend/aimi/core` owns the platform. The product may import it. The reverse import fails architecture tests. `feed` is a separate HTTP client. Keep model, CLI and worker changes in `ml`, `cli` and `worker` respectively. Use the single Alembic revision chain in `backend/migrations`.
- The [API and worker contract](docs/platform.md) describes concurrency, replay and failure handling. To change a reviewed wire contract, regenerate it using `.\.venv\Scripts\python.exe scripts/openapi.py`, inspect the diff, then run `npm.cmd run generate` from `frontend`. Commit the contract and generated client together. The Python tests and Angular build check both directions.
- The [quality procedure](docs/quality.md) defines the review and retest gates. [Machine-readable traceability](docs/traceability.json) distinguishes planned checks from measured results.
- For a library upgrade, change the input, regenerate the Python lock with the uv command at the top of `backend/requirements.lock` or update `frontend/package-lock.json` using npm. Rebuild a separate staging kit. Recheck the runtime and SQLite rules, client generation and all tests before promotion. A numerical-stack change requires fresh training, evaluation and registration before a trained demonstration. Keep the last verified kit and database archive until recovery is proven.
