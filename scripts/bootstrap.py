"""Prepare Windows x64 dependencies once, then recreate the offline demo."""

import argparse
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".offline"
BASE = KIT / "python/cpython-3.14.11-windows-x86_64-none/python.exe"
WHEELS = KIT / "wheels"


def main():
    args = argparse.ArgumentParser()
    source = args.add_mutually_exclusive_group()
    source.add_argument("--stage", action="store_true", help="allow downloads to provision the kit")
    source.add_argument(
        "--prebuilt", action="store_true", help="Install a checked distribution without Node or npm"
    )
    args.add_argument("--environment", type=Path, default=Path(".venv"))
    opts = args.parse_args()
    os.chdir(ROOT)
    env = {
        **os.environ,
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "NG_CLI_ANALYTICS": "false",
        "NG_BUILD_MAX_WORKERS": "2",
        "UV_PYTHON_INSTALL_DIR": str(KIT / "python"),
    }
    env.pop("PYTHONPATH", None)

    def run(*cmd, frontend=False):
        subprocess.run(cmd, cwd=ROOT / "frontend" if frontend else ROOT, env=env, check=True)

    wheels = ["--require-hashes", "--only-binary=:all:", "-r", "backend/requirements.lock"]
    npm = ["npm.cmd", "ci", "--cache", KIT / "npm", "--no-audit", "--no-fund"]
    if opts.stage:
        run("uv", "python", "install", "3.14.11", "--no-bin")
        run(BASE, "-m", "venv", KIT / "stage")
        run(KIT / "stage/Scripts/python.exe", "-m", "pip", "download", *wheels, "-d", WHEELS)
        run(*npm, frontend=True)
    if not BASE.exists() or not WHEELS.is_dir():
        raise SystemExit("Missing offline kit. Run bootstrap.py --stage on the staging machine.")
    if opts.prebuilt:
        from package_demo import verify

        verify(ROOT)
    env.update(PIP_NO_INDEX="1", npm_config_offline="true")
    run(BASE, "-m", "venv", opts.environment)
    py = opts.environment.resolve() / "Scripts/python.exe"
    run(py, "-m", "pip", "install", "--no-index", "--find-links", WHEELS, *wheels)
    run(py, "-m", "pip", "install", "--no-index", "--no-build-isolation", "-e", ".")
    run(py, "-m", "pip", "check")
    if opts.prebuilt:
        run(py, "scripts/runtime.py", "--prebuilt")
        return
    run(py, "scripts/runtime.py")
    run(*npm, "--offline", frontend=True)
    run("npm.cmd", "run", "build", frontend=True)


if __name__ == "__main__":
    main()
