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

KNOWN = (0.40, 0.55, 0.75, 0.90)
FOREST = (0.98, 0.995)
JOINT = (0.002, 0.01)
LIFE_ALTERNATIVES = (
    {"max_leaf_nodes": 63, "min_samples_leaf": 10},
    {"max_leaf_nodes": 15, "min_samples_leaf": 40},
)
EARLY_LABEL_PROGRESS = 0.025


def versions():
    return {
        "python": platform.python_version(),
        **{
            name: version(name)
            for name in ("numpy", "scipy", "scikit-learn", "joblib", "threadpoolctl")
        },
    }


def masks(rows, role, *, early=False, robust=False):
    healthy = rows["health"] & (role == 0)
    known = (role == 1) | (role == 2)
    threshold = EARLY_LABEL_PROGRESS if early else 0.15
    label = (role == 0) | (known & (rows["progress"] >= threshold))
    life = known & (rows["progress"] > 0) & np.isfinite(rows["target"]) & (rows["target"] > 0)
    if robust:
        healthy = role == 0
    return {"forest": healthy, "fault": label, "life": life}


def _fit_data(path, dataset):
    summaries = defaultdict(lambda: defaultdict(int))
    references = {}
    chunks = []
    labels = []
    early = dataset.get("profile_campaign", False)
    robust = dataset.get("robust_campaign", False)
    for code, parents, rows in data.batches(path, dataset, "train"):
        roles = np.repeat([p["role"] for p in parents], [p["count"] for p in parents])
        eligible = masks(rows, roles, early=early, robust=robust)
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
    return rows, roles, masks(rows, roles, early=early, robust=robust), references, dict(summaries)


def fit(rows, roles, eligible, seed, *, usage_agnostic=False):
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
        life.fit(
            features.life_inputs(x[eligible["life"]], usage_agnostic=usage_agnostic),
            rows["target"][eligible["life"]],
        )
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
    groups = {}
    experimental = dataset.get("profile_campaign", False)
    robust = dataset.get("robust_campaign", False)
    for code, parents, rows in data.batches(path, dataset, "validation"):
        predictions = scoring.model_scores(models, rows["x"])
        sets.append((parents, rows, predictions))
        groups[code] = sets[-1]
        healthy_rows = rows["health"]
        if robust:
            healthy_rows = np.repeat(
                [parent["role"] == 0 for parent in parents], [parent["count"] for parent in parents]
            )
        healthy.append(predictions["novelty"][healthy_rows])
    scores = np.concatenate(healthy)
    parents, rows = data.novelty_validation(dataset)
    validation_outputs = scoring.model_scores(models, rows["x"])
    validation_id = data.digest([parent["trajectory"] for parent in parents])
    support = {"minimum": life.min(axis=0).tolist(), "maximum": life.max(axis=0).tolist()}
    if robust:
        support["rul_usage_agnostic"] = True
    guard_validation = None
    if experimental:
        floors = {
            code: np.quantile(np.abs(rows["x"][rows["health"]][:, [3, 15]]), 0.995, axis=0)
            for code, (_, rows, _) in groups.items()
        }
        support["joint_novelty_cutoff"] = float(np.quantile(scores, 0.92))
        preview = {
            **support,
            "known_cutoff": KNOWN[0],
            "novelty_cutoff": float(np.quantile(scores, 0.995)),
        }
        low, high = np.quantile(clean[:, 36:39], [JOINT[0], 1 - JOINT[0]], axis=0)
        preview.update(joint_low=low.tolist(), joint_high=high.tolist())
        guard_options = []
        for multiplier in (3, 5, 7):
            selected_floors = {
                code: (multiplier * floor).tolist() for code, floor in floors.items()
            }
            decision = _novelty_validation_scores(
                parents, rows, validation_outputs, {**preview, "joint_floors": selected_floors}
            )
            guard_options.append((multiplier, selected_floors, decision))
        multiplier, support["joint_floors"], guard_validation = min(
            guard_options,
            key=lambda row: (
                not row[2]["confirmed_joint"],
                row[2]["unknown_controls"],
                -row[2]["confirmed_joint"],
                -row[0],
            ),
        )
        guard_validation = {"multiplier": multiplier, **guard_validation}
    options = []
    for tail in (JOINT[0],) if experimental else JOINT:
        low, high = np.quantile(clean[:, 36:39], [tail, 1 - tail], axis=0, method="inverted_cdf")
        for quantile in FOREST:
            novelty = float(np.quantile(scores, quantile, method="inverted_cdf"))
            for known in KNOWN[:2] if experimental else KNOWN:
                policy = {
                    "joint_low": low.tolist(),
                    "joint_high": high.tolist(),
                    "joint_tail": tail,
                    "known_cutoff": known,
                    "novelty_cutoff": novelty,
                    "healthy_quantile": quantile,
                }
                complete = {**policy, **support}
                metrics = _validation_scores(sets, complete)
                challenge = _novelty_validation_scores(parents, rows, validation_outputs, complete)
                options.append({"thresholds": policy, "metrics": metrics, "challenge": challenge})

    def rank(option):
        values = option["metrics"]
        lead = values["median_lead"]
        formula = values["formula_median_lead"]
        gain = lead - formula if lead is not None and formula is not None else -float("inf")
        challenge = option["challenge"]
        viable = (
            challenge["confirmed_joint"] > 0
            and challenge["unknown_controls"] <= challenge["forest_controls"]
        )
        return (
            not viable,
            values["false_per_1000h"],
            -values["recall"],
            -gain,
            -challenge["confirmed_joint"],
            -(lead or 0),
        )

    winner = min(options, key=rank)
    policy = {**winner["thresholds"], **support}
    tuning = {
        "chosen": winner,
        "rejected": [x for x in options if x is not winner],
        "novelty_validation_digest": validation_id,
        "novelty_validation_parents": len(parents),
    }
    if experimental:
        policy["score_hours"] = features.PROFILE_SCORE_HOURS
        chosen = _select_profile_thresholds(groups, policy)
        with_profiles = {
            **policy,
            "profile_thresholds": {code: row["thresholds"] for code, row in chosen.items()},
        }
        challenge = _novelty_validation_scores(parents, rows, validation_outputs, with_profiles)
        accepted = (
            challenge["confirmed_joint"] > 0
            and challenge["unknown_controls"] <= challenge["forest_controls"]
        )
        tuning["profiles"] = {"accepted": accepted, "entries": chosen, "challenge": challenge}
        tuning["joint_guard"] = guard_validation
        if accepted:
            policy = with_profiles
    if dataset.get("extended_cohort"):
        policy["extended_cohort"] = True
    return policy, tuning


def _novelty_validation_scores(parents, rows, outputs, policy):
    flags = scoring.sequences(parents, rows, outputs, policy)
    confirmed_joint = unknown_controls = forest_controls = 0
    for parent in parents:
        part = scoring.section(parent)
        usage = rows["usage"][part]
        quiet = ~flags["outlier"][part]
        unknown = scoring.visible(parent, scoring.episodes(flags["novel"][part], usage, quiet))
        if parent["role"] == 3:
            confirmed_joint += bool(unknown)
        else:
            unknown_controls += len(unknown)
            forest = scoring.episodes(flags["forest"][part], usage, ~flags["forest_outlier"][part])
            forest_controls += len(scoring.visible(parent, forest))
    return {
        "confirmed_joint": confirmed_joint,
        "unknown_controls": unknown_controls,
        "forest_controls": forest_controls,
    }


def _profile_warning_metrics(group, policy):
    parents, rows, outputs = group
    flags = scoring.sequences(parents, rows, outputs, policy)
    tp = fn = fp = episodes = hours = 0
    lead = []
    baseline = []
    for parent in parents:
        part = scoring.section(parent)
        warnings = scoring.combined_warnings(parent, rows[part], scoring.cut(flags, part))
        if parent["role"] == 0:
            hours += parent["cutoff"]
            episodes += len(warnings)
            fp += bool(warnings)
            continue
        tp += bool(warnings)
        fn += not warnings
        formula = scoring.visible(parent, parent["episodes"])
        if warnings and formula and parent["crossing"] is not None:
            lead.append(parent["crossing"] - warnings[0])
            baseline.append(parent["crossing"] - formula[0])
    gain = float(np.median(lead) - np.median(baseline)) if lead else None
    return {
        "recall": tp / (tp + fn),
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "false_per_1000h": 1000 * episodes / hours,
        "lead_gain": gain,
    }


def _select_profile_thresholds(groups, policy):
    def rank(option):
        values = option["metrics"]
        failures = sum(
            (values["recall"] < 0.90, values["precision"] < 0.90, values["false_per_1000h"] > 0.1)
        )
        gain = values["lead_gain"]
        return failures, -(gain if gain is not None else -1), values["false_per_1000h"]

    chosen = {}
    for code, group in groups.items():
        scoped = scoring.profile_policy(policy, code)
        parents, _, outputs = group
        role = np.repeat(
            [parent["role"] for parent in parents], [parent["count"] for parent in parents]
        )
        healthy_scores = outputs["novelty"][role == 0]
        novelty = policy["novelty_cutoff"]
        conservative = max(
            novelty, float(np.quantile(healthy_scores, 0.999, method="inverted_cdf"))
        )
        options = []
        for upper in dict.fromkeys((novelty, conservative)):
            for known in KNOWN:
                thresholds = {"known_cutoff": known, "novelty_cutoff": upper}
                result = _profile_warning_metrics(group, {**scoped, **thresholds})
                options.append({"thresholds": thresholds, "metrics": result})
        chosen[code] = min(options, key=rank)
    return chosen


def _validation_life_cases(root, dataset, models, policy):
    cases = {}
    for code, parents, rows in data.batches(root, dataset, "validation"):
        predictions = scoring.model_scores(models, rows["x"])
        evidence = scoring.sequences(parents, rows, predictions, policy)
        indices = []
        for parent in parents:
            if parent["role"] == 0 or parent["censored"]:
                continue
            part = scoring.section(parent)
            first = scoring.first_confirmed(rows[part], scoring.cut(evidence, part))
            if first is not None:
                indices.append(parent["offset"] + first)
        if indices:
            cases[code] = rows[indices]
    return cases


def _compare_life(model, cases, *, profile_campaign=False):
    residuals = {}
    for code, rows in cases.items():
        predictions = model.predict(rows["x"])
        if np.any(predictions < 0) or not np.isfinite(predictions).all():
            return None
        residuals[code] = np.abs(rows["target"] - predictions)
    if profile_campaign:
        by_profile = {code: float(np.median(errors)) for code, errors in residuals.items()}
        return {
            "profile_median_error": by_profile,
            "mean_profile_median_error": float(np.mean(list(by_profile.values()))),
        }
    # Each profile's validation errors are kept out of its provisional radius.
    # The real radius is fitted later on independent calibration histories.
    coverage = {}
    for code, error in residuals.items():
        other = np.concatenate([values for name, values in residuals.items() if name != code])
        radius = calibration.conformal_radius(other, np.zeros_like(other))
        coverage[code] = float(np.mean(error <= radius))
    return {
        "coverage": coverage,
        "within_target": sum(0.75 <= portion <= 0.90 for portion in coverage.values()),
        "total_gap": sum(max(0.75 - portion, portion - 0.90, 0) for portion in coverage.values()),
        "median_error": float(np.median(np.concatenate(list(residuals.values())))),
    }


def select_life(root, dataset, models, policy, train_rows):
    current = models["life"]
    cases = _validation_life_cases(root, dataset, models, policy)
    if len(cases) < 2 or any(len(rows) < 10 for rows in cases.values()):
        return current, {"reason": "insufficient independent validation parents"}

    options = []
    settings = current.get_params()
    for changes in ({}, *LIFE_ALTERNATIVES):
        candidate = (
            current if not changes else HistGradientBoostingRegressor(**(settings | changes))
        )
        if changes:
            candidate.fit(
                features.life_inputs(
                    train_rows["x"], usage_agnostic=policy.get("rul_usage_agnostic", False)
                ),
                train_rows["target"],
            )
        score = _compare_life(
            candidate, cases, profile_campaign=dataset.get("profile_campaign", False)
        )
        options.append((candidate, {"parameters": changes, "metrics": score}))

    def rank(option):
        score = option[1]["metrics"]
        if score is None:
            return (1, 0, 0, 0)
        if "mean_profile_median_error" in score:
            return (0, score["mean_profile_median_error"], 0, 0)
        return (0, -score["within_target"], score["total_gap"], score["median_error"])

    winner = min(options, key=rank)
    return winner[0], {
        "chosen": winner[1],
        "rejected": [row for _, row in options if row is not winner[1]],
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
        models = fit(
            rows, roles, eligible, seed, usage_agnostic=dataset.get("robust_campaign", False)
        )
        fitted = time.perf_counter()
        policy, tuning = select_policy(
            root, dataset, models, rows["x"][eligible["forest"]], rows["x"][eligible["life"]]
        )
        models["life"], life_tuning = select_life(
            root, dataset, models, policy, rows[eligible["life"]]
        )
        selected = time.perf_counter()
        selection = (
            calibration.PROFILE_SELECTION
            if dataset.get("profile_campaign", False)
            else calibration.SELECTION
        )
        metadata = {
            "classes": [str(k) for k in models["fault"].classes_],
            "schema": features.SCHEMA,
            "seed": seed,
            "versions": versions(),
            "policy": policy,
            "references": refs,
            "checksums": model_checksums(models),
            "data_sha256": dataset["data_sha256"],
            "selection": selection,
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
                "life_validation": life_tuning,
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
            root, dataset, models, policy, metadata["candidate_digest"], selection=selection
        )
        metadata["training"]["calibration_seconds"] = time.perf_counter() - selected
        return models, metadata
