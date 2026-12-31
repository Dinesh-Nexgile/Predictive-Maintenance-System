"""Causal V3.2 feature contract shared by fitting, inference and sensitivity replay."""

import numpy as np

VERSION = "v3.2-progress-42.1"
SLOTS = ("primary", "alternate", "context")
WINDOWS = (5, 24, 72)
STANDARD_SCORE_HOURS = 8
PROFILE_SCORE_HOURS = 2
USAGE_INDEX = 41
PAIRS = ((0, 1), (0, 2), (1, 2))
LOAD = {"low": 0.0, "high": 1.0}
METRICS = (
    "present",
    "latest",
    "distance",
    *(f"{name}_{n}" for n in WINDOWS for name in ("mean", "std", "slope")),
)
NAMES = (
    [f"{slot}_{key}" for slot in SLOTS for key in METRICS]
    + [f"{SLOTS[i]}_{SLOTS[j]}_product_24" for i, j in PAIRS]
    + ["load", "ambient", "usage"]
)
UNITS = ["per 100 h" if "slope" in key else "1" for key in NAMES[:-2]] + ["°C", "h"]
SCHEMA = {"version": VERSION, "names": NAMES, "units": UNITS, "dtype": "float64"}


def eligibility(count, usage, last=None):
    return count >= 20, count >= 72 and (last is None or usage - last >= STANDARD_SCORE_HOURS)


def indicators(raw, centers, limits):
    raw, centers, limits = [np.asarray(a, dtype=np.float64) for a in (raw, centers, limits)]
    if not np.isfinite(limits).all():
        raise ValueError("nonfinite threshold")
    if np.any(limits == centers):
        raise ValueError("zero reference span")
    values = (raw - centers) / (limits - centers)
    if not np.isfinite(values).all():
        raise ValueError("nonfinite observation or reference")
    return values


def matrix(progress, usage, load, ambient):
    """One implementation for bounded batches of already aligned steady windows."""
    p = np.asarray(progress, dtype=np.float64)
    u = np.asarray(usage, dtype=np.float64)
    if p.ndim != 3 or p.shape[1] != 72 or p.shape[2] not in (2, 3) or u.shape != p.shape[:2]:
        raise ValueError("expected 72 samples in two or three slots")
    if (
        not np.isfinite(p).all()
        or not np.isfinite(u).all()
        or np.any(u < 0)
        or np.any(np.diff(u) <= 0)
        or np.any(np.diff(u) > 2)
    ):
        raise ValueError("invalid, duplicate or interrupted usage")
    n, _, width = p.shape
    x = np.zeros((n, 42), dtype=np.float64)
    blocks = x[:, :36].reshape(n, 3, 12)[:, :width]
    blocks[:, :, 0] = 1
    blocks[:, :, 1] = p[:, -1]
    blocks[:, :, 2] = 1 - p[:, -1]
    for k, size in enumerate(WINDOWS):
        t = u[:, -size:]
        t = t - t.mean(axis=1, keepdims=True)
        y = p[:, -size:, :]
        avg = y.mean(axis=1)
        delta = y - avg[:, None, :]
        # Strictly increasing usage implies a nonzero centered denominator.
        offset = 3 + 3 * k
        blocks[:, :, offset] = avg
        blocks[:, :, offset + 1] = np.sqrt(np.mean(delta**2, axis=1))
        blocks[:, :, offset + 2] = (
            100 * np.einsum("ij,ijk->ik", t, delta) / np.sum(t**2, axis=1)[:, None]
        )
    for k, (a, b) in enumerate(PAIRS):
        if b < width:
            x[:, 36 + k] = (p[:, -24:, a] * p[:, -24:, b]).mean(axis=1)
    x[:, 39] = load
    x[:, 40] = ambient
    x[:, 41] = u[:, -1]
    if not np.isfinite(x).all() or not np.isin(x[:, 39], [0, 1]).all():
        raise ValueError("nonfinite feature or unsupported load")
    return x


def vector(progress, usage, load, ambient):
    return matrix([progress], [usage], [LOAD.get(load, load)], [ambient])[0]


def life_inputs(x, *, usage_agnostic=False):
    if not usage_agnostic:
        return x
    masked = np.array(x, copy=True)
    masked[..., USAGE_INDEX] = 0
    return masked


def outside_life_support(x, policy):
    outside = (x < policy["minimum"]) | (x > policy["maximum"])
    if policy.get("rul_usage_agnostic"):
        outside[..., USAGE_INDEX] = False
    return outside


def unsupported(x, policy):
    x = np.asarray(x, dtype=np.float64)
    if x.shape != (42,) or not np.isfinite(x).all():
        raise ValueError("invalid feature vector")
    low, high = (np.asarray(policy[k], dtype=np.float64) for k in ("minimum", "maximum"))
    if (
        low.shape != (42,)
        or high.shape != (42,)
        or not np.isfinite([low, high]).all()
        or np.any(low > high)
    ):
        raise ValueError("invalid feature support")
    outside = np.flatnonzero(outside_life_support(x, policy))
    return NAMES[outside[0]] if outside.size else None


def build(rows, signals, *, cutoff, epoch, revision):
    """Filter before inspecting values. Never join distinct source timestamps."""
    if len(signals) not in (2, 3) or [s["slot"] for s in signals] != list(SLOTS[: len(signals)]):
        raise ValueError("unexpected profile slots")
    ids = {s["component_signal_id"]: i for i, s in enumerate(signals)}
    visible = {}
    for row in rows:
        t = row["observed_at"]
        if t > cutoff or row["received_at"] > cutoff or row["component_signal_id"] not in ids:
            continue
        ctx = row["context"]
        if (
            ctx["epoch"] != epoch
            or row.get("revision", revision) != revision
            or ctx["state"] != "steady"
        ):
            continue
        j = ids[row["component_signal_id"]]
        frame = visible.setdefault(t, {})
        if j in frame:
            if any(row[k] != frame[j][k] for k in ("value", "unit", "usage_reading", "context")):
                raise ValueError("conflicting duplicate")
            continue
        frame[j] = row
    times = sorted(visible)[-72:]
    if len(times) < 72:
        raise ValueError("insufficient comparable observations")
    raw = []
    centers = []
    limits = []
    usage = []
    loads = []
    evidence = []
    for t in times:
        frame = visible[t]
        if len(frame) != len(signals):
            raise ValueError("missing required observation")
        ctx = frame[0]["context"]
        u = frame[0]["usage_reading"]
        load = ctx["load"]
        if load not in LOAD or ctx.get("environment", "standard") not in (
            "standard",
            "high_altitude",
        ):
            raise ValueError("unsupported context")
        usage.append(u)
        loads.append(load)
        measured = []
        center = []
        limit = []
        for i, s in enumerate(signals):
            row = frame[i]
            if row["context"] != ctx or row["usage_reading"] != u or row["unit"] != s["unit"]:
                raise ValueError("mismatched unit or context")
            # Frozen component signals already include their site-specific offset.
            center.append(s["low"] + (s["high"] - s["low"]) * (0.25 + 0.5 * LOAD[load]))
            limit.append(s["threshold"])
            measured.append(row["value"])
            evidence.append(row["id"])
        raw.append(measured)
        centers.append(center)
        limits.append(limit)
    p = indicators(raw, centers, limits)
    ambient = ctx.get("ambient")
    return {
        "x": vector(p, usage, loads[-1], ambient),
        "evidence_ids": evidence,
        "raw": raw,
        "times": times,
        "usage": usage,
        "loads": loads,
        "ambient": ambient,
        "progress": p.tolist(),
        "limits": limits,
        "centers": centers,
        "units": [s["unit"] for s in signals],
        "epoch": epoch,
        "revision": revision,
        "cutoff": cutoff,
        "schema": SCHEMA,
    }


def perturb(inputs, slot, reference_for_profile):
    """Replace one history with matched healthy progress, preserving context."""
    p = np.array(inputs["progress"], dtype=np.float64, copy=True)
    if not 0 <= slot < p.shape[1]:
        raise ValueError("no such slot")
    p[:, slot] = [reference_for_profile[load][slot] for load in inputs["loads"]]
    return vector(p, inputs["usage"], inputs["loads"][-1], inputs["ambient"])
