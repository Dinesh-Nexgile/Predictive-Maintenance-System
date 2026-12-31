"""Independent read-only arithmetic checks for a full DR-04 outcome report.

No estimator, policy code or metric implementation is imported. This QA check
never evaluates a candidate, changes a gate or promotes a model.
"""

import argparse
import hashlib
import json
from collections import Counter
from math import isclose
from pathlib import Path
from statistics import mean, median


def check(label, actual, expected):
    if actual == expected:
        return
    if (
        isinstance(expected, float)
        and isinstance(actual, (float, int))
        and isclose(actual, expected, rel_tol=1e-10, abs_tol=1e-10)
    ):
        return
    raise ValueError(f"{label} expected {expected!r}, got {actual!r}")


def ratio(value, total):
    return value / total if total else None


def profile_checks(name, result, rows, shared, test_per_profile):
    check(name, len(rows), test_per_profile)
    healthy = [p for p in rows if p["role"] == 0]
    hours = sum(p["cutoff"] for p in healthy)
    faults = [p for p in rows if p["role"] in (1, 2)]
    crossings = [p for p in faults if p["crossing"] is not None]
    paired = [p for p in crossings if p["first"] and p["first"]["model"] and p["first"]["formula"]]
    warned = [p for p in crossings if p["warnings"]["model"] and p["warnings"]["formula"]]
    values = {}
    for method in ("classifier", "forest", "formula", "model", "unknown"):
        tp = sum(bool(p["warnings"][method]) for p in faults)
        fp = sum(bool(p["warnings"][method]) for p in healthy)
        count = sum(len(p["warnings"][method]) for p in healthy)
        metrics = {
            "tp": tp,
            "fp": fp,
            "fn": len(faults) - tp,
            "episodes": count,
            "healthy_hours": hours,
            "false_per_1000h": ratio(1000 * count, hours),
            "recall": ratio(tp, len(faults)),
            "precision": ratio(tp, tp + fp),
            "f1": ratio(2 * tp, len(faults) + tp + fp),
        }
        if method in ("model", "formula"):
            issued = [p["first"] for p in crossings if p["first"] and p["first"][method]]
            errors = [f[method][1] - f["truth"] for f in issued]
            paired_errors = [abs(p["first"][method][1] - p["first"]["truth"]) for p in paired]
            covered = sum(f[method][0] <= f["truth"] <= f[method][2] for f in issued)
            within = sum(
                abs(f[method][1] - f["truth"]) <= max(10, 0.1 * f["truth"]) for f in issued
            )
            metrics.update(
                eligible=len(crossings),
                issued=len(issued),
                unavailable=len(crossings) - len(issued),
                paired=len(paired),
                mae=mean(map(abs, errors)) if errors else None,
                rmse=mean(x * x for x in errors) ** 0.5 if errors else None,
                bias=mean(errors) if errors else None,
                median_absolute_error=median(paired_errors) if paired_errors else None,
                coverage=ratio(covered, len(issued)),
                within_tolerance=ratio(within, len(crossings)),
                median_lead=median(p["crossing"] - p["warnings"][method][0] for p in warned)
                if warned
                else None,
            )
        for key, value in metrics.items():
            check(f"{name}/{method}/{key}", result[method][key], value)
        values[method] = metrics

    m, f = values["model"], values["formula"]
    decision = (
        shared
        and hours > 0
        and len(paired) >= 10
        and {p["role"] for p in paired} == {1, 2}
        and {p["days"] for p in paired} == {7, 14, 30, 60, 90}
        and m["precision"] is not None
        and m["precision"] >= 0.9
        and m["recall"] >= 0.9
        and m["false_per_1000h"] <= 0.1
        and 0.75 <= m["coverage"] <= 0.9
        and bool(warned)
        and m["median_lead"] > f["median_lead"]
        and m["median_absolute_error"] < f["median_absolute_error"]
    )
    check(name, result["targets_met"], decision)
    check(name, result["status"], "Qualified" if decision else "Blocked")
    check(name, bool(result["reasons"]), not decision)
    return len(paired)


def verify(home, seed):
    root = home / "cohorts" / str(seed)
    raw = (root / "outcomes.jsonl").read_bytes()
    report = json.loads((root / "report.json").read_bytes())
    manifest = json.loads((root / "dataset.json").read_bytes())
    check("cohort digest", manifest["data_sha256"], report["data_sha256"])
    expected_splits = {"test": 6400 if manifest.get("extended_cohort") else 1600, "stress": 800}
    check("outcome digest", hashlib.sha256(raw).hexdigest(), report["outcomes_sha256"])
    rows = [json.loads(line) for line in raw.splitlines()]
    check("independent parents", len({p["parent"] for p in rows}), sum(expected_splits.values()))
    check("splits", Counter(p["split"] for p in rows), expected_splits)
    check("profiles", len(report["profiles"]), 20)
    test_per_profile = expected_splits["test"] // 20
    joint = [p for p in rows if p["split"] == "stress" and p["perturbation"] == "joint"]
    controls = [p for p in rows if p["split"] == "stress" and p["perturbation"] == "control"]
    healthy = [p for p in rows if p["role"] == 0]
    burden = {k: sum(len(p["warnings"][k]) for p in healthy) for k in ("unknown", "forest")}
    detected = sum(bool(p["warnings"]["unknown"]) for p in joint)
    shared = report["shared"]
    check(
        "challenge",
        shared["challenge"],
        {
            "confirmed_unknown": detected,
            "joint_parents": len(joint),
            "healthy_controls": len(controls),
            "healthy_hours": sum(p["cutoff"] for p in healthy),
            "episodes": burden,
        },
    )
    novelty = detected > 0 and bool(controls) and burden["unknown"] <= burden["forest"]
    check("novelty", shared["gates"]["novelty"]["passed"], novelty)
    # The locked CLI separately verifies file integrity and calibration binding.
    allowed = novelty and all(shared["gates"][k]["passed"] for k in ("integrity", "calibration"))
    check("shared outcome", shared["passed"], allowed)
    count = 0
    approved = []
    for name, result in report["profiles"].items():
        test = [p for p in rows if p["split"] == "test" and p["profile"] == name]
        count += profile_checks(name, result, test, allowed, test_per_profile)
        if result["targets_met"]:
            approved.append(name)
    return {"seed": seed, "parents": len(rows), "paired": count, "qualified": sorted(approved)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--seed", type=int, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.home, args.seed)))
