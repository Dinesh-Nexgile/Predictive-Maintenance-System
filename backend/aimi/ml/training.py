"""One bounded CPU fit. Calibration is opened only after policy lock."""

import hashlib
import json
import platform
import time
from collections import defaultdict
from importlib.metadata import version
from pathlib import Path

import numpy as np
from filelock import FileLock
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
    IsolationForest,
)
from threadpoolctl import threadpool_limits

from . import calibration, data, features, scoring

KNOWN = (0.55, 0.75, 0.90)
FOREST = (0.98, 0.995)
JOINT = (0.002, 0.01)


def versions():
    return {
        "python": platform.python_version(),
        **{
            name: version(name)
            for name in ("numpy", "scipy", "scikit-learn", "joblib", "threadpoolctl")
        },
    }


def masks(rows, role):
    healthy = rows["health"] & (role == 0)
    known = (role == 1) | (role == 2)
    label = healthy | (known & (rows["progress"] >= 0.15))
    life = known & (rows["progress"] > 0) & np.isfinite(rows["target"]) & (rows["target"] > 0)
    return {"forest": healthy, "fault": label, "life": life}


def _fit_data(path, dataset):
    summaries = defaultdict(lambda: defaultdict(int))
    references = {}
    chunks = []
    labels = []
    for code, parents, rows in data.batches(path, dataset, "train"):
        roles = np.repeat([p["role"] for p in parents], [p["count"] for p in parents])
        eligible = masks(rows, roles)
        reference = {}
        for level, bit in features.LOAD.items():
            group = rows["x"][eligible["forest"] & (rows["x"][:, 39] == bit)]
            if len(group) == 0:
                raise ValueError(f"no healthy reference for {code} {level}")
            reference[level] = group[:, [1, 13, 25]].mean(axis=0).tolist()
        references[code] = reference
        for item in parents:
            summary = summaries[f"{code}/{item['days']}"]
            summary["parents"] += 1
            summary["eligible"] += item["eligible"]
            summary["sampled"] += item["count"]
            for key, mask in eligible.items():
                summary[key] += int(mask[scoring.section(item)].sum())
        chunks.append(rows)
        labels.append(roles)
    rows = np.concatenate(chunks)
    roles = np.concatenate(labels)
    return rows, roles, masks(rows, roles), references, dict(summaries)


def fit(rows, roles, eligible, seed):
    x = rows["x"]
    labels = np.asarray(data.DRIVERS)[roles[eligible["fault"]]]
    forest = IsolationForest(n_estimators=100, max_samples="auto", random_state=seed, n_jobs=1)
    fault = HistGradientBoostingClassifier(
        loss="log_loss", max_iter=100, early_stopping=False, random_state=seed
    )
    life = HistGradientBoostingRegressor(
        loss="absolute_error", max_iter=100, early_stopping=False, random_state=seed
    )
    with threadpool_limits(limits=1):
        forest.fit(x[eligible["forest"]])
        fault.fit(x[eligible["fault"]], labels)
        life.fit(x[eligible["life"]], rows["target"][eligible["life"]])
    return {"forest": forest, "fault": fault, "life": life}


def _forest_checksum(model):
    h = hashlib.sha256(data.canonical(model.get_params()).encode())
    calibration._update(h, model.offset_)
    for tree in model.estimators_:
        node = tree.tree_
        for field in ("children_left", "children_right", "feature", "threshold", "n_node_samples"):
            calibration._update(h, getattr(node, field))
    return h.hexdigest()


def model_checksums(models):
    return {
        "forest": _forest_checksum(models["forest"]),
        "fault": calibration.regressor_checksum(models["fault"]),
        "life": calibration.regressor_checksum(models["life"]),
    }


def _validation_scores(sets, policy):
    tp = fn = episodes = healthy_hours = 0
    leads = []
    formula_leads = []
    for parents, rows, outputs in sets:
        flags = scoring.sequences(parents, rows, outputs, policy)
        for item in parents:
            part = scoring.section(item)
            role = item["role"]
            if role == 0:
                healthy_hours += item["cutoff"]
                episodes += len(
                    scoring.combined_warnings(item, rows[part], scoring.cut(flags, part))
                )
            else:
                # A retained pre-onset warning is not a fresh confirmation.
                starts = scoring.episodes(
                    flags["known"][part] == role,
                    rows["usage"][part],
                    flags["candidate"][part] != role,
                )
                hits = scoring.visible(item, starts)
                if hits:
                    tp += 1
                    formula = scoring.visible(item, item["episodes"])
                    if item["crossing"] is not None and formula:
                        leads.append(item["crossing"] - hits[0])
                        formula_leads.append(item["crossing"] - formula[0])
                else:
                    fn += 1
    return {
        "tp": tp,
        "fn": fn,
        "recall": tp / (tp + fn),
        "episodes": episodes,
        "healthy_hours": healthy_hours,
        "false_per_1000h": 1000 * episodes / healthy_hours,
        "paired_lead": len(leads),
        "formula_median_lead": float(np.median(formula_leads)) if formula_leads else None,
        "median_lead": float(np.median(leads)) if leads else None,
    }


def select_policy(path, dataset, models, clean, life):
    sets = []
    healthy = []
    for _, parents, rows in data.batches(path, dataset, "validation"):
        predictions = scoring.model_scores(models, rows["x"])
        sets.append((parents, rows, predictions))
        healthy.append(predictions["novelty"][rows["health"]])
    scores = np.concatenate(healthy)
    support = {"minimum": life.min(axis=0).tolist(), "maximum": life.max(axis=0).tolist()}
    options = []
    for tail in JOINT:
        low, high = np.quantile(clean[:, 36:39], [tail, 1 - tail], axis=0, method="inverted_cdf")
        for quantile in FOREST:
            novelty = float(np.quantile(scores, quantile, method="inverted_cdf"))
            for known in KNOWN:
                policy = {
                    "joint_low": low.tolist(),
                    "joint_high": high.tolist(),
                    "joint_tail": tail,
                    "known_cutoff": known,
                    "novelty_cutoff": novelty,
                    "healthy_quantile": quantile,
                }
                metrics = _validation_scores(sets, {**policy, **support})
                options.append({"thresholds": policy, "metrics": metrics})

    def rank(option):
        values = option["metrics"]
        return (values["false_per_1000h"], -values["recall"], -(values["median_lead"] or 0))

    winner = min(options, key=rank)
    return {**winner["thresholds"], **support}, {
        "chosen": winner,
        "rejected": [x for x in options if x is not winner],
    }


def identity(metadata):
    return data.digest(
        {
            k: metadata[k]
            for k in (
                "schema",
                "classes",
                "data_sha256",
                "versions",
                "seed",
                "policy",
                "references",
                "checksums",
                "selection",
                "revisions",
            )
        }
    )


def train(path, seed=data.DEFAULT_SEED):
    root = Path(path)
    with FileLock(str(root / "training.lock"), timeout=0), threadpool_limits(limits=1):
        if (root / "evaluation.lock.json").exists():
            raise ValueError("use fresh independent cohorts after evaluation")
        started = time.perf_counter()
        dataset = data.read(root)
        if dataset["version"] != data.CACHE_VERSION:
            raise ValueError("legacy cohorts are read-only, generate a fresh independent cohort")
        rows, roles, eligible, refs, summary = _fit_data(root, dataset)
        ready = time.perf_counter()
        models = fit(rows, roles, eligible, seed)
        fitted = time.perf_counter()
        policy, tuning = select_policy(
            root, dataset, models, rows["x"][eligible["forest"]], rows["x"][eligible["life"]]
        )
        selected = time.perf_counter()
        metadata = {
            "classes": [str(k) for k in models["fault"].classes_],
            "schema": features.SCHEMA,
            "seed": seed,
            "versions": versions(),
            "policy": policy,
            "references": refs,
            "checksums": model_checksums(models),
            "data_sha256": dataset["data_sha256"],
            "selection": calibration.SELECTION,
            "revisions": {code: data.PROFILES[code]["revision"] for code in refs},
            "training": {
                "split_counts": dataset["counts"],
                "cap": dataset["cap"],
                "dataset_seed": dataset["seed"],
                "preparation": dataset["preparation"],
                "feature_seconds": ready - started,
                "fit_seconds": fitted - ready,
                "validation_seconds": selected - fitted,
                "eligible_counts": {k: int(v.sum()) for k, v in eligible.items()},
                "configuration": {k: v.get_params() for k, v in models.items()},
                "groups": summary,
                "validation": tuning,
                "batch_digests": dataset["files"],
            },
        }
        metadata["candidate_digest"] = identity(metadata)
        candidate = root / "candidate.json"
        if (
            candidate.exists()
            and json.loads(candidate.read_text("utf8"))["candidate_digest"]
            != metadata["candidate_digest"]
        ):
            raise ValueError("the calibration split was reserved for another frozen candidate")
        candidate.write_text(data.canonical(metadata), "utf8")
        metadata["calibration"] = calibration.calibrate(
            root, dataset, models, policy, metadata["candidate_digest"]
        )
        metadata["training"]["calibration_seconds"] = time.perf_counter() - selected
        return models, metadata
