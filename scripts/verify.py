"""Run one isolated Windows round with the selected project interpreter."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18768)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--release", type=Path, help="New round in a frozen evidence folder")
    mode.add_argument(
        "--diagnostic",
        type=Path,
        help="Run frozen integration checks separately from formal release evidence",
    )
    parser.add_argument("--models", type=Path, help="Same registered directory used for freeze")
    args = parser.parse_args()
    os.chdir(ROOT)
    candidate = args.release or args.diagnostic
    output = (candidate or ROOT / ".artifacts").resolve()
    if candidate:
        from release import build_id, digest, inputs, save, stamp

        frozen = json.loads((output / "candidate.json").read_bytes())
        if args.diagnostic:
            output = output / "diagnostic"
            output.mkdir(exist_ok=True)

        def verify_build():
            if build_id(inputs(models=args.models)) != frozen["build"]:
                raise SystemExit("Candidate drift. Rebuild and freeze a fresh round.")

        verify_build()
        started = stamp()
        if any(
            (output / name).exists()
            for name in (
                "verification.json",
                "tests.xml",
                "angular.xml",
                "browser.xml",
                "coverage.json",
            )
        ):
            raise SystemExit(
                "This release folder already contains test results. Keep the first round."
            )
        for name in ("benchmark.json", "recovery.json") if args.release else ():
            gate = json.loads((output / name).read_bytes())
            if gate.get("build") != frozen["build"] or gate.get("status") != "passed":
                raise SystemExit(
                    f"{name} has not passed on this build. Omit --release for development."
                )
    env = {
        **os.environ,
        "NG_CLI_ANALYTICS": "false",
        "NG_BUILD_MAX_WORKERS": "2",
        "npm_config_offline": "true",
        "AIMI_TEST_HOME": str(ROOT / ".artifacts" / str(uuid4())),
        "AIMI_TEST_PORT": str(args.port),
        "AIMI_TEST_RESET": "yes",  # Only this fresh, disposable UUID directory.
        "PLAYWRIGHT_JUNIT_OUTPUT_FILE": str(output / "browser.xml"),
        "PLAYWRIGHT_JUNIT_INCLUDE_PROJECT_IN_TEST_NAME": "true",
    }
    env.pop("FORCE_COLOR", None)
    if candidate:
        env["AIMI_SCREEN_REVIEW"] = "yes"
        env["COVERAGE_FILE"] = str(output / ".coverage")
        env["PLAYWRIGHT_JSON_OUTPUT_FILE"] = str(output / "browser-details.json")

    def run(*cmd, frontend=False):
        subprocess.run(cmd, cwd=ROOT / "frontend" if frontend else ROOT, env=env, check=True)

    python = sys.executable
    Path(".artifacts").mkdir(exist_ok=True)
    suites = [output / name for name in ("angular.xml", "tests.xml", "browser.xml")]
    coverage = output / "coverage.json"
    for suite in suites:
        suite.unlink(missing_ok=True)
    run(python, "-m", "ruff", "check", "backend", "scripts")
    run(python, "scripts/runtime.py")
    if candidate:
        # The browser must use the exact bundle that was timed, including lazy assets.
        run("npm.cmd", "run", "check:contract", frontend=True)
        run("npm.cmd", "run", "lint", frontend=True)
        run("node", "scripts/verify-bundle.mjs", frontend=True)
    else:
        run("npm.cmd", "run", "build", frontend=True)
    run(
        "npm.cmd",
        "test",
        "--",
        "--reporters=junit",
        f"--output-file={suites[0]}",
        frontend=True,
    )
    run(
        python,
        "-m",
        "pytest",
        "--cov=aimi",
        "--cov-branch",
        f"--cov-report=json:{coverage}",
        f"--junitxml={suites[1]}",
        "-s",
        "-q",
    )
    run(
        python,
        "scripts/quality.py",
        "--coverage",
        coverage,
        "--suite",
        *suites[:2],
    )
    app = [python, "-m", "aimi.cli.main", "demo"]
    home = env["AIMI_TEST_HOME"]
    run(*app, "start", "--port", str(args.port), "--home", home)
    try:
        reports = "list,junit,json" if candidate else "list,junit"
        run(
            "npm.cmd",
            "run",
            "e2e",
            "--",
            f"--reporter={reports}",
            f"--output={output / 'browser-work'}",
            frontend=True,
        )
        run(python, "scripts/quality.py", "--suite", suites[2])
    finally:
        run(*app, "stop", "--home", home)
    if candidate:
        verify_build()
        save(
            output / "verification.json",
            {
                "build": frozen["build"],
                "purpose": "release" if args.release else "diagnostic",
                "status": "passed",
                "started": started,
                "finished": stamp(),
                "artifacts": {
                    p.name: digest(p) for p in (*suites, coverage, output / "browser-details.json")
                },
            },
        )


if __name__ == "__main__":
    main()
