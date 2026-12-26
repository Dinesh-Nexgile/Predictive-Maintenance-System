"""Probe the loaded libraries, test a local fit and extract the embedded PDF label."""

import argparse
import hashlib
import io
import json
import platform
import re
import sqlite3
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

import psutil
import reportlab
from pypdf import PdfReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from sklearn.tree import DecisionTreeRegressor

ROOT = Path(__file__).resolve().parents[1]
BANNER = "SYNTHETIC DATA · DEMONSTRATION"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def probe(*, prebuilt=False):
    import aimi
    import alembic
    import argon2
    import fastapi
    import joblib
    import numpy
    import pydantic
    import scipy
    import sqlalchemy
    import structlog
    import tzdata
    import uvicorn
    from aimi.core.db import check_version

    assert all(
        [
            aimi,
            fastapi,
            pydantic,
            sqlalchemy,
            alembic,
            uvicorn,
            argon2,
            structlog,
            tzdata,
            numpy,
            scipy,
            joblib,
        ]
    )
    check_version()
    if platform.python_version() != "3.14.11" or sqlite3.sqlite_version != "3.55.0":
        raise RuntimeError("Unexpected Python or SQLite build")
    locks = ROOT / "backend/requirements.lock"
    packages = dict(re.findall(r"^([\w.-]+)==([^\s]+)", locks.read_text(), re.MULTILINE))
    for name, pinned in packages.items():
        if version(name) != pinned:
            raise RuntimeError(f"Unpinned {name}")
    fit = DecisionTreeRegressor(random_state=7).fit([[0], [1]], [2, 4])
    assert fit.predict([[1]])[0] == 4
    font = Path(reportlab.__file__).parent / "fonts/Vera.ttf"
    pdfmetrics.registerFont(TTFont("Vera", str(font)))
    output = io.BytesIO()
    canvas = Canvas(output, invariant=True)
    canvas.setFont("Vera", 14)
    canvas.drawString(50, 750, BANNER)
    canvas.save()
    page = PdfReader(output).pages[0]
    assert page.extract_text().strip() == BANNER
    assert any(
        "/FontFile2" in x.get_object().get("/FontDescriptor", {})
        for x in page["/Resources"]["/Font"].get_object().values()
    )
    frontend = ROOT / "frontend/package-lock.json"
    node = json.loads(frontend.read_text())["packages"]
    return {
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "architecture": platform.machine(),
        "os": platform.platform(),
        "physical_cores": psutil.cpu_count(logical=False),
        "logical_cores": psutil.cpu_count(),
        "ram_bytes": psutil.virtual_memory().total,
        "free_disk_bytes": psutil.disk_usage(str(ROOT)).free,
        "session_assumption": 5,
        "node": None if prebuilt else subprocess.check_output(["node", "-v"], text=True).strip(),
        "packages": packages,
        "frontend": {
            k: node["node_modules/" + k]["version"]
            for k in [
                "@angular/core",
                "@angular/material",
                "@angular/cdk",
                "@fontsource-variable/inter",
                "echarts",
                "@playwright/test",
            ]
        },
        "hashes": {
            "backend": sha(locks),
            "frontend": sha(frontend),
            "Vera.ttf": sha(font),
            "sqlite3.dll": sha(Path(sys.base_prefix) / "DLLs/sqlite3.dll"),
        },
        "smoke": {"fit": 4, "embedded_font": "Vera", "pdf_extracted": BANNER},
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--record", type=Path)
    p.add_argument("--prebuilt", action="store_true", help="Check only runtime prerequisites")
    args = p.parse_args()
    report = json.dumps(probe(prebuilt=args.prebuilt), sort_keys=True, indent=2)
    if args.record:
        args.record.write_text(report + "\n", encoding="utf8")
    print(report)
