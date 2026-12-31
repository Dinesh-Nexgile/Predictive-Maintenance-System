# Local Predictive Maintenance demo

Use `http://127.0.0.1:19895/` for the user-facing demo in this workspace. Keep the existing data in `.artifacts/unified-playback`. Reuse the instance on that address if it is already running. Before starting it, stop any other Predictive Maintenance preview instances owned by this workspace.

Start the demo with `.\.venv\Scripts\python.exe -m aimi.cli.main demo start --home .artifacts/unified-playback --port 19895` from this workspace. Use the same home with `demo stop` to stop it. When the user requests a shutdown, leave the demo stopped until they ask to run it again.
