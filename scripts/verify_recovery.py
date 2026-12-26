"""#83 independent temporary recovery drill. Run after the benchmark reservation ends."""

import argparse
import hashlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree

from aimi.cli import demo
from aimi.core import backup, db
from aimi.pm import fixtures
from filelock import FileLock

ROOT = Path(__file__).resolve().parents[1]
TESTS = [
    "test_release_recovery.py",
    "test_db_recovery.py",
    "test_db_maintenance.py",
    "test_worker.py",
    "test_model_serving.py::test_integrity_and_lost_file",
    "test_model_serving.py::test_decision_and_evidence",
    "test_scheduling.py::test_pm_f12_a1_last_resource_race_no_partial_writes",
    "test_insights.py::test_pre_service_reading_keeps_epoch_and_review_denominator",
    "test_insights.py::test_pm_f14_a1_delayed_conflicting_evidence_retains_approval_and_schedule",
]
FAULTS = {
    "before-stage": "Retain reservation. Publish one complete interval after restart.",
    "before-commit": "Roll back the open transaction. Publish the saved stage once.",
    "lost-ack": "Return the durable receipt without duplicating readings or decisions.",
    "reset": "Retain paused source. A verified retry must fence every old session and lease.",
    "disk-full": "Leave a usable paused source and an intact archive.",
    "damaged-archive": "Reject corrupt bytes without replacing the live database.",
    "arrival-order": "Match ordered business values after a reversed import.",
    "restore-committed": "Requeue the claimed batch and render the original frozen report once.",
    "restore-staged": "Discard unpublished inputs. Accept one fresh interval.",
    "restore-playback": "Pause the playback and require fresh consent.",
}


def require(value, detail):
    if not value:
        raise RuntimeError(detail)


def service_checks(folder):
    suite = folder / "recovery.xml"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--tb=short",
            "--junitxml=" + str(suite),
            *["backend/tests/" + test for test in TESTS],
        ],
        check=False,
        cwd=ROOT,
    )
    return service_results(suite, proc.returncode)


def service_results(suite, returncode):
    cases, faults = [], {}
    for case in ElementTree.parse(suite).iter("testcase"):
        status = "passed"
        if case.find("error") is not None or case.find("failure") is not None:
            status = "failed"
        elif case.find("skipped") is not None:
            status = "not run"
        row = {
            "case": case.get("name"),
            "suite": case.get("classname"),
            "seconds": float(case.attrib["time"]),
            "status": status,
        }
        cases.append(row)
        for prop in case.findall("./properties/property"):
            if prop.get("name") in FAULTS:
                key = prop.attrib["name"]
                faults[key] = {
                    **row,
                    "expected": FAULTS[key],
                    "observed": json.loads(prop.attrib["value"]),
                }
    ok = not returncode and cases and all(c["status"] == "passed" for c in cases)
    return {
        "status": "passed" if ok and faults.keys() == FAULTS.keys() else "failed",
        "cases": cases,
        "faults": faults,
        "missing": sorted(FAULTS.keys() - faults.keys()),
        "evidence": suite.name,
        "sha256": hashlib.sha256(suite.read_bytes()).hexdigest(),
    }


def local_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def command(home, *args):
    result = subprocess.run(
        [sys.executable, "-m", "aimi.cli.main", *args, "--home", str(home)],
        check=True,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    return result.stdout.strip()


def state(home):
    with db.connect(home / "aimi.db") as c:
        q = c.exec_driver_sql
        manifest = fixtures.load_manifest(c)
        require(q("PRAGMA integrity_check").scalars().all() == ["ok"], "Integrity failure")
        require(not q("PRAGMA foreign_key_check").first(), "Foreign key failure")
        return {
            "integrity": "ok",
            "foreign_keys": 0,
            "fixture": manifest["fixture"],
            "fixture_digest": manifest["digest"],
            "history_digest": manifest["history"]["digest"],
            "run_id": q("SELECT id FROM demo_run").scalar_one(),
            "clock": q("SELECT batch_to_at FROM core_feed").scalar_one(),
            "state": q("SELECT state FROM core_feed").scalar_one(),
            "sessions": q("SELECT count(*) FROM core_session").scalar_one(),
            "readings": q("SELECT count(*) FROM pm_observation").scalar_one(),
            "decisions": q("SELECT count(*) FROM pm_action_decision").scalar_one(),
            "methods": dict(
                q(
                    """SELECT method,count(*) FROM pm_model_result
                   WHERE assessed_at>? GROUP BY method""",
                    (fixtures.START,),
                ).all()
            ),
        }


def journey(args, result):
    folder = args.out
    port = args.port or local_port()
    log = folder / "browser.json"
    with tempfile.TemporaryDirectory(prefix="recovery-", dir=ROOT / ".artifacts") as name:
        home = Path(name)
        demo.prepare(home)
        initial = result["before"] = state(home)
        archive = home / "archive" / command(home, "backup")
        sealed = backup.verify_archive(archive)
        require(sealed["run_id"] == initial["run_id"], "Wrong archive")
        result["archive_sha256"] = sealed["sha256"]
        try:
            command(home, "demo", "start", "--port", str(port))
            try:
                env = {
                    **os.environ,
                    "AIMI_TEST_HOME": str(home),
                    "AIMI_TEST_PORT": str(port),
                    "AIMI_RECOVERY_LOG": str(log),
                    "npm_config_offline": "true",
                }
                subprocess.run(
                    [
                        "npm.cmd",
                        "run",
                        "e2e",
                        "--",
                        "e2e/recovery.spec.ts",
                        "--project=" + args.browser,
                        "--reporter=list",
                        "--output=" + str(home / "test-results"),
                    ],
                    env=env,
                    check=True,
                    cwd=ROOT / "frontend",
                )
                browser = json.loads(log.read_bytes())
                require(
                    browser["requests"]
                    and all(
                        req["origin"] == f"http://127.0.0.1:{port}" for req in browser["requests"]
                    ),
                    "Unexpected page origin",
                )
                require(browser["result"]["run_id"] == initial["run_id"], "Run changed in browser")
                require(
                    browser["result"]["fixture_digest"] == initial["fixture_digest"],
                    "Fixture changed in browser",
                )
                result["browser"] = browser["browser"]
                result["result"] = browser["result"]
                result["evidence"] = log.name
                result["sha256"] = hashlib.sha256(log.read_bytes()).hexdigest()
            finally:
                command(home, "demo", "stop")
            completed = result["journey"] = state(home)
            require(
                completed["methods"] and completed["decisions"] > initial["decisions"],
                "No inference or approval",
            )
            command(home, "rebuild-projections", "--check")
        finally:
            # Use the operator's normal stopped-CLI path even on a failed browser run.
            command(home, "restore", str(archive), "--confirm")
            command(home, "rebuild-projections", "--check")
            restored = result["restored"] = state(home)
            require(restored["run_id"] != initial["run_id"], "Restore reused run token")
            require(restored["sessions"] == 0 and restored["state"] == "paused", "Unfenced restore")
            for field in ("fixture_digest", "history_digest", "clock", "readings", "decisions"):
                require(restored[field] == initial[field], f"Restore mismatch in {field}")
        result["status"] = "passed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="New evidence directory")
    parser.add_argument("--build", required=True, help="Frozen candidate identity")
    parser.add_argument("--reviewer", help="Operator witnessing the run")
    parser.add_argument("--disconnected", action="store_true", help="Attest physical isolation")
    parser.add_argument("--services-only", action="store_true", help="Omit browser and CLI")
    parser.add_argument("--browser", choices=("chrome", "edge", "firefox"), default="chrome")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    if args.disconnected and not (args.reviewer or "").strip():
        parser.error("The operator witnessing disconnection must be identified.")
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    (ROOT / ".artifacts").mkdir(exist_ok=True)
    checks = {
        "services": {"status": "not run"},
        "journey": {"status": "not run"},
        "physical_disconnection": {"status": "passed" if args.disconnected else "blocked"},
    }
    record = {
        "issue": 83,
        "build": args.build,
        "reviewer": args.reviewer,
        "status": "blocked",
        "started_at": datetime.now(UTC).isoformat(),
        "sqlite": sqlite3.sqlite_version,
        "python": sys.version.split()[0],
        "checks": checks,
    }
    with FileLock(str(ROOT / ".artifacts/benchmark.lock"), timeout=0):
        for key in ("services", "journey"):
            if args.services_only and key == "journey":
                break
            started = time.monotonic()
            try:
                if key == "services":
                    checks[key] = service_checks(args.out)
                else:
                    journey(args, checks[key])
            except Exception as error:  # noqa: BLE001 - preserve other checks after one failure
                # Avoid publishing arbitrary subprocess output or paths.
                detail = str(error) if type(error) is RuntimeError else type(error).__name__
                checks[key].update(status="failed", error=detail)
                print(f"{key} failed ({detail})", file=sys.stderr)
            checks[key]["seconds"] = round(time.monotonic() - started, 3)
            outcomes = {v["status"] for v in checks.values()}
            record["status"] = (
                "failed"
                if "failed" in outcomes
                else "passed"
                if outcomes == {"passed"}
                else "blocked"
            )
            record["updated_at"] = datetime.now(UTC).isoformat()
            (args.out / "recovery.json").write_text(json.dumps(record, indent=2), encoding="utf8")
    print(record["status"], args.out / "recovery.json")
    return {"passed": 0, "failed": 1, "blocked": 2}[record["status"]]


if __name__ == "__main__":
    sys.exit(main())
