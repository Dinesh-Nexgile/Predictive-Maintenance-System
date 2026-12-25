"""Run one isolated Windows round with the selected project interpreter."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18768)
    args = parser.parse_args()
    os.chdir(ROOT)
    env = {
        **os.environ,
        "NG_CLI_ANALYTICS": "false",
        "NG_BUILD_MAX_WORKERS": "2",
        "npm_config_offline": "true",
        "AIMI_TEST_HOME": str(ROOT / ".artifacts" / str(uuid4())),
        "AIMI_TEST_PORT": str(args.port),
        "AIMI_TEST_RESET": "yes",  # Only this fresh, disposable UUID directory.
        "PLAYWRIGHT_JUNIT_OUTPUT_FILE": str(ROOT / ".artifacts/browser.xml"),
        "PLAYWRIGHT_JUNIT_INCLUDE_PROJECT_IN_TEST_NAME": "true",
    }
    env.pop("FORCE_COLOR", None)

    def run(*cmd, frontend=False):
        subprocess.run(cmd, cwd=ROOT / "frontend" if frontend else ROOT, env=env, check=True)

    python = sys.executable
    Path(".artifacts").mkdir(exist_ok=True)
    suites = [Path(".artifacts") / name for name in ("angular.xml", "tests.xml", "browser.xml")]
    for suite in suites:
        suite.unlink(missing_ok=True)
    run(python, "-m", "ruff", "check", "backend", "scripts")
    run(python, "scripts/runtime.py")
    run("npm.cmd", "run", "build", frontend=True)
    run(
        "npm.cmd",
        "test",
        "--",
        "--reporters=junit",
        "--output-file=../.artifacts/angular.xml",
        frontend=True,
    )
    run(
        python,
        "-m",
        "pytest",
        "--cov=aimi",
        "--cov-branch",
        "--cov-report=json:.artifacts/coverage.json",
        "--junitxml=.artifacts/tests.xml",
        "-s",
        "-q",
    )
    run(
        python,
        "scripts/quality.py",
        "--coverage",
        ".artifacts/coverage.json",
        "--suite",
        *suites[:2],
    )
    app = [python, "-m", "aimi.cli.main", "demo"]
    home = env["AIMI_TEST_HOME"]
    run(*app, "start", "--port", str(args.port), "--home", home)
    try:
        run("npm.cmd", "run", "e2e", "--", "--reporter=list,junit", frontend=True)
        run(python, "scripts/quality.py", "--suite", suites[2])
    finally:
        run(*app, "stop", "--home", home)


if __name__ == "__main__":
    main()
