import argparse
import json
import sys
import time
from pathlib import Path

from filelock import FileLock


def arguments():
    parser = argparse.ArgumentParser(prog="aimi")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("demo", "migrate", "backup", "restore", "create-admin"):
        task = commands.add_parser(name)
        task.add_argument("--home", type=Path, default=Path("runtime"))
        if name == "demo":
            task.add_argument("action", choices=["start", "stop"])
            task.add_argument("--port", type=int, default=8765)
        if name == "create-admin":
            task.add_argument("username")
        if name == "restore":
            task.add_argument("archive", type=Path)
            task.add_argument("--confirm", action="store_true", required=True)
    return parser.parse_args()


def main():
    started = time.perf_counter()
    args = arguments()
    from aimi.core.db import local_path

    from . import demo

    try:
        home = local_path(args.home)
        home.mkdir(parents=True, exist_ok=True)
        path = home / "aimi.db"
        with FileLock(str(home / "maintenance.lock"), timeout=0):
            if args.command == "demo":
                if args.action == "start":
                    elapsed = demo.start(home, args.port, started)
                    print(f"http://127.0.0.1:{args.port}/ ready in {elapsed} ms")
                    if (home / "demo-accounts.txt").is_file():
                        print(
                            "Local credentials are in demo-accounts.txt in the selected demo directory."
                        )
                    else:
                        print(
                            "Use an existing account. For initial administration, stop the demo and use create-admin."
                        )
                else:
                    demo.stop(home)
                    print("Stopped.")
                return 0
            if args.command == "backup":
                from aimi.core.backup import backup

                print(backup(path).name)
                return 0
            if demo.owned(demo.read_state(home)):
                raise RuntimeError("Programs running")
            if args.command == "migrate":
                from aimi.core.permissions import seed_permissions

                from .migrate import migrate

                print(json.dumps(migrate(path, seed_permissions=seed_permissions)))
            elif args.command == "restore":
                from aimi.core.backup import restore

                restore(args.archive, path)
                print("Verified archive restored.")
            else:
                from .admin import prompt_admin

                prompt_admin(path, args.username)
        return 0
    except Exception as exc:  # noqa: BLE001 - do not expose paths or credentials via CLI errors
        print(
            f"Local command failed ({type(exc).__name__}). Check the build, database, port and running services.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
