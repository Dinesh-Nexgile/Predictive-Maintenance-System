"""Independent oracles for cohort integrity, fit masks, calibration and qualification."""

import json
import math
from collections import Counter
from copy import deepcopy

import numpy as np
import pytest
from aimi.feed.simulation import HOUR, _measure, _noise
from aimi.ml import (
    calibration,
    comparison,
    data,
    evaluation,
    explanations,
    features,
    metrics,
    scoring,
    training,
)
from aimi.pm import runtime
from aimi.pm.forecasting import choose, estimate
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    IsolationForest,
)
from threadpoolctl import threadpool_limits


def test_preassigned_8800_parent_plan():
    parents = list(data.plan())
    assert len(parents) == 8800
    assert data.verify_splits(parents, generated=False)["independent"] == 8800
    development = list(data.plan(sample=True))
    assert data.verify_splits(parents + development, generated=False)["independent"] == 9000
    assert Counter(i["split"] for i in parents) == {
        "train": 4800,
        "validation": 800,
        "calibration": 800,
        "test": 1600,
        "stress": 800,
    }
    for code in data.PROFILES:
        for split, n in data.PARTITIONS.items():
            group = [p for p in parents if p["split"] == split and p["profile"] == code]
            assert len(group) == n
            if split == "stress":
                continue
            assert Counter(i["role"] for i in group) == {
                0: n * 4 // 10,
                1: n * 3 // 10,
                2: n * 3 // 10,
            }
            for days in data.DAYS:
                at = [p for p in group if p["days"] == days]
                assert len(at) == n // 5 and {i["role"] for i in at} == {0, 1, 2}
    with pytest.raises(ValueError):
        list(data.plan(20260601))


@pytest.mark.parametrize(
    "bad", ["parent", "variant", "trajectory", "streams", "demo_seed", "demo_tag"]
)
def test_reject_cross_partition_leakage(bad):
    a, b = list(data.plan(sample=True))[::20][:2]
    a["trajectory"] = "one"
    b["trajectory"] = "two"
    if bad == "demo_seed":
        b["seed"] = 20260601
    elif bad == "demo_tag":
        b["variant"] = "LV-07-copy"
    else:
        b[bad] = a[bad]
    with pytest.raises(ValueError):
        data.verify_splits([a, b])


def test_replay_90_day_pressure_and_formula():
    item = next(
        p
        for p in data.plan()
        if p["split"] == "validation"
        and p["profile"] == "N01"
        and p["role"] == 1
        and p["days"] == 90
        and not p["short"]
        and p["perturbation"] == "none"
    )
    h = data.history(item)
    assert h["crossing"] == h["onset"] + math.ceil(90 * h["hours"] / h["severity"])
    assert not h["censored"] and h["follow_up"] > 1000
    rows, eligible = data.checkpoints(item, h)
    assert eligible == len(rows) > 100
    signal = data.PROFILES["N01"]["signals"][0]
    writer = {"code": "S05", "severity": h["severity"], "days": 90, "state": "running"}

    def stamp(t):
        day, hour = divmod(int(t), h["hours"])
        return (24 * day + hour) * HOUR

    writer["start_at"] = stamp(h["onset"])
    for index in rows["index"][::20]:
        at = stamp(h["usage"][index])
        noise = (signal["high"] - signal["low"]) * _noise(
            item["streams"]["noise"], item["parent"], signal["code"], 1, at
        )
        expected = _measure(
            signal,
            {"hours_per_day": h["hours"]},
            writer,
            h["center"][index, 0],
            noise,
            "steady",
            at,
            0,
            0,
            [],
        )
        assert h["raw"][index, 0] == pytest.approx(expected)
    indices = rows["index"][[0, 20, -2]]
    actual = comparison.formula(h, indices, item["profile"])
    for idx, prediction in zip(indices, actual, strict=True):
        forecasts = []
        for j, s in enumerate(data.PROFILES["N01"]["signals"]):
            samples = [
                {
                    "value": float(h["raw"][i, j]),
                    "usage": float(h["usage"][i]),
                    "unit": s["unit"],
                    "direction": s["direction"],
                    "offset": float(h["offset"][i, j]),
                    "threshold": s["threshold"],
                    "context": {"state": "steady"},
                }
                for i in range(idx - 71, idx + 1)
            ]
            forecasts.append({"signal_id": s["code"], "hours": estimate(samples).hours})
        selected = choose(forecasts)
        if selected:
            np.testing.assert_allclose(prediction, selected["hours"], atol=1e-9)
        else:
            assert prediction is None


def test_fit_masks_and_censored_parent():
    rows = np.zeros(8, dtype=data.DTYPE)
    rows["health"] = [1, 0, 0, 0, 0, 0, 0, 0]
    rows["progress"] = [0, 0, 0.14, 0.15, 0.6, 0.5, 0.9, 0]
    rows["target"] = [0, 0, 10, 20, 30, np.nan, 40, 60]
    result = training.masks(rows, np.array([0, 0, 1, 1, 2, 2, 3, 1]))
    assert np.flatnonzero(result["forest"]).tolist() == [0]
    assert np.flatnonzero(result["fault"]).tolist() == [0, 3, 4, 5]
    assert np.flatnonzero(result["life"]).tolist() == [2, 3, 4]
    item = next(p for p in data.plan() if p["short"] and p["days"] == 90)
    h = data.history(item)
    assert h["censored"] and h["crossing"] is None
    rows, n = data.checkpoints(item, h)
    assert len(rows) <= data.CAP and n > data.CAP and np.isnan(rows["target"]).all()


def test_conformal_binding_first_checkpoint_and_invalid_cases():
    y = np.arange(1, 11, dtype=float)
    q = calibration.conformal_radius(y, np.zeros(10))
    assert q == 9 and calibration.conformal_radius(y[::-1], np.zeros(10)) == 9
    assert calibration.conformal_radius(y, y) == 0
    binding = {"regressor_checksum": "matched", "valid": True, "q": q}
    assert calibration.interval(6, binding, "matched") == (0, 6, 15)
    for bad in (np.zeros(9), np.ones(11), -y, y[:, None], y * np.nan, y * np.inf):
        with pytest.raises(ValueError):
            calibration.conformal_radius(y, bad)
    with pytest.raises(ValueError):
        calibration.conformal_radius(y[:9], np.zeros(9))
    for invalid in (
        {},
        {**binding, "q": None},
        {**binding, "q": float("inf")},
        {**binding, "q": -1},
        {**binding, "valid": False},
        {**binding, "regressor_checksum": "stale"},
    ):
        with pytest.raises(ValueError):
            calibration.interval(6, invalid, "matched")
    with pytest.raises(ValueError):
        calibration.interval(-1, binding, "matched")
    members = [
        {"profile": code, "parent": f"{code}-{i}", "actual": 10, "predicted": 12}
        for code in ("A", "B")
        for i in range(10)
    ]
    assert calibration.summarize(members, ["A", "B"], "life")["valid"]
    short = calibration.summarize(members[:-1], ["A", "B"], "life")
    assert not short["valid"] and short["shortfall"] == ["B"]
    with pytest.raises(ValueError):
        calibration.summarize(members + [members[0]], ["A", "B"], "life")
    rows = np.zeros(4, dtype=data.DTYPE)
    rows["usage"] = [96, 72, 88, 80]
    assert scoring.first_confirmed(rows, {"eligible": [True, False, True, True]}) == 3
    assert scoring.first_confirmed(rows, {"eligible": [False] * 4}) is None


def test_denominators_strict_ties_and_global_gates():
    actual = metrics.lifetime([10, 10, 10], [(0, 7, 10), (10, 14, 14), None])
    assert actual["bias"] == 0.5 and actual["mae"] == 3.5 and actual["rmse"] == math.sqrt(12.5)
    assert (
        actual["coverage"] == 1
        and actual["within_tolerance"] == 2 / 3
        and actual["mean_width"] == 7
    )
    assert metrics.lifetime([], [])["median_absolute_error"] is None
    for bad in ((-1, 0, 0), (2, 1, 3), (0, 2, math.inf)):
        with pytest.raises(ValueError):
            metrics.lifetime([10], [bad])
    model = {
        "recall": 0.9,
        "precision": 0.9,
        "false_per_1000h": 0.1,
        "median_lead": 12,
        "median_absolute_error": 3,
        "coverage": 0.75,
        "paired": 10,
        "healthy_hours": 200,
    }
    baseline = {"median_lead": 11, "median_absolute_error": 4}
    summary = {
        "model": model,
        "formula": baseline,
        "paired_durations": data.DAYS,
        "paired_drivers": ["primary_drift", "alternate_drift"],
    }
    shared = {"reasons": []}
    for value in (0.75, 0.9):
        model["coverage"] = value
        assert metrics.qualify(summary, shared, 1)["targets_met"]
    for key, value in [
        ("median_lead", 11),
        ("median_absolute_error", 4),
        ("coverage", 0.900001),
        ("coverage", 0.7499),
        ("paired", 9),
        ("healthy_hours", 0),
        ("recall", None),
        ("precision", 0.89),
    ]:
        attempt = {**summary, "model": {**model, key: value}}
        assert not metrics.qualify(attempt, shared, 1)["targets_met"]
    assert metrics.qualify(summary, {"reasons": ["novelty"]}, 1)["reasons"] == ["shared.novelty"]
    unknown = {"perturbation": "joint", "role": 3, "warnings": {"unknown": [3]}}
    healthy = {
        "perturbation": "control",
        "role": 0,
        "cutoff": 50,
        "warnings": {"unknown": [], "forest": []},
    }
    assert metrics.shared_gates([], [unknown, healthy], integrity=True, calibration=True)["passed"]
    healthy["warnings"]["unknown"] = [5]
    assert metrics.shared_gates([], [unknown, healthy], integrity=True, calibration=True)[
        "reasons"
    ] == ["novelty"]


def test_reproducibility_all_stages_and_locked_evaluation(tmp_path):
    one, two = tmp_path / "one", tmp_path / "two"
    meta = data.generate(one, sample=True)
    assert meta["data_sha256"] == data.generate(two, sample=True)["data_sha256"]
    assert data.generate(one, sample=True)["data_sha256"] == meta["data_sha256"]
    with pytest.raises(ValueError):
        data.generate(one, seed=1, sample=True)
    models, m = training.train(one)
    _, matched = training.train(two)
    assert (
        m["checksums"] == matched["checksums"]
        and m["candidate_digest"] == matched["candidate_digest"]
    )
    assert m["training"]["validation"] == matched["training"]["validation"]
    assert set(models) == {"forest", "fault", "life"} and m["classes"] == sorted(data.DRIVERS)
    assert isinstance(models["forest"], IsolationForest)
    assert isinstance(models["fault"], HistGradientBoostingClassifier)
    assert isinstance(models["life"], HistGradientBoostingRegressor)
    assert models["life"].loss == "absolute_error"
    with threadpool_limits(limits=1):
        for horizon in data.DAYS:
            _check_causal_replay(models, m, horizon)
    assert models["forest"].n_jobs == 1 and models["forest"].max_samples == "auto"
    for name in ("fault", "life"):
        assert models[name].max_iter == 100 and models[name].early_stopping is False
    altered = deepcopy(m)
    altered["policy"]["known_cutoff"] = 0.99
    with pytest.raises(ValueError, match="candidate"):
        evaluation.evaluate(one, models, altered)
    assert not (one / "evaluation.lock.json").exists()
    report = evaluation.evaluate(one, models, m)
    assert len(report["profiles"]) == 20 and not report["shared"]["passed"]
    assert all(p["status"] == "Blocked" for p in report["profiles"].values())
    assert evaluation.evaluate(one, models, m)["digest"] == report["digest"]
    assert len((one / "outcomes.jsonl").read_text("utf8").splitlines()) == 80
    with pytest.raises(ValueError):
        training.train(one)
    (one / "outcomes.jsonl").write_bytes(b"")
    with pytest.raises(ValueError):
        evaluation.evaluate(one, models, m)
    checksum = two / "L01-train.npy"
    with checksum.open("r+b") as file:
        file.seek(-1, 2)
        file.write(b"X")
    with pytest.raises(ValueError):
        next(data.batches(two, data.read(two), "train"))
    invalid = json.loads((two / "dataset.json").read_text("utf8"))
    invalid["seed"] = 100
    (two / "dataset.json").write_text(json.dumps(invalid), "utf8")
    with pytest.raises(ValueError):
        data.read(two)


def _check_causal_replay(models, meta, days):
    """DR-04.T13, replay a development branch with unseen future labels changed."""
    parent = next(
        p
        for p in data.plan(sample=True)
        if p["profile"] == "L01"
        and p["split"] == "validation"
        and p["days"] == days
        and p["role"] == 1
    )
    source = {**parent, "short": False, "perturbation": "none", "offset": 0}
    h = data.history(source)
    cache, n = data.checkpoints(source, h)
    source["count"] = n
    outputs = scoring.model_scores(models, cache["x"])
    policy = meta["policy"]
    flags = scoring.sequences([source], cache, outputs, policy)
    eligible = np.flatnonzero(flags["eligible"] & (outputs["point"] >= 0))
    ix = int(eligible[0]) if eligible.size else n - 1
    cutoff = cache["index"][ix]
    signals = [{**s, "component_signal_id": s["code"]} for s in data.PROFILES["L01"]["signals"]]
    history = []
    for t in range(cutoff - 71, cutoff + 1):
        for slot, s in enumerate(signals):
            history.append(
                {
                    "id": f"{t}-{slot}",
                    "component_signal_id": s["code"],
                    "value": h["raw"][t, slot],
                    "unit": s["unit"],
                    "observed_at": t,
                    "received_at": t,
                    "usage_reading": h["usage"][t],
                    "context": {
                        "epoch": 1,
                        "state": "steady",
                        "ambient": h["ambient"][t],
                        "load": "high" if h["load"][t] else "low",
                    },
                }
            )
    reference = meta["references"]["L01"]
    window = features.build(history, signals, cutoff=cutoff, epoch=1, revision=1)
    altered = [
        {**row, "hidden_class": "alternate_drift", "future_crossing": 0, "seed": -1}
        for row in history
    ]
    altered += [{**history[-1], "observed_at": cutoff + 1, "received_at": cutoff + 2, "value": -99}]
    replay = features.build(altered, signals, cutoff=cutoff, epoch=1, revision=1)
    np.testing.assert_array_equal(window["x"], cache["x"][ix])
    np.testing.assert_array_equal(window["x"], replay["x"])
    novelty, scores = explanations.detector(models, replay["x"])
    assert novelty == pytest.approx(outputs["novelty"][ix], abs=1e-9)
    np.testing.assert_allclose([scores[k] for k in data.DRIVERS], outputs["scores"][ix], atol=1e-9)
    x = window["x"]
    assert flags["joint"][ix] == any(
        v < lo or v > hi
        for v, lo, hi in zip(x[36:39], policy["joint_low"], policy["joint_high"], strict=True)
    )
    winner = max(scores, key=scores.get)
    point = None
    if eligible.size:
        point = explanations.predict(models, x)
        assert point == pytest.approx(outputs["point"][ix], abs=1e-9)
        # Controlled unit-test radius only. A development cohort never qualifies.
        binding = {"valid": True, "q": 9.0, "regressor_checksum": meta["checksums"]["life"]}
        result = {"problem_class": winner, "method": "formula"}
        packet = {
            "formula": {"hours": None},
            "channels": [{"signal_id": s["code"]} for s in signals],
        }
        runtime._life(packet, result, models, {**meta, "calibration": binding}, x, window)
        assert result["method"] == "model" and result["hours"] == [
            max(0, point - 9),
            point,
            point + 9,
        ]
    effects, _ = explanations.explain(
        replay,
        signals,
        reference,
        models,
        policy,
        novelty=novelty,
        winner=winner,
        score=scores[winner],
        point=point,
    )
    for slot, s in enumerate(signals):
        p = np.array(window["progress"])
        p[:, slot] = [reference[load][slot] for load in window["loads"]]
        alternative = features.vector(p, window["usage"], window["loads"][-1], window["ambient"])
        a, prob = explanations.detector(models, alternative)
        effect = next(e for e in effects if e["signal"] == s["code"])
        assert effect["novelty"] == pytest.approx(novelty - a)
        assert effect["score"] == pytest.approx(scores[winner] - prob[winner])
        if effect["hours"] is not None:
            assert effect["hours"] == pytest.approx(
                point - explanations.predict(models, alternative)
            )
