"""Controlled, isolated release fixtures for DR-04 service and browser tests only."""

import numpy as np
from aimi.core import db
from aimi.ml import artifacts, calibration, data, features, training
from aimi.pm import registry
from aimi.pm.catalogue import digest
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    IsolationForest,
)
from threadpoolctl import threadpool_limits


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
        "training": {"split_counts": {"test": 1600}, "configuration": {"test_fixture": True}},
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
    gate = {"value": 1, "target": 1, "operator": "==", "passed": True}
    report = {
        "candidate_digest": bundle,
        "data_sha256": meta["data_sha256"],
        "shared": {
            "passed": True,
            "gates": {k: gate for k in ("integrity", "calibration", "novelty")},
        },
        "profiles": {},
    }
    for code, rev in meta["revisions"].items():
        eligible = code in ("L01", "L02")
        gates = dict.fromkeys(
            (
                "recall",
                "precision",
                "false_per_1000h",
                "lead",
                "error",
                "coverage_low",
                "coverage_high",
                "paired",
                "healthy_hours",
                "durations",
                "drivers",
            ),
            gate,
        )
        if not eligible:
            gates["paired"] = {**gate, "value": 0, "passed": False}
        report["profiles"][code] = {
            "revision": rev,
            "status": "Qualified" if eligible else "Blocked",
            "targets_met": eligible,
            "reasons": [] if eligible else ["paired"],
            "gates": gates,
            "by_duration": {"7": {"paired": 3}},
            "model": {"paired": 12 if eligible else 0},
            "formula": {"paired": 12 if eligible else 0},
        }
    report["digest"] = digest(report)
    final = artifacts.seal(home, candidate, report)
    db.write(home / "aimi.db", lambda c: registry.register(c, final, report))
    return bundle
