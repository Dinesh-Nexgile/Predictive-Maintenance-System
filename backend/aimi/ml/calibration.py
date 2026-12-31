"""Split conformal calibration for the first independent confirmed checkpoint only."""

import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np

SELECTION = "v1/first-confirmed-supported-before-crossing/per-parent"
PROFILE_SELECTION = "v2/first-confirmed-supported-before-crossing/per-profile"
ALPHA = 0.20


def _update(h, array):
    values = np.asarray(array)
    h.update(str((values.shape, values.dtype.descr)).encode())
    h.update(values.tobytes())


def regressor_checksum(life):
    """Bind the learned scalar intercept and all prediction trees across Joblib reloads."""
    h = hashlib.sha256(type(life).__name__.encode())
    h.update(json.dumps(life.get_params(), sort_keys=True, default=str).encode())
    _update(h, life._baseline_prediction)
    for trees in life._predictors:
        for tree in trees:
            _update(h, tree.nodes)
            _update(h, tree.raw_left_cat_bitsets)
            _update(h, tree.binned_left_cat_bitsets)
    return h.hexdigest()


def conformal_radius(actual, predicted):
    y, p = (np.asarray(a, dtype=np.float64) for a in (actual, predicted))
    if (
        y.ndim != 1
        or y.shape != p.shape
        or not np.isfinite(y).all()
        or not np.isfinite(p).all()
        or np.any(y < 0)
        or np.any(p < 0)
    ):
        raise ValueError("invalid calibration arrays")
    n = len(y)
    k = (4 * (n + 1) + 4) // 5
    if n < 10 or k > n:
        raise ValueError("insufficient independent calibration parents")
    return float(np.partition(np.abs(y - p), k - 1)[k - 1])


def radius(calibration, checksum, profile=None):
    if (
        not calibration
        or not calibration.get("valid")
        or not checksum
        or checksum != calibration.get("regressor_checksum")
    ):
        raise ValueError("missing or mismatched calibration")
    selection = calibration.get("selection", SELECTION)
    if selection == PROFILE_SELECTION:
        ranges = calibration.get("profile_q")
        q = ranges.get(profile) if isinstance(ranges, dict) and isinstance(profile, str) else None
    elif selection == SELECTION:
        q = calibration.get("q")
    else:
        raise ValueError("unknown calibration selection")
    if type(q) not in (int, float) or not math.isfinite(q) or q < 0:
        raise ValueError("invalid profile radius")
    return q


def interval(point, calibration, checksum, profile=None):
    q = radius(calibration, checksum, profile)
    if type(point) not in (int, float, np.float32, np.float64):
        raise ValueError("missing prediction")
    if not math.isfinite(point + q) or point < 0:
        raise ValueError("invalid remaining-life interval")
    return max(0.0, point - q), point, point + q


def summarize(members, profiles, checksum, *, selection=SELECTION):
    from . import data

    parents = [r["parent"] for r in members]
    if len(parents) != len(set(parents)):
        raise ValueError("duplicate calibration parent")
    n = len(members)
    q = (
        conformal_radius([m["actual"] for m in members], [m["predicted"] for m in members])
        if n >= 10
        else None
    )
    grouped = {code: [] for code in profiles}
    for member in members:
        grouped[member["profile"]].append(member)
    counts = {code: len(group) for code, group in grouped.items()}
    short = [code for code, count in counts.items() if count < 10]
    summary = {
        "n": n,
        "k": (4 * (n + 1) + 4) // 5,
        "alpha": ALPHA,
        "q": q,
        "cohort_digest": data.digest(sorted(members, key=lambda m: m["parent"])),
        "regressor_checksum": checksum,
        "counts": counts,
        "shortfall": short,
        "valid": bool(counts) and not short and q is not None,
        "selection": selection,
    }
    if selection == PROFILE_SELECTION:
        summary["profile_q"] = {
            code: (
                conformal_radius([m["actual"] for m in group], [m["predicted"] for m in group])
                if len(group) >= 10
                else None
            )
            for code, group in grouped.items()
        }
    elif selection != SELECTION:
        raise ValueError("unknown calibration selection")
    return summary


def calibrate(path, dataset, models, policy, candidate_digest, *, selection=SELECTION):
    from . import data, scoring

    members = []
    exclusions = {}
    for code, parents, rows in data.batches(path, dataset, "calibration"):
        counts = Counter(
            {
                "healthy": 0,
                "missed": 0,
                "censored": 0,
                "ineligible": 0,
                "eligible": 0,
                "invalid_prediction": 0,
            }
        )
        predictions = scoring.model_scores(models, rows["x"])
        evidence = scoring.sequences(parents, rows, predictions, policy)
        for item in parents:
            section = scoring.section(item)
            checkpoint = scoring.first_confirmed(rows[section], scoring.cut(evidence, section))
            if item["role"] == 0:
                counts["healthy"] += 1
            elif item["censored"]:
                counts["censored"] += 1
            elif checkpoint is None:
                counts[
                    "ineligible"
                    if not item["count"] or evidence["known"][section].any()
                    else "missed"
                ] += 1
            elif predictions["point"][item["offset"] + checkpoint] < 0:
                # Record an abstention. Never replace the first checkpoint
                # with a later observation selected after seeing its residual.
                counts["invalid_prediction"] += 1
            else:
                counts["eligible"] += 1
                i = item["offset"] + checkpoint
                members.append(
                    {
                        "parent": item["parent"],
                        "profile": code,
                        "usage": float(rows["usage"][i]),
                        "actual": float(rows["target"][i]),
                        "predicted": float(predictions["point"][i]),
                    }
                )
        exclusions[code] = dict(counts)
    summary = summarize(
        members, data.PROFILES, regressor_checksum(models["life"]), selection=selection
    )
    summary.update(exclusions=exclusions, candidate_digest=candidate_digest)
    Path(path, "calibration.json").write_text(
        data.canonical({"summary": summary, "members": members}), "utf8"
    )
    return summary
