"""Controlled, isolated release fixtures for DR-04 service and browser tests only."""

import numpy as np
from aimi.core import db
from aimi.ml import artifacts, calibration, data, features, metrics, training
from aimi.pm import registry
from aimi.pm.catalogue import digest
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    IsolationForest,
)
from threadpoolctl import threadpool_limits


def _evaluation(meta):
    """Controlled challenge and matched predictions, never qualification evidence."""
    healthy = {
        "role": 0,
        "cutoff": 200,
        "perturbation": "control",
        "warnings": {"unknown": [], "forest": [], "formula": [], "model": []},
    }
    drift = {
        "role": 1,
        "crossing": 100,
        "warnings": {"unknown": [], "forest": [], "formula": [80], "model": [70]},
    }
    joint = {
        **drift,
        "role": 3,
        "perturbation": "joint",
        "crossing": None,
        "warnings": {**drift["warnings"], "unknown": [70]},
    }
    faults = [dict(drift, role=1 + i % 2, days=data.DAYS[i % len(data.DAYS)]) for i in range(48)]
    test = [healthy] * 32 + faults
    stress = [healthy] * 200 + [joint] * 200 + [dict(drift, perturbation="other")] * 400
    aggregate = test * len(meta["revisions"])
    shared = metrics.shared_gates(
        aggregate, stress, integrity=True, calibration=meta["calibration"]["valid"]
    )

    def summary(rows):
        return {
            "parents": len(rows),
            **{k: metrics.detection(rows, k) for k in ("unknown", "forest")},
        }

    report = {
        "candidate_digest": meta["candidate_digest"],
        "data_sha256": meta["data_sha256"],
        "calibration_digest": digest(meta["calibration"]),
        "aggregate": summary(aggregate),
        "stress": summary(stress),
        "shared": shared,
        "profiles": {},
    }
    for code, rev in meta["revisions"].items():
        # Two qualified controls and eighteen genuine shortfalls on paired examples.
        n = 12 if code in ("L01", "L02") else 9
        truth = [60] * (n - 2) + [80, 80]
        matched = faults[:n]
        values = {
            "paired_durations": sorted({row["days"] for row in matched}),
            "paired_drivers": sorted({data.DRIVERS[row["role"]] for row in matched}),
            "by_duration": {
                str(day): {"paired": sum(p["days"] == day for p in matched)} for day in data.DAYS
            },
        }
        for key, forecast in (("model", [50, 60, 70]), ("formula", [30, 40, 50])):
            paired = metrics.lifetime(truth, [forecast] * n)
            values[key] = {
                **metrics.detection(test, key),
                **paired,
                "paired": n,
                "paired_metrics": paired,
            }
        report["profiles"][code] = metrics.qualify(values, shared, rev)
    return {**report, "digest": digest(report)}


def install(home, seed):
    rng = np.random.default_rng(seed)
    points = rng.normal(0, 0.25, (90, 42))
    with threadpool_limits(limits=1):
        models = {
            "forest": IsolationForest(n_estimators=5, random_state=seed).fit(points),
            "fault": HistGradientBoostingClassifier(
                max_iter=3, early_stopping=False, random_state=seed
            ).fit(points, ["primary_drift"] * 80 + ["normal"] * 5 + ["alternate_drift"] * 5),
            "life": HistGradientBoostingRegressor(
                max_iter=3, early_stopping=False, random_state=seed
            ).fit(points, np.full(90, 60.0)),
        }
    checks = training.model_checksums(models)
    members = [
        {"profile": k, "parent": f"{k}-{i}", "actual": 80, "predicted": 60}
        for k in data.PROFILES
        for i in range(12)
    ]
    meta = {
        "seed": seed,
        "versions": training.versions(),
        "schema": features.SCHEMA,
        "classes": sorted(data.DRIVERS),
        "checksums": checks,
        "data_sha256": digest(members),
        "selection": calibration.SELECTION,
        "calibration": calibration.summarize(members, data.PROFILES, checks["life"]),
        "revisions": {k: v["revision"] for k, v in data.PROFILES.items()},
        "training": {
            "split_counts": {k: v * len(data.PROFILES) for k, v in data.PARTITIONS.items()},
            "configuration": {"test_fixture": True},
        },
        "policy": {
            "minimum": [-10000.0] * 42,
            "maximum": [10000.0] * 42,
            "joint_low": [-0.01] * 3,
            "joint_high": [0.01] * 3,
            "known_cutoff": 0.55,
            "novelty_cutoff": 0.90,
        },
        "references": {k: {"low": [0.0] * 3, "high": [0.0] * 3} for k in data.PROFILES},
    }
    meta["candidate_digest"] = training.identity(meta)
    bundle = artifacts.save(home, models, meta, points[:4].tolist())
    candidate, _ = artifacts.candidate(home, seed)
    report = _evaluation(meta)
    final = artifacts.seal(home, candidate, report)
    db.write(home / "aimi.db", lambda c: registry.register(c, final, report))
    return bundle
