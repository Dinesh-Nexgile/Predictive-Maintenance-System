import argparse
import json
import sys
import time
from pathlib import Path

from filelock import FileLock


def arguments():
    parser = argparse.ArgumentParser(prog="aimi")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in (
        "demo",
        "model",
        "migrate",
        "backup",
        "restore",
        "create-admin",
        "rebuild-projections",
    ):
        task = commands.add_parser(name)
        task.add_argument("--home", type=Path, default=Path("runtime"))
        if name == "demo":
            from aimi.pm.fixtures import FIXTURES

            task.add_argument(
                "action", choices=["start", "stop", "reset", "prepare", "validate-catalogue"]
            )
            task.add_argument("catalogue", nargs="?", type=Path)
            task.add_argument("--fixture", choices=FIXTURES)
            task.add_argument("--confirm", action="store_true")
            task.add_argument("--username")
            task.add_argument("--port", type=int, default=8765)
        if name == "model":
            task.add_argument("action", choices=["generate", "train", "evaluate"])
            task.add_argument("--seed", type=int, default=731904)
            task.add_argument(
                "--robust-campaign",
                action="store_true",
                help="vary wear, onset, and sensor conditions",
            )
            task.add_argument(
                "--extended-cohort",
                action="store_true",
                help="use larger independent calibration and test sets",
            )
            task.add_argument(
                "--profile-campaign",
                action="store_true",
                help="generate a profile calibration experiment",
            )
        if name == "create-admin":
            task.add_argument("username")
        if name == "rebuild-projections":
            task.add_argument("--check", action="store_true")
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
        if args.command == "demo" and args.action == "validate-catalogue":
            from aimi.pm.catalogue import validate_catalogue

            if not args.catalogue:
                print("Supply the UTF-8 catalogue file.", file=sys.stderr)
                return 1
            report = validate_catalogue(args.catalogue)
            print(json.dumps(report))
            return 0 if report["valid"] else 1
        if args.command == "demo" and (
            args.catalogue or args.fixture and args.action not in ("reset", "prepare")
        ):
            print(
                "Use demo prepare --fixture with confirmation to select a fixture.", file=sys.stderr
            )
            return 1
        home = local_path(args.home)
        home.mkdir(parents=True, exist_ok=True)
        path = home / "aimi.db"
        with FileLock(str(home / "maintenance.lock"), timeout=0):
            if args.command == "demo":
                if args.action in ("reset", "prepare"):
                    if demo.owned(demo.read_state(home)):
                        raise RuntimeError("Programs running")
                    if not args.confirm or (args.action == "prepare" and not args.fixture):
                        print(
                            "Specify --confirm to archive the whole demo and sign everyone out. Preparation also requires --fixture.",
                            file=sys.stderr,
                        )
                        return 1
                    from .reset import reset_demo

                    reset_demo(path, args.fixture, args.username)
                    print("Verified fixture installed. Sign in again.")
                    return 0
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
            if args.command == "model":
                from .model import run_model

                print(
                    json.dumps(
                        run_model(
                            home,
                            args.action,
                            args.seed,
                            profile_campaign=args.profile_campaign,
                            extended_cohort=args.extended_cohort,
                            robust_campaign=args.robust_campaign,
                        ),
                        allow_nan=False,
                    )
                )
                return 0
            if args.command == "rebuild-projections":
                from aimi.core import db
                from aimi.pm.condition import rebuild
                from aimi.pm.equipment_api import now

                if not path.is_file():
                    raise FileNotFoundError
                if args.check:
                    with db.connect(path) as conn:
                        conn.exec_driver_sql("PRAGMA query_only=ON")
                        conn.exec_driver_sql("BEGIN")
                        changed = rebuild(conn, now(conn), check=True)
                else:
                    changed = db.write(path, lambda c: rebuild(c, now(c)))
                print(json.dumps({"check": args.check, "differences": len(changed)}))
                return int(args.check and bool(changed))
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
