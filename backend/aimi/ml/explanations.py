"""Local sensitivity, measured as original minus matched-healthy substitution.

Effects overlap. They are neither additive attributions nor evidence of causation.
"""

import math

import numpy as np

from . import features

METRICS = ("novelty", "score", "hours")


def _finite(value):
    if not math.isfinite(value):
        raise ValueError("nonfinite output")
    return float(value)


def detector(models, x):
    batch = np.asarray([x], dtype=np.float64)
    novelty = _finite(-models["forest"].score_samples(batch)[0])
    classifier = models["fault"]
    probabilities = classifier.predict_proba(batch)[0]
    return novelty, {
        str(k): _finite(v) for k, v in zip(classifier.classes_, probabilities, strict=True)
    }


def predict(models, x):
    estimate = _finite(models["life"].predict(np.asarray([x], dtype=np.float64))[0])
    if estimate < 0:
        raise ValueError("negative prediction")
    return estimate


def explain(inputs, signals, reference, models, policy, *, novelty, winner, score, point):
    results = []
    for slot, signal in enumerate(signals):
        effect = {
            "signal": signal["code"],
            "unit": signal["unit"],
            "novelty": None,
            "score": None,
            "hours": None,
            "reason": None,
        }
        results.append(effect)
        try:
            x = features.perturb(inputs, slot, reference)
            outside = features.unsupported(x, policy)
            perturbed, scores = detector(models, x)
            effect["score"] = _finite(score - scores[winner])
            effect["novelty"] = _finite(novelty - perturbed)
        except Exception:  # noqa: BLE001 - estimator or I/O failure must preserve statistical operation
            effect["reason"] = "invalid perturbation"
            continue
        if point is None:
            effect["reason"] = "no eligible lifetime prediction"
        elif outside:
            effect["reason"] = "outside support: " + outside
        else:
            try:
                effect["hours"] = _finite(point - predict(models, x))
            except Exception:  # noqa: BLE001 - estimator or I/O failure must preserve statistical operation
                effect["reason"] = "lifetime prediction unavailable"

    def order(row, key):
        value = row[key]
        return (value is None, -abs(value or 0), row["signal"])

    rankings = {
        key: [
            r["signal"] for r in sorted(results, key=lambda r: order(r, key)) if r[key] is not None
        ]
        for key in METRICS
    }
    return sorted(results, key=lambda r: order(r, "novelty")), rankings
