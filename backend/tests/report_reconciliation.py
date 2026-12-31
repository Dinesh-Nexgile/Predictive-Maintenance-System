"""Offline Wave 6 acceptance on an already evaluated campaign. Run with PYTHONPATH=backend."""

import argparse
import csv
import io
import json
import math
import os
import platform
import shutil
import sys
import tempfile
from pathlib import Path
from time import perf_counter

import reportlab
from aimi.core import db
from aimi.core.clock import iso
from aimi.pm import report_data, report_render, reports
from aimi.pm.catalogue import digest
from pypdf import PdfReader


def request(c, kind):
    at = c.exec_driver_sql("SELECT batch_to_at FROM core_feed").scalar_one()
    groups = [r[0] for r in c.exec_driver_sql("SELECT id FROM pm_asset_group")]
    body = reports.ReportRequest(
        kind=kind,
        format="pdf",
        scope_ids=groups,
        from_at=iso(at - 3 * 86400000),
        to_at=iso(at),
        as_of=iso(at),
    )
    run = c.exec_driver_sql("SELECT id FROM demo_run").scalar_one()
    return report_data.snapshot(c, run, body)


def equal_metrics(expected, observed, label):
    """JSON converts NumPy scalars to Python floats, changing accumulation order."""
    if isinstance(expected, dict):
        assert expected.keys() == observed.keys(), label
        for key, value in expected.items():
            equal_metrics(value, observed[key], f"{label}.{key}")
    elif isinstance(expected, float):
        assert math.isclose(expected, observed, rel_tol=0, abs_tol=1e-9), label
    else:
        assert expected == observed, label


def locked_campaign(home, seed):
    """Validate the sealed test and stress records independently of the export."""
    from aimi.ml import calibration, data, metrics, training

    from scripts.verify_outcomes import verify

    print(json.dumps(verify(home, seed)))  # Independent arithmetic for release gates.
    root = home / "cohorts" / str(seed)
    dataset = data.read(root)

    def read(file):
        return json.loads((root / file).read_bytes())

    expected = read("report.json")
    candidate = read("candidate.json")
    cal = read("calibration.json")
    assert expected["digest"] == digest({k: v for k, v in expected.items() if k != "digest"})
    assert training.identity(candidate) == expected["candidate_digest"]
    assert candidate["seed"] == dataset["seed"] == seed
    assert candidate["data_sha256"] == expected["data_sha256"] == dataset["data_sha256"]
    assert candidate["training"]["split_counts"] == dataset["counts"]
    assert digest(cal["summary"]) == expected["calibration_digest"]
    assert cal["summary"]["candidate_digest"] == expected["candidate_digest"]
    for key, value in calibration.summarize(
        cal["members"],
        data.PROFILES,
        candidate["checksums"]["life"],
        selection=candidate["selection"],
    ).items():
        assert cal["summary"][key] == value, key
    assert read("evaluation.lock.json") == {
        k: expected[k]
        for k in ("candidate_digest", "data_sha256", "calibration_digest", "processing_hours")
    }
    # Check the full nested scores (including censored, later and paired
    # observations) from the independent outcomes, not from a database copy.
    parents = {p["parent"]: p for p in dataset["parents"] if p["split"] in ("test", "stress")}
    cohorts = {k: {name: [] for name in data.PROFILES} for k in ("test", "stress")}
    with (root / "outcomes.jsonl").open("rb") as stream:
        for raw in stream:
            row = json.loads(raw)
            parent = parents.pop(row["parent"])
            for key in ("profile", "split", "role", "days", "revision", "crossing", "censored"):
                assert parent[key] == row[key], key
            cohorts[row["split"]][row["profile"]].append(row)
    assert not parents
    for name, group in cohorts["test"].items():
        ref = expected["profiles"][name]
        main = metrics.summary(group)
        equal_metrics({key: ref[key] for key in main}, main, name)
        equal_metrics(
            ref["by_driver"],
            {
                label: metrics.summary([r for r in group if r["role"] == i])
                for i, label in enumerate(data.DRIVERS)
            },
            name,
        )
        equal_metrics(
            ref["by_duration"],
            {
                str(days): metrics.summary([r for r in group if r["days"] == days])
                for days in data.DAYS
            },
            name,
        )
        equal_metrics(
            expected["stress"]["profiles"][name], metrics.summary(cohorts["stress"][name]), name
        )
    return expected, candidate, cal["summary"]


def model(path, expected, candidate, calibration):
    """Select the given registered campaign without altering either database or report."""
    with db.connect(path) as c:
        bundle = expected["candidate_digest"]
        versions = c.exec_driver_sql(
            """SELECT DISTINCT version_no FROM pm_model_version WHERE
                        json_extract(training_json,'$.candidate_digest')=?""",
            (bundle,),
        ).all()
        assert len(versions) == 1, "Campaign absent or profile version numbers differ"
        number = int(versions[0].version_no)
        c.exec_driver_sql(f"""CREATE TEMP VIEW pm_model_version AS SELECT * FROM
                   main.pm_model_version WHERE version_no={number}""")
        source = request(c, "model")
    assert "asset_id" not in json.dumps(source)
    data = report_render.render_file(source, "csv")
    rows = list(csv.DictReader(io.StringIO(data.decode("utf8"))))
    pages = PdfReader(io.BytesIO(report_render.render_file(source, "pdf"))).pages
    text = {}
    detail = 0

    def read_column(fragment, cm, tm, font, size):
        nonlocal detail
        if fragment.startswith("Detail "):
            detail = int(fragment.split()[1])
        # Read the value column independently. Continued labels on the left
        # can otherwise merge with the values in a plain-text extraction.
        if tm[4] == 173 and detail:
            text.setdefault(detail, []).append(fragment)

    for page in pages:
        page.extract_text(visitor_text=read_column)
    assert len(rows) == len(expected["profiles"]) == 20
    for number, (row, record) in enumerate(zip(source["rows"], rows, strict=True), 1):
        compact = "".join("".join(text[number]).split())
        profile = row["profile"]
        ref = expected["profiles"][profile]
        assert row["row_id"] == record["row_id"] == profile
        assert row["report_sha256"] == digest(expected)
        assert row["calibration"] == calibration
        assert row["split_counts"] == candidate["training"]["split_counts"]
        assert row["eligible_counts"] == candidate["training"]["eligible_counts"]
        assert row["exclusions"] == {
            key: ref[key] for key in ("abstentions", "censored", "unknown")
        }
        assert row["metrics"] == ref["model"] and row["formula"] == ref["formula"]
        assert row["evaluation"] == {
            k: v
            for k, v in ref.items()
            if k not in ("by_driver", "by_duration", "gates", "reasons", "model", "formula")
        }
        assert row["qualified"] == ref["targets_met"]
        assert row["stress"] == expected["stress"]["profiles"][profile]
        assert row["shared"] == expected["shared"]
        for key in ("by_driver", "by_duration", "gates", "reasons"):
            assert row[key] == ref[key]
        for key in (
            "metrics",
            "formula",
            "evaluation",
            "gates",
            "calibration",
            "by_driver",
            "by_duration",
            "stress",
            "qualified",
            "reasons",
            "shared",
            "exclusions",
            "split_counts",
            "eligible_counts",
        ):
            assert json.loads(record[key]) == row[key]
            value = "".join(report_render.cell(row[key]).split())
            assert value in compact, (profile, key)
    print(f"Reconciled 20 profiles across CSV and {len(pages)} PDF pages for {bundle}")


def benchmark(path):
    with db.connect(path) as c:
        source = request(c, "sensors")
    source["rows"] = source["rows"][:1000]
    assert len(source["rows"]) == 1000
    missing = sum(row["value"] is None for row in source["rows"])
    source["totals"].update(count=1000, observations=1000 - missing, gaps=missing)
    print(
        platform.platform(),
        platform.processor(),
        os.cpu_count(),
        "logical CPUs",
        sys.version,
        "reportlab",
        reportlab.Version,
        "free bytes",
        shutil.disk_usage(path.parent).free,
    )
    for fmt in ("csv", "pdf"):
        times = []
        for _ in range(20):
            start = perf_counter()
            report_render.render_file(source, fmt)
            times.append(perf_counter() - start)
        print(
            fmt,
            "1,000 sensor rows · 20 renders · p95 seconds",
            sorted(times)[18],
            "max",
            max(times),
        )


def main():
    if not __debug__:
        raise RuntimeError("Verification requires Python assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("offline_home", type=Path)
    parser.add_argument("--seed", type=int, action="append")
    parser.add_argument("--benchmark", action="store_true")
    args = parser.parse_args()
    if not args.seed and not args.benchmark:
        parser.error("Choose at least one --seed or --benchmark.")
    home = args.offline_home
    with tempfile.TemporaryDirectory(prefix="report-qa-") as temp:
        path = Path(temp) / "aimi.db"
        shutil.copyfile(home / "aimi.db", path)
        for src in home.glob("models/*/report.json"):
            dest = path.parent / src.relative_to(home)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
        for seed in args.seed or ():
            model(path, *locked_campaign(home, seed))
        if args.benchmark:
            benchmark(path)


if __name__ == "__main__":
    main()
