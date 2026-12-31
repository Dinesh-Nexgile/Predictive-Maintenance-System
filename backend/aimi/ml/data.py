"""Streaming synthetic histories. Only this offline path knows the latent targets."""

import hashlib
import json
import math
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import psutil
from filelock import FileLock

from aimi.feed.simulation import DAYS, HOUR, _noise
from aimi.pm.catalogue import REFERENCE_DIGEST, canonical, digest, reference

from . import features

DEFAULT_SEED = 731904
PARTITIONS = {"train": 240, "validation": 40, "calibration": 40, "test": 80, "stress": 40}
EXTENDED_PARTITIONS = {**PARTITIONS, "calibration": 240, "test": 320}
DRIVERS = ("normal", "primary_drift", "alternate_drift")
STREAMS = ("equipment", "noise", "load", "wear", "stress", "sampling")
CACHE_VERSION = "v3.2.2"
LEGACY_CACHE_VERSION = "v3.2.1"
PRESENTATION_SEEDS = {20260601}
PRESENTATION_TAGS = {tag for g in reference()["groups"].values() for tag in g["tags"]}
PROFILES = {p["code"]: p for p in reference()["profiles"]}
CAP = 12
# Additional non-input columns are separate fields, never passed into estimators.
DTYPE = np.dtype(
    [
        ("x", "f8", 42),
        ("index", "i4"),
        ("usage", "f8"),
        ("progress", "f8"),
        ("health", "?"),
        ("target", "f8"),
        ("persistent", "?"),
        ("segment", "i4"),
    ]
)


def _classes(n, i):
    # Split before windows. Rotation preserves exact 40/30/30 totals and each duration.
    per = n // 5
    healthy = n * 2 // 5
    normal = healthy // 5 + int(i < healthy % 5)
    remaining = per - normal
    odd_before = sum((per - healthy // 5 - int(j < healthy % 5)) % 2 for j in range(i))
    primary = remaining // 2 + int(remaining % 2 and not odd_before % 2)
    return [0] * normal + [1] * primary + [2] * (remaining - primary)


def _short(p, s, d, i, role):
    return role in (1, 2) and (p + 3 * i + d + s) % 13 == 0


def _perturbations(seed, prefix, p, s, groups):
    """Assign nuisance events independently of the ordered class labels."""
    assigned = {}
    for role in range(len(DRIVERS)):
        # The extra duration index lies outside every parent's random streams.
        stream = np.random.SeedSequence(seed, spawn_key=(*prefix, p, s, len(DAYS), role))
        rng = np.random.default_rng(stream)
        available = []
        total = 0
        for d, roles in enumerate(groups):
            indices = [i for i, r in enumerate(roles) if r == role]
            total += len(indices)
            rng.shuffle(indices)
            # Reserve a clean, complete control in each duration, where available.
            control = next((i for i in indices if not _short(p, s, d, i, role)), indices[0])
            indices.remove(control)
            available.append(indices)
        # Round one twelfth of each stratum per event. Cap tiny development sets.
        events = ("spike", "gap", "drift")
        count = min((total + 6) // 12, sum(map(len, available)) // len(events))
        order = list(range(len(groups)))
        rng.shuffle(order)
        cursor = 0
        for event in events:
            for _ in range(count):
                while not available[order[cursor]]:
                    cursor = (cursor + 1) % len(order)
                d = order[cursor]
                assigned[d, available[d].pop()] = event
                cursor = (cursor + 1) % len(order)
    return assigned


def plan(
    seed=DEFAULT_SEED,
    *,
    sample=False,
    novelty_validation=False,
    profile_campaign=False,
    extended_cohort=False,
    robust_campaign=False,
):
    if type(seed) is not int or not 0 <= seed < 2**32 or seed in PRESENTATION_SEEDS:
        raise ValueError("exclude presentation seeds and use uint32")
    # Development parents must remain disjoint even when given the same seed.
    cohort, prefix = "lab", ()
    if sample:
        cohort, prefix = "development", (2**31,)
    if novelty_validation:
        cohort, prefix = "novelty-validation", (2**31 + 1,)
    if robust_campaign:
        cohort, prefix = cohort + "-robust", (*prefix, 2**31 + 2)
    for p, profile in enumerate(PROFILES):
        if sample and profile not in ("L01", "L03"):
            continue
        partitions = EXTENDED_PARTITIONS if extended_cohort else PARTITIONS
        for s, (split, n) in enumerate(partitions.items()):
            if novelty_validation and split != "stress":
                continue
            groups = [_classes(20 if sample else n, d) for d in range(len(DAYS))]
            events = {} if split == "stress" else _perturbations(seed, prefix, p, s, groups)
            for d, days in enumerate(DAYS):
                for i, role in enumerate(groups[d]):
                    stream = np.random.SeedSequence(seed, spawn_key=(*prefix, p, s, d, i))
                    lineage = {
                        k: int(r.generate_state(1, dtype=np.uint64)[0])
                        for k, r in zip(STREAMS, stream.spawn(len(STREAMS)), strict=True)
                    }
                    parent = f"{cohort}-{seed}-{profile}-{s}-{d}-{i}"
                    # Unseen combinations and shifted rates never enter supervised labels.
                    perturbation = events.get((d, i), "none")
                    if split == "stress":
                        perturbation = (
                            "joint",
                            "control",
                            "both",
                            "bias",
                            "joint",
                            "control",
                            "noise",
                            "fast",
                        )[i]
                        if novelty_validation and perturbation not in ("joint", "control", "noise"):
                            continue
                        role = {
                            "joint": 3,
                            "control": 0,
                            "both": 3,
                            "bias": 3,
                            "noise": 0,
                            "fast": 1,
                        }[perturbation]
                    short = _short(p, s, d, i, role)
                    parent_plan = {
                        "parent": parent,
                        "variant": parent + "-epoch1",
                        "profile": profile,
                        "revision": 1,
                        "split": split,
                        "role": role,
                        "days": days,
                        "seed": seed,
                        "streams": lineage,
                        "short": short,
                        "perturbation": perturbation,
                    }
                    if profile_campaign:
                        parent_plan["score_hours"] = features.PROFILE_SCORE_HOURS
                    if robust_campaign:
                        parent_plan["robust_history"] = True
                    yield parent_plan


def verify_splits(parents, *, generated=True):
    parents_seen = set()
    variants = set()
    trajectories = set()
    streams = set()
    for item in parents:
        ids = {item["parent"], item["variant"]}
        lineage = set(item["streams"].values())
        if (
            ids & parents_seen
            or ids & variants
            or len(ids) != 2
            or any(s.upper().startswith(tag) for tag in PRESENTATION_TAGS for s in ids)
            or item["seed"] in PRESENTATION_SEEDS
            or lineage & PRESENTATION_SEEDS
            or streams & lineage
            or len(lineage) != len(STREAMS)
        ):
            raise ValueError("shared or presentation parent, variant or seed")
        parents_seen.add(item["parent"])
        variants.add(item["variant"])
        streams.update(lineage)
        if generated:
            if item["trajectory"] in trajectories:
                raise ValueError("duplicate trajectory")
            trajectories.add(item["trajectory"])
    return {
        "independent": len(parents_seen),
        "presentation_assets": len(PRESENTATION_TAGS),
        "excluded_seeds": sorted(PRESENTATION_SEEDS),
        "duplicates": 0,
    }


def _runs(mask):
    """Consecutive true counts, including the current sample."""
    t = np.arange(mask.size)
    return t - np.maximum.accumulate(np.where(mask, -1, t))


def _statistics(outside, valid):
    # Five comparable steady observations. The optional context belongs to primary.
    five = np.cumsum(outside, axis=0)
    five[5:] -= five[:-5].copy()
    valid_count = _runs(valid)
    on = (five >= 4).any(axis=1)
    if outside.shape[1] == 3:
        on |= (five[:, 0] >= 3) & (five[:, 2] >= 3)
    on &= valid_count >= 5
    off = (five == 0).all(axis=1) & (valid_count >= 5)
    t = np.arange(len(outside))
    return np.maximum.accumulate(np.where(on, t, -1)) > np.maximum.accumulate(np.where(off, t, -1))


def _sensor_nuisance(raw, valid, changed, width, rng):
    """Alter measurements while the physical threshold and failure clock stay fixed."""
    from scipy.signal import lfilter

    if rng.random() < 0.60:
        lag = rng.uniform(0.60, 0.93)
        noise = lfilter([np.sqrt(1 - lag**2)], [1, -lag], rng.normal(size=raw.shape), axis=0)
        raw = raw + rng.uniform(0.008, 0.032) * width * noise
        channel = int(rng.integers(raw.shape[1]))
        begin = int(rng.integers(24, max(25, len(raw) // 2)))
        ramp = np.clip((np.arange(len(raw)) - begin) / rng.integers(12, 55), 0, 1)
        raw[:, channel] += rng.choice((-1, 1)) * rng.uniform(0.018, 0.078) * width[channel] * ramp
        changed[:] = True
    if rng.random() < 0.24:
        gap = int(rng.integers(24, max(25, len(raw) - 4)))
        valid[gap : gap + int(rng.integers(2, 5))] = False
    return raw


def history(item):
    """Batched equivalent of the feed's hourly baseline, ramp and keyed noise.

    Work over running hours only. Startup counts towards usage and crossings,
    never towards a steady comparison window. A stopped hour advances neither.
    """
    p = PROFILES[item["profile"]]
    streams = item["streams"]
    equipment, load, wear, stress = (
        np.random.default_rng(streams[k]) for k in ("equipment", "load", "wear", "stress")
    )
    hours = p["hours_per_day"] - int(equipment.integers(0, 3))
    altitude = p["code"] == "L03" and bool(streams["equipment"] % 2)
    warmup = math.ceil(72 / (hours - 1)) * hours
    start = warmup + int(wear.integers(3, 22))
    variation = (
        np.random.default_rng(np.random.SeedSequence(streams["stress"], spawn_key=(13,)))
        if item.get("robust_history")
        else None
    )
    if variation is not None:
        start += int(variation.integers(0, 241))
    perturb = item["perturbation"]
    severity = 2 if perturb == "fast" else float(wear.uniform(0.78, 1.24))
    duration = hours * item["days"]
    end = start + math.ceil(duration / severity) + 2
    if item["short"]:
        end = start + max(1, int(duration / severity * 0.44))
    t = np.arange(end)
    day, h = t // hours, t % hours
    high = (day + int(load.integers(2))) % 2
    if variation is not None:
        high = variation.integers(0, 2, size=day[-1] + 1)[day]
    ambient = load.uniform(20, 35, size=day[-1] + 1)[day]
    steady = h > 0
    fields = np.array(
        [[s[k] for k in ("low", "high", "threshold")] for s in p["signals"]], dtype="f8"
    )
    low, upper, limits = fields.T + 2 * int(altitude)
    width = upper - low
    center = low + (0.25 + 0.5 * high[:, None]) * width
    baseline = np.where(steady[:, None], center, upper)
    # Same keyed stream and noise envelope as #22, with private independent IDs.
    times = ((day * 24 + h) * HOUR).tolist()
    noise = (
        np.stack(
            [
                np.fromiter(
                    (_noise(streams["noise"], item["parent"], s["code"], 1, ts) for ts in times),
                    dtype="f8",
                    count=end,
                )
                for s in p["signals"]
            ],
            axis=1,
        )
        * width
    )
    raw = baseline + noise
    role = item["role"]
    progress = np.clip((t - start) * severity / duration, 0, 1)
    if variation is not None:
        progress **= variation.choice((0.58, 0.76, 1.0, 1.28, 1.65, 2.0))
    if role in (1, 2) or perturb == "both":
        for j in (0, 1) if perturb == "both" else (role - 1,):
            raw[:, j] = (
                baseline[:, j]
                + progress * (limits[j] - baseline[:, j])
                + noise[:, j] * (1 - progress)
            )
            raw[progress == 1, j] = limits[j]
        if role == 1 and p["code"] == "L01":
            lag = progress > 0.5
            raw[lag, 2] = np.clip(
                raw[lag, 2] + 0.1 * width[2] * (2 * progress[lag] - 1), low[2], upper[2]
            )
    else:
        progress = np.zeros_like(progress)
    valid = np.ones(end, dtype=bool)
    changed = np.zeros(end, dtype=bool)
    begin = start + int(stress.integers(0, max(1, (end - start) // 4)))
    mask = (t >= begin) & steady
    if perturb == "gap":
        valid[begin : begin + 3] = False
    elif perturb == "spike":
        idx = np.flatnonzero(mask)[0]
        j = 1 if role == 1 else 0
        edge = upper[j] if limits[j] > upper[j] else low[j]
        raw[idx, j] = (edge + limits[j]) / 2
        changed[idx] = True
    elif perturb in ("drift", "bias"):
        j = 1 if role == 1 else 0
        raw[mask, j] += (
            width[j] * (0.5 if perturb == "bias" else 0.04) * np.clip((t[mask] - begin) / 24, 0, 1)
        )
        changed[mask] = True
    elif perturb in ("joint", "control", "noise"):
        # Novel anti-correlated joint pattern, versus mild in-band joint control.
        amount = {"joint": 0.224, "control": 0.007, "noise": 0.033}[perturb]
        signs = np.sign(limits[:2] - low[:2]) * [1, -1]
        raw[mask, :2] += signs * amount * width[:2]
        changed[mask] = True
    crossed = ((raw - limits) * np.sign(limits - upper) >= 0).any(axis=1) & valid
    found = np.flatnonzero(crossed)
    crossing = int(found[0]) if found.size else None
    stop = crossing if crossing is not None else end
    if variation is not None:
        raw = _sensor_nuisance(raw, valid, changed, width, variation)
    idx = np.flatnonzero(steady & (t < stop))
    observed = raw[: stop + 1].copy()
    observed[~valid[: len(observed)]] = np.nan
    fingerprint = hashlib.sha256(observed.tobytes()).hexdigest()
    x = raw[idx]
    outside = np.abs(x - center[idx]) > width * 0.25
    persistent = _statistics(outside, valid[idx])
    return {
        "usage": t[idx].astype("f8"),
        "raw": x,
        "load": high[idx],
        "ambient": ambient[idx],
        "center": center[idx],
        "limits": limits,
        "offset": center[idx] - (low + upper) / 2,
        "valid": valid[idx],
        "progress": progress[idx],
        "clean": ~changed[idx],
        "persistent": persistent,
        "trajectory": fingerprint,
        "crossing": crossing,
        "onset": start,
        "hours": hours,
        "severity": severity,
        "altitude": altitude,
        "follow_up": stop - start,
        "censored": role in (1, 2) and crossing is None,
        "cutoff": stop,
    }


def checkpoints(item, h):
    u = h["usage"]
    idx = np.flatnonzero(_runs(h["valid"]) >= 72)
    eligible = []
    last = -math.inf
    for i in idx:
        if u[i] - last >= item.get("score_hours", features.STANDARD_SCORE_HOURS):
            eligible.append(i)
            last = u[i]
    indices = np.array(eligible, dtype=int)
    if item["split"] == "train" and len(indices) > CAP:
        sampler = np.random.default_rng(item["streams"]["sampling"])
        indices = np.sort(
            np.concatenate(
                [
                    sampler.choice(chunk, CAP // 3, replace=False)
                    for chunk in np.array_split(indices, 3)
                ]
            )
        )
    windows = indices[:, None] + np.arange(-71, 1)
    rows = np.empty(len(indices), dtype=DTYPE)
    rows["index"] = indices
    rows["usage"] = u[indices]
    rows["segment"] = np.cumsum(~h["valid"])[indices]
    rows["persistent"] = h["persistent"][indices]
    rows["health"] = h["clean"][windows].all(axis=1) & (item["role"] == 0)
    rows["progress"] = h["progress"][indices]
    rows["target"] = np.nan if h["crossing"] is None else h["crossing"] - u[indices]
    measured = features.indicators(h["raw"], h["center"], h["limits"])
    rows["x"] = features.matrix(
        measured[windows], u[windows], h["load"][indices], h["ambient"][indices]
    )
    return rows, len(eligible)


def _pack(parents):
    start = 0
    chunks = []
    for item in parents:
        h = history(item)
        rows, n = checkpoints(item, h)
        chunks.append(rows)
        flags = h["persistent"]
        transitions = np.flatnonzero(flags & ~np.r_[False, flags[:-1]])
        item.update(
            {
                k: h[k]
                for k in (
                    "trajectory",
                    "crossing",
                    "onset",
                    "hours",
                    "severity",
                    "altitude",
                    "follow_up",
                    "censored",
                    "cutoff",
                )
            }
        )
        item.update(
            offset=start,
            count=len(rows),
            eligible=n,
            episodes=[int(t) for t in h["usage"][transitions]],
        )
        start += len(rows)
    return np.concatenate(chunks)


def novelty_validation(dataset):
    parents = list(
        plan(
            dataset["seed"],
            sample=dataset["sample"],
            novelty_validation=True,
            profile_campaign=dataset.get("profile_campaign", False),
            robust_campaign=dataset.get("robust_campaign", False),
        )
    )
    packed = _pack(parents)
    verify_splits(dataset["parents"] + parents)
    return parents, packed


def _group(path, parents):
    packed = _pack(parents)
    checksum = hashlib.sha256(packed.tobytes()).hexdigest()
    with path.with_suffix(".tmp").open("wb") as file:
        np.save(file, packed, allow_pickle=False)
    path.with_suffix(".tmp").replace(path)
    return checksum


def _generate(root, seed, sample, profile_campaign, extended_cohort, robust_campaign):
    started = time.perf_counter()
    process = psutil.Process()
    parents = list(
        plan(
            seed,
            sample=sample,
            profile_campaign=profile_campaign,
            extended_cohort=extended_cohort,
            robust_campaign=robust_campaign,
        )
    )
    verify_splits(parents, generated=False)
    groups = defaultdict(list)
    for item in parents:
        groups[item["profile"] + "-" + item["split"]].append(item)
    files = {}
    peak = 0
    for key, group in groups.items():
        files[key] = _group(root / (key + ".npy"), group)
        peak = max(peak, process.memory_info().rss)
    split_check = verify_splits(parents)
    support = defaultdict(Counter)
    for item in parents:
        key = f"{item['profile']}/{item['split']}/{item['days']}"
        counter = support[key]
        counter["parents"] += 1
        counter["censored"] += int(item["censored"])
        counter["crossings"] += int(item["crossing"] is not None)
        counter["follow_up_hours"] += item["follow_up"]
        counter["windows"] += item["count"]
    frozen = {
        "version": CACHE_VERSION,
        "catalogue": REFERENCE_DIGEST,
        "schema": features.SCHEMA,
        "sample": sample,
        "seed": seed,
        "counts": dict(Counter(i["split"] for i in parents)),
        "cap": CAP,
        "exclusions": split_check,
        "support": dict(support),
        "files": files,
        "parents": parents,
    }
    if profile_campaign:
        frozen["profile_campaign"] = True
    if extended_cohort:
        frozen["extended_cohort"] = True
    if robust_campaign:
        frozen["robust_campaign"] = True
    meta = {
        **frozen,
        "data_sha256": digest(frozen),
        "preparation": {
            "seconds": time.perf_counter() - started,
            "peak_rss_bytes": peak,
            "array_bytes": sum((root / (key + ".npy")).stat().st_size for key in groups),
        },
    }
    tmp = root / "dataset.tmp"
    tmp.write_text(canonical(meta), encoding="utf8")
    tmp.replace(root / "dataset.json")
    return meta


def generate(
    path,
    seed=DEFAULT_SEED,
    *,
    sample=False,
    profile_campaign=False,
    extended_cohort=False,
    robust_campaign=False,
):
    if (extended_cohort or robust_campaign) and not profile_campaign:
        raise ValueError("extended and robust evaluation require the profile campaign")
    root = Path(path)
    root.mkdir(parents=True, exist_ok=True)
    with FileLock(str(root / "generation.lock"), timeout=0):
        if (root / "dataset.json").exists():
            stored = read(root)
            if (
                stored["seed"] != seed
                or stored["sample"] != sample
                or stored.get("profile_campaign", False) != profile_campaign
                or stored.get("extended_cohort", False) != extended_cohort
                or stored.get("robust_campaign", False) != robust_campaign
            ):
                raise ValueError("use a separate directory for an independent cohort")
            return stored
        if any(
            (root / marker).exists()
            for marker in (
                "candidate.json",
                "calibration.json",
                "evaluation.lock.json",
                "report.json",
            )
        ):
            raise ValueError(
                "existing cohort has no dataset manifest, use a fresh seed and directory"
            )
        return _generate(root, seed, sample, profile_campaign, extended_cohort, robust_campaign)


def read(path):
    manifest = json.loads((Path(path) / "dataset.json").read_text("utf8"))
    frozen = {k: v for k, v in manifest.items() if k not in ("preparation", "data_sha256")}
    if (
        manifest["schema"] != features.SCHEMA
        or manifest["version"] not in (CACHE_VERSION, LEGACY_CACHE_VERSION)
        or manifest["catalogue"] != REFERENCE_DIGEST
        or digest(frozen) != manifest["data_sha256"]
    ):
        raise ValueError("dataset checksum or schema mismatch")
    verify_splits(manifest["parents"])
    experimental = manifest.get("profile_campaign", False)
    extended = manifest.get("extended_cohort", False)
    robust = manifest.get("robust_campaign", False)
    if (
        type(robust) is not bool
        or (robust and not experimental)
        or any(parent.get("robust_history", False) is not robust for parent in manifest["parents"])
    ):
        raise ValueError("incompatible robust simulation protocol")
    if type(extended) is not bool or (extended and not experimental):
        raise ValueError("incompatible cohort size")
    expected_hours = features.PROFILE_SCORE_HOURS if experimental else features.STANDARD_SCORE_HOURS
    if type(experimental) is not bool or any(
        p.get("score_hours", features.STANDARD_SCORE_HOURS) != expected_hours
        for p in manifest["parents"]
    ):
        raise ValueError("incompatible scoring cadence")
    if manifest["sample"] and any(
        not p["parent"].startswith("development-") for p in manifest["parents"]
    ):
        raise ValueError("regenerate development histories under a distinct namespace")
    return manifest


def batches(path, metadata, split):
    if split not in PARTITIONS:
        raise ValueError("unknown split")
    groups = defaultdict(list)
    for item in metadata["parents"]:
        if item["split"] == split:
            groups[item["profile"]].append(item)
    for profile, parents in groups.items():
        if profile not in PROFILES:
            raise ValueError("unknown profile")
        key = profile + "-" + split
        rows = np.load(Path(path) / (key + ".npy"), allow_pickle=False)
        if (
            rows.dtype != DTYPE
            or rows.ndim != 1
            or hashlib.sha256(rows.tobytes()).hexdigest() != metadata["files"][key]
        ):
            raise ValueError("corrupt checkpoint array")
        yield profile, parents, rows
