"""Offline scoring with causal, independent checkpoint streaks and explicit abstentions."""

import numpy as np

from . import features
from .data import DRIVERS
from .hybrid import advance

# A left-edge sample becomes visible only after its one-hour reservation.
DELAY = 1


def visible(item, starts):
    minimum = 0 if not item["role"] else item["onset"]
    return sorted(
        {int(t) + DELAY for t in starts if t >= minimum and int(t) + DELAY < item["cutoff"]}
    )


def model_scores(models, x):
    classes = list(models["fault"].classes_)
    probs = models["fault"].predict_proba(x)
    forest = -models["forest"].score_samples(x)
    point = models["life"].predict(x)
    if (
        set(classes) != set(DRIVERS)
        or not np.isfinite(probs).all()
        or not np.isfinite(forest).all()
        or not np.isfinite(point).all()
    ):
        raise ValueError("invalid candidate outputs")
    return {
        "scores": probs[:, [classes.index(label) for label in DRIVERS]],
        "novelty": forest,
        "point": point,
    }


def profile_policy(policy, profile):
    thresholds = policy.get("profile_thresholds", {}).get(profile)
    floor = policy.get("joint_floors", {}).get(profile)
    if floor is not None:
        return {**policy, **(thresholds or {}), "joint_floor": floor}
    return {**policy, **thresholds} if thresholds else policy


def warning_thresholds(x, policy):
    """Keep strong opposing drift out of the single-channel diagnosis."""
    known, novelty = policy["known_cutoff"], policy["novelty_cutoff"]
    floor = policy.get("joint_floor")
    if floor is None:
        return known, novelty, False
    pair = x[..., [3, 15]]
    opposition = np.all(np.abs(pair) > floor, axis=-1) & (pair[..., 0] * pair[..., 1] < 0)
    return (
        np.where(opposition, 1.0, known),
        np.where(opposition, policy["joint_novelty_cutoff"], novelty),
        opposition,
    )


def sequences(parents, rows, outputs, policy):
    """Class agreement and support apply separately. No target enters confirmation."""
    x = rows["x"]
    scores = outputs["scores"]
    raw = scores.argmax(axis=1)
    known_cutoff = np.full(len(rows), policy["known_cutoff"])
    novelty_cutoff = np.full(len(rows), policy["novelty_cutoff"])
    forest_cutoff = novelty_cutoff.copy()
    joint = np.any(
        (x[:, 36:39] < policy["joint_low"]) | (x[:, 36:39] > policy["joint_high"]), axis=1
    )
    if policy.get("profile_thresholds") or policy.get("joint_floors") or policy.get("joint_floor"):
        for parent in parents:
            part = section(parent)
            selected = profile_policy(policy, parent.get("profile"))
            forest_cutoff[part] = selected["novelty_cutoff"]
            known_cutoff[part], novelty_cutoff[part], opposition = warning_thresholds(
                x[part], selected
            )
            joint[part] |= opposition
    candidate = np.where(scores.max(axis=1) > known_cutoff, raw, 0)
    novelty = outputs["novelty"] > novelty_cutoff
    forest_outlier = outputs["novelty"] > forest_cutoff
    agreement = np.where(
        candidate == 1, x[:, 1] > np.maximum(0, x[:, 13]), x[:, 13] > np.maximum(0, x[:, 1])
    )
    support = ~features.outside_life_support(x, policy).any(axis=1)
    confirmed = np.zeros(len(rows), dtype="i1")
    forest = np.zeros(len(rows), dtype=bool)
    unknown = forest.copy()
    for item in parents:
        state = None
        forest_streak = 0
        lo = item["offset"]
        for i in range(lo, lo + item["count"]):
            if i != lo and rows["segment"][i] != rows["segment"][i - 1]:
                state = None
                forest_streak = 0
            usage = float(rows["usage"][i])
            state = advance(
                state,
                boundary=usage,
                at=usage,
                scores=dict(zip(DRIVERS, scores[i].tolist(), strict=True)),
                novelty=float(outputs["novelty"][i]),
                known_cutoff=known_cutoff[i],
                novelty_cutoff=novelty_cutoff[i],
                joint=bool(joint[i]),
                persistent=bool(rows["persistent"][i]),
                agreement=bool(agreement[i]),
            )
            if state["known"]:
                confirmed[i] = DRIVERS.index(state["known"])
            forest_streak = forest_streak + 1 if forest_outlier[i] else 0
            forest[i] = forest_streak >= 3
            unknown[i] = state["unknown"]
    return {
        "winner": raw,
        "known": confirmed,
        "novel": unknown,
        "forest": forest,
        "supported": support,
        "joint": joint,
        "eligible": (confirmed != 0) & support & agreement & (candidate == confirmed),
        "candidate": candidate,
        "outlier": novelty,
        "forest_outlier": forest_outlier,
    }


def first_confirmed(rows, evidence):
    """First pre-crossing, supported confirmed known checkpoint. No target filtering."""
    indices = np.flatnonzero(evidence["eligible"])
    return int(indices[np.argmin(rows["usage"][indices])]) if len(indices) else None


def cut(batch, part):
    return {key: value[part] for key, value in batch.items()}


def section(item):
    return slice(item["offset"], item["offset"] + item["count"])


def episodes(mask, usage, clear=None):
    # Hold active through one or two subthreshold boundaries. A score above
    # cutoff that has not yet reconfirmed must not clear an existing warning.
    if not np.any(mask):
        return []
    clear = ~mask if clear is None else clear
    hits = np.flatnonzero(mask)
    ends = np.flatnonzero(clear[:-2] & clear[1:-1] & clear[2:]) + 2
    groups = np.searchsorted(ends, hits)
    return usage[hits[np.r_[True, np.diff(groups) > 0]]].tolist()


def combined_warnings(item, rows, flags):
    """First visible times of combined statistical and model warning episodes."""
    usage = rows["usage"]
    union = flags["novel"] | (flags["known"] != 0) | rows["persistent"]
    quiet = ~flags["outlier"] & (flags["candidate"] == 0) & ~rows["persistent"]
    combined = episodes(union, usage, quiet)
    # Statistical episodes can begin between scheduled model boundaries.
    for start in item["episodes"]:
        j = int(np.searchsorted(usage, start))
        if j < len(usage) and usage[j] in combined and rows["persistent"][j]:
            combined.remove(usage[j])
        if j == 0 or not union[j - 1]:
            combined.append(start)
    return visible(item, combined)
