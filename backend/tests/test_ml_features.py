"""Causal golden vectors, support and signed healthy-context replay."""

from copy import deepcopy

import numpy as np
import pytest
from aimi.ml import data, features


def example():
    signals = [{**s, "component_signal_id": s["code"]} for s in data.PROFILES["L01"]["signals"]]
    observations = []
    for i in range(72):
        for j, s in enumerate(signals):
            low = s["low"]
            baseline = low + (s["high"] - low) * 0.25
            indicator = i * 0.01 if j != 2 else i * 0.005
            observations.append(
                {
                    "id": f"{i}.{j}",
                    "component_signal_id": s["code"],
                    "unit": s["unit"],
                    "revision": 1,
                    "observed_at": i,
                    "received_at": i + 1,
                    "usage_reading": float(i),
                    "value": baseline + (s["threshold"] - baseline) * indicator,
                    "context": {"state": "steady", "epoch": 1, "ambient": 27, "load": "low"},
                }
            )
    return observations, signals


def build(rows, signals):
    return features.build(rows, signals, cutoff=72, epoch=1, revision=1)


def test_exact_schema_slope_and_joint_products():
    rows, signals = example()
    result = build(rows, signals)
    x = result["x"]
    assert x.shape == (42,) and x.dtype == np.float64
    assert len(features.NAMES) == len(set(features.NAMES)) == len(features.UNITS) == 42
    assert features.indicators([160, 65], [200, 50], [120, 80]).tolist() == [0.5, 0.5]
    expected = []
    for factor in (0.01, 0.01, 0.005):
        expected.extend([1, factor * 71, 1 - factor * 71])
        for width in (5, 24, 72):
            # Closed-form arithmetic sequence mean, population SD and slope.
            expected.extend(
                [
                    factor * (71 - (width - 1) / 2),
                    factor * ((width**2 - 1) / 12) ** 0.5,
                    100 * factor,
                ]
            )
    square = sum(i**2 for i in range(48, 72)) / 24
    expected.extend([square * 0.0001, square * 0.00005, square * 0.00005, 0, 27, 71])
    np.testing.assert_allclose(x, expected, atol=1e-12)
    short = build([r for r in rows if r["component_signal_id"] != "T"], signals[:2])["x"]
    assert not short[24:36].any() and not short[37:39].any()
    assert short[36] == pytest.approx(expected[36])
    policy = {"minimum": x - 1, "maximum": x + 1}
    assert features.unsupported(x, policy) is None
    assert features.unsupported(x + 2, policy) == "primary_present"
    with pytest.raises(ValueError):
        features.unsupported(x[:-1], policy)
    with pytest.raises(ValueError):
        features.unsupported(x, {"minimum": x + 1, "maximum": x})


def test_cutoff_sort_dedup_and_healthy_replay():
    rows, signals = example()
    baseline = build(rows, signals)
    altered = [{**row, "future_fault": "never in X"} for row in reversed(rows)]
    altered.extend(
        [
            rows[-1],
            {**rows[-1], "value": 999, "received_at": 74},
            {**rows[0], "value": float("nan"), "observed_at": 90},
            {**rows[-1], "component_signal_id": "other"},
            {**rows[-1], "revision": 3},
        ]
    )
    replay = build(altered, signals)
    np.testing.assert_array_equal(replay["x"], baseline["x"])
    assert baseline["evidence_ids"] == replay["evidence_ids"]
    actual = features.perturb(baseline, 1, {"low": [0, 0.002, 0]})
    for row in rows:
        if row["component_signal_id"] == "P":
            row["value"] = 190 + (120 - 190) * 0.002
    np.testing.assert_allclose(actual, build(rows, signals)["x"], atol=1e-12)
    assert actual[36] != baseline["x"][36] and actual[38] != baseline["x"][38]
    assert actual[37] == baseline["x"][37]
    with pytest.raises(ValueError):
        features.perturb(baseline, 3, {})


@pytest.mark.parametrize("count", [19, 20, 23, 24, 71, 72])
def test_eligibility(count):
    assert features.eligibility(count, 80) == (count >= 20, count >= 72)
    assert features.eligibility(count, 80, last=73) == (count >= 20, False)
    assert features.eligibility(count, 80, last=72) == (count >= 20, count >= 72)


def test_invalid_measurements_and_epoch_rejection():
    rows, signals = example()
    for changed in (
        rows[1:],
        rows[:60],
        rows + [{**rows[0], "value": -999}],
        rows[:-1] + [{**rows[-1], "usage_reading": 1}],
        rows[:-1] + [{**rows[-1], "unit": "F"}],
    ):
        with pytest.raises(ValueError):
            build(changed, signals)
    for key, value in (
        ("epoch", 2),
        ("load", "hot"),
        ("state", "stopped"),
        ("environment", "unknown"),
    ):
        changed = deepcopy(rows)
        changed[0]["context"][key] = value
        with pytest.raises(ValueError):
            build(changed, signals)
    with pytest.raises(ValueError):
        build(rows, signals[::-1])
    with pytest.raises(ValueError):
        features.indicators([0], [1], [1])
    with pytest.raises(ValueError):
        features.indicators([float("inf")], [0], [1])
    with pytest.raises(ValueError):
        features.indicators([1], [0], [float("inf")])
    p = build(rows, signals)["progress"]
    u = np.arange(72)
    for args in [
        (p[:-1], u, 0, 30),
        (p, np.zeros(72), 0, 30),
        (p, u * 3, 0, 30),
        (p, u, 2, 30),
        (p, u, 0, None),
        (p, u - 1, 1, 20),
    ]:
        with pytest.raises(ValueError):
            features.vector(*args)


def test_cache_worker_and_explanation_use_exact_same_function():
    source = next(
        item
        for item in data.plan(sample=True)
        if item["split"] == "validation" and item["role"] == 1 and not item["short"]
    )
    h = data.history(source)
    checkpoints, _ = data.checkpoints(source, h)
    event = checkpoints[-1]
    i = event["index"]
    _, signals = example()
    rows = []
    for index in range(i - 71, i + 1):
        for slot, s in enumerate(signals):
            rows.append(
                {
                    "id": f"{index}:{slot}",
                    "component_signal_id": s["code"],
                    "observed_at": index,
                    "received_at": index,
                    "unit": s["unit"],
                    "usage_reading": h["usage"][index],
                    "value": h["raw"][index, slot],
                    "context": {
                        "epoch": 1,
                        "state": "steady",
                        "ambient": h["ambient"][index],
                        "load": "high" if h["load"][index] else "low",
                    },
                }
            )
    result = features.build(rows, signals, cutoff=i, epoch=1, revision=1)
    np.testing.assert_array_equal(event["x"], result["x"])
    replay = features.vector(
        result["progress"], result["usage"], result["loads"][-1], result["ambient"]
    )
    np.testing.assert_array_equal(event["x"], replay)


def test_live_bindings_use_full_site_bands_and_reject_wrong_references():
    import copy

    from aimi.ml import inputs

    profile = data.PROFILES["L03"]
    packet = {"profile": "L03", "revision": 1, "cutoff": 72, "epoch": 1, "channels": []}
    for template in profile["signals"]:
        samples = []
        for t in range(1, 73):
            lo = template["low"] + 2
            hi = template["high"] + 2
            samples.append(
                {
                    "id": t,
                    "observed_at": t,
                    "received_at": t,
                    "usage": t,
                    "unit": template["unit"],
                    "low": lo,
                    "high": (lo + hi) / 2,
                    "value": lo + 0.25 * (hi - lo),
                    "threshold": template["threshold"] + 2,
                    "direction": template["direction"],
                    "context": {
                        "state": "steady",
                        "environment": "high_altitude",
                        "ambient": 23.0,
                        "load": "low",
                        "epoch": 1,
                    },
                }
            )
        packet["channels"].append(
            {
                "unit": template["unit"],
                "code": template["code"],
                "signal_id": template["code"],
                "samples": samples,
            }
        )
    signals, window = inputs.from_channels(profile, packet)
    assert window["x"][1] == pytest.approx(0)
    assert signals[0]["high"] == profile["signals"][0]["high"] + 2
    for field, value in (("revision", 2), ("profile", "M01")):
        with pytest.raises(ValueError, match="incompatible profile"):
            inputs.from_channels(profile, {**packet, field: value})
    with pytest.raises(ValueError, match="unsupported context"):
        inputs.from_channels({**profile, "code": "L01"}, {**packet, "profile": "L01"})
    changed = copy.deepcopy(packet)
    changed["channels"][0]["unit"] = "wrong units"
    with pytest.raises(ValueError, match="incompatible profile"):
        inputs.from_channels(profile, changed)
    packet["channels"][0]["samples"][0]["threshold"] += 0.1
    with pytest.raises(ValueError, match="incompatible profile"):
        inputs.from_channels(profile, packet)
