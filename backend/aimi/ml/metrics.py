"""Predeclared metric denominators. Empty denominators remain unavailable."""

import math
import operator
from collections import Counter
from statistics import median

import numpy as np
from sklearn.metrics import average_precision_score

from .data import DAYS, DRIVERS


def ratio(n, d):
    return n / d if d else None


def middle(values):
    return float(median(values)) if values else None


def lifetime(actual, predictions):
    """All eligible truths count towards tolerance, including abstentions."""
    errors = []
    widths = []
    covered = within = 0
    for truth, hours in zip(actual, predictions, strict=True):
        if truth is None and hours is None:
            continue
        if not math.isfinite(truth) or truth < 0:
            raise ValueError("invalid lifetime target")
        if hours is None:
            continue
        early, point, late = hours
        if not 0 <= early <= point <= late or not math.isfinite(late):
            raise ValueError("invalid hours")
        errors.append(point - truth)
        covered += int(early <= truth <= late)
        widths.append(late - early)
        within += int(abs(errors[-1]) <= max(10, 0.1 * truth))
    n = len(errors)
    return {
        "eligible": len(actual),
        "issued": n,
        "unavailable": len(actual) - n,
        "mean_width": ratio(sum(widths), n),
        "covered": covered,
        "coverage": ratio(covered, n),
        "within": within,
        "within_tolerance": ratio(within, len(actual)),
        "bias": ratio(sum(errors), n),
        "rmse": math.sqrt(sum(e * e for e in errors) / n) if n else None,
        "mae": ratio(sum(map(abs, errors)), n),
        "median_absolute_error": middle(list(map(abs, errors))),
    }


def detection(parents, key):
    tp = fn = fp = episodes = hours = 0
    leads = []
    for p in parents:
        warned = p["warnings"][key]
        if p["role"] == 0:
            fp += bool(warned)
            episodes += len(warned)
            hours += p["cutoff"]
        elif warned:
            tp += 1
            if p["crossing"] is not None:
                leads.append(p["crossing"] - warned[0])
        else:
            fn += 1
    return {
        "tp": tp,
        "fn": fn,
        "fp": fp,
        "recall": ratio(tp, tp + fn),
        "precision": ratio(tp, tp + fp),
        "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "healthy_hours": hours,
        "episodes": episodes,
        "false_per_1000h": ratio(episodes * 1000, hours),
        "median_lead": middle(leads),
        "lead_count": len(leads),
    }


def classification(parents):
    confusion = np.zeros((3, 3), dtype=int)
    loss = 0.0
    for p in parents:
        confusion += p["confusion"]
        loss += p["loss"]
    total = int(confusion.sum())
    stats = {}
    f1 = []
    for j, name in enumerate(DRIVERS):
        tp = int(confusion[j, j])
        actual = int(confusion[j].sum())
        called = int(confusion[:, j].sum())
        result = ratio(2 * tp, actual + called)
        stats[name] = {
            "precision": ratio(tp, called),
            "recall": ratio(tp, actual),
            "f1": result,
            "correct": tp,
            "actual": actual,
            "predicted": called,
        }
        if result is not None:
            f1.append(result)
    return {
        "classes": stats,
        "order": list(DRIVERS),
        "confusion": confusion.tolist(),
        "macro_f1": ratio(sum(f1), len(f1)),
        "log_loss": ratio(loss, total),
        "scored": total,
        "wrong_pattern": sum(p["wrong_pattern"] for p in parents),
        "unknown_to_known": sum(p["unknown_to_known"] for p in parents),
    }


def _novelty(parents):
    stress = any(p["split"] == "stress" for p in parents)
    cases = [
        p
        for p in parents
        if p["max_novelty"] is not None
        and (not stress or p["perturbation"] in ("joint", "control"))
    ]
    labels = [int(bool(p["role"])) for p in cases]
    scores = [p["max_novelty"] for p in cases]
    return {
        "pr_area": float(average_precision_score(labels, scores))
        if len(set(labels)) == 2
        else None,
        "positive": sum(labels),
        "negative": len(labels) - sum(labels),
        "confirmed_unknown": sum(bool(p["warnings"]["unknown"]) and p["role"] == 3 for p in cases),
    }


def _pair(rows, key):
    paired = [row for row in rows if row["model"] is not None and row["formula"] is not None]
    eligible = lifetime([row["truth"] for row in rows], [row[key] for row in rows])
    matched = lifetime([row["truth"] for row in paired], [row[key] for row in paired])
    return {
        **eligible,
        "paired": len(paired),
        "paired_metrics": matched,
        "median_absolute_error": matched["median_absolute_error"],
    }


def summary(parents):
    eligible = [p for p in parents if p["role"] in (1, 2) and p["crossing"] is not None]
    lead = [
        p
        for p in parents
        if p["crossing"] is not None and p["warnings"]["formula"] and p["warnings"]["model"]
    ]
    paired = [p for p in eligible if p["first"] and p["first"]["model"] and p["first"]["formula"]]
    first = [p["first"] or {"truth": None, "model": None, "formula": None} for p in eligible]
    updates = [row for p in eligible for row in p["updates"]]
    later = [
        row
        for p in eligible
        if p["first"]
        for row in p["updates"]
        if row["usage"] > p["first"]["usage"]
    ]
    censored = sum(p["censored"] for p in parents)
    result = {
        "parents": len(parents),
        "crossings": len(eligible),
        "paired_lead": len(lead),
        "paired_durations": sorted({p["days"] for p in paired}),
        "paired_drivers": sorted({DRIVERS[p["role"]] for p in paired}),
        "censored": censored,
        "abstentions": dict(Counter(p["reason"] for p in eligible if p["reason"])),
        "novelty": _novelty(parents),
        "classification": classification(parents),
    }
    for key in ("forest", "classifier", "formula", "model", "unknown"):
        result[key] = detection(parents, key)
        if key in ("model", "formula"):
            result[key].update(
                _pair(first, key),
                censored=censored,
                updates=_pair(updates, key),
                later=_pair(later, key),
                unpaired_median_lead=result[key]["median_lead"],
                median_lead=middle([p["crossing"] - p["warnings"][key][0] for p in lead]),
            )
    return result


OPERATORS = {
    ">=": operator.ge,
    "<=": operator.le,
    ">": operator.gt,
    "<": operator.lt,
    "==": operator.eq,
}


def gate(value, comparison, target):
    valid = all(isinstance(n, (int, float)) and math.isfinite(n) for n in (value, target))
    return {
        "value": value,
        "operator": comparison,
        "target": target,
        "passed": bool(valid and OPERATORS[comparison](value, target)),
    }


def decide(gates):
    failed = [k for k, v in gates.items() if not v["passed"]]
    return {"passed": not failed, "reasons": failed, "gates": gates}


def qualify(metrics, shared, revision):
    model, formula = metrics["model"], metrics["formula"]
    decision = decide(
        {
            "recall": gate(model["recall"], ">=", 0.90),
            "precision": gate(model["precision"], ">=", 0.90),
            "false_per_1000h": gate(model["false_per_1000h"], "<=", 0.1),
            "lead": gate(model["median_lead"], ">", formula["median_lead"]),
            "error": gate(model["median_absolute_error"], "<", formula["median_absolute_error"]),
            "coverage_low": gate(model["coverage"], ">=", 0.75),
            "coverage_high": gate(model["coverage"], "<=", 0.90),
            "paired": gate(model["paired"], ">=", 10),
            "healthy_hours": gate(model["healthy_hours"], ">", 0),
            "durations": gate(len(set(DAYS) & set(metrics["paired_durations"])), "==", 5),
            "drivers": gate(len(set(DRIVERS[1:]) & set(metrics["paired_drivers"])), "==", 2),
        }
    )
    reasons = decision["reasons"] + ["shared." + key for key in shared["reasons"]]
    return {
        **metrics,
        "revision": revision,
        "status": "Blocked" if reasons else "Qualified",
        "targets_met": not reasons,
        "reasons": reasons,
        "gates": decision["gates"],
    }


def shared_gates(test, stress, *, integrity, calibration):
    joint = [p for p in stress if p["perturbation"] == "joint"]
    controls = [p for p in stress if p["perturbation"] == "control"]
    healthy = [p for p in test + stress if not p["role"]]
    unknown = sum(bool(p["warnings"]["unknown"]) for p in joint)
    burden = {key: sum(len(p["warnings"][key]) for p in healthy) for key in ("unknown", "forest")}
    challenge = {
        "confirmed_unknown": unknown,
        "joint_parents": len(joint),
        "healthy_controls": len(controls),
        "healthy_hours": sum(p["cutoff"] for p in healthy),
        "episodes": burden,
    }
    novelty = unknown > 0 and len(controls) > 0 and burden["unknown"] <= burden["forest"]
    return {
        **decide(
            {
                "integrity": gate(int(integrity), "==", 1),
                "calibration": gate(int(calibration), "==", 1),
                "novelty": gate(int(novelty), "==", 1),
            }
        ),
        "challenge": challenge,
    }
