"""One sealed independent evaluation per candidate and synthetic cohort."""

import hashlib
import json
from pathlib import Path

import numpy as np
from filelock import FileLock
from threadpoolctl import threadpool_limits

from . import calibration, comparison, data, features, metrics, scoring, training

# Offline replay uses one-hour reservations. A left-edge sample is visible at
# the next checkpoint only after processing its containing interval.
DELAY = 1


def _visible(item, starts):
    minimum = 0 if not item["role"] else item["onset"]
    return sorted(
        {int(t) + DELAY for t in starts if t >= minimum and int(t) + DELAY < item["cutoff"]}
    )


def _warning_events(item, rows, flags):
    usage = rows["usage"]
    known = flags["known"] != 0
    classifier = scoring.episodes(known, usage, flags["candidate"] == 0)
    forest = scoring.episodes(flags["forest"], usage, ~flags["outlier"])
    unknown = scoring.episodes(flags["novel"], usage, ~flags["outlier"])
    union = flags["novel"] | known | rows["persistent"]
    quiet = ~flags["outlier"] & (flags["candidate"] == 0) & ~rows["persistent"]
    combined = scoring.episodes(union, usage, quiet)
    # A statistical episode can begin between scheduled model boundaries.
    # Keep its original time when the same warning persists into an ML boundary.
    for start in item["episodes"]:
        j = int(np.searchsorted(usage, start))
        if j < len(usage) and usage[j] in combined and rows["persistent"][j]:
            combined.remove(usage[j])
        if j == 0 or not union[j - 1]:
            combined.append(start)
    return {
        key: _visible(item, times)
        for key, times in (
            ("model", combined),
            ("formula", item["episodes"]),
            ("forest", forest),
            ("classifier", classifier),
            ("unknown", unknown),
        )
    }


def _class_evidence(item, rows, predictions, flags):
    role = item["role"]
    confusion = np.zeros((3, 3), dtype=int)
    loss = 0.0
    if role != 3:
        selected = rows["progress"] >= 0.15 if role else rows["health"]
        np.add.at(confusion[role], flags["winner"][selected], 1)
        loss = -float(
            np.log(np.clip(predictions["scores"][selected, role], np.finfo(float).eps, 1)).sum()
        )
    confirmed = flags["known"][flags["known"] != 0]
    return {
        "confusion": confusion.tolist(),
        "loss": loss,
        "wrong_pattern": bool(role in (1, 2) and np.any(confirmed != role)),
        "unknown_to_known": bool(role == 3 and len(confirmed)),
        "max_novelty": float(predictions["novelty"].max()) if len(rows) else None,
    }


def _forecasts(item, rows, outputs, evidence, metadata):
    if item["role"] not in (1, 2):
        return None, [], "not_single_driver"
    if item["censored"]:
        return None, [], "censored"
    h = data.history(item)
    if h["trajectory"] != item["trajectory"] or h["crossing"] != item["crossing"]:
        raise ValueError("test history changed after preparation")
    first = scoring.first_confirmed(rows, evidence)
    indices = np.flatnonzero((rows["usage"] >= item["onset"]) & (rows["usage"] < item["crossing"]))
    hours = comparison.formula(h, rows["index"][indices], item["profile"])
    result = []
    selected = None
    reason = "missed" if not evidence["known"].any() else "unsupported"
    for i, formula in zip(indices, hours, strict=True):
        point = outputs["point"][i]
        model = None
        if not evidence["known"][i]:
            missing = "unconfirmed"
        elif not evidence["supported"][i]:
            missing = "outside:" + features.unsupported(rows["x"][i], metadata["policy"])
        elif not evidence["eligible"][i]:
            missing = "contradiction"
        else:
            try:
                model = calibration.interval(
                    point, metadata["calibration"], metadata["checksums"]["life"]
                )
                missing = None
            except ValueError:
                missing = "invalid_prediction" if point < 0 else "invalid_calibration"
        truth = float(rows["target"][i])
        row = {
            "usage": int(rows["usage"][i]),
            "truth": truth,
            "model": model,
            "formula": formula,
            "class": int(evidence["known"][i]),
            "reason": missing,
            "model_error": float(model[1] - truth) if model else None,
            "formula_error": formula[1] - truth if formula else None,
        }
        result.append(row)
        if first == i:
            selected = row
            reason = missing
    return selected, result, reason


def outcome(item, rows, outputs, evidence, metadata):
    first, updates, reason = _forecasts(item, rows, outputs, evidence, metadata)
    details = {
        k: item[k]
        for k in (
            "parent",
            "profile",
            "revision",
            "split",
            "role",
            "days",
            "perturbation",
            "onset",
            "crossing",
            "censored",
            "cutoff",
            "eligible",
        )
    }
    return {
        **details,
        "epoch": 1,
        "warnings": _warning_events(item, rows, evidence),
        **_class_evidence(item, rows, outputs, evidence),
        "first": first,
        "updates": updates,
        "reason": reason,
    }


def _cohort(root, dataset, split, models, metadata, output):
    groups = {}
    for code, parents, rows in data.batches(root, dataset, split):
        scores = scoring.model_scores(models, rows["x"])
        evidence = scoring.sequences(parents, rows, scores, metadata["policy"])
        group = []
        for item in parents:
            part = scoring.section(item)
            record = outcome(
                item, rows[part], scoring.cut(scores, part), scoring.cut(evidence, part), metadata
            )
            group.append(record)
            output.write((data.canonical(record) + "\n").encode())
        output.flush()
        groups[code] = group
    return groups


def _breakdown(group, field, labels):
    return {
        str(label): metrics.summary([p for p in group if p[field] == label]) for label in labels
    }


def _compact(group):
    report = metrics.summary(group)
    report["by_duration"] = _breakdown(group, "days", data.DAYS)
    report["by_driver"] = {
        name: metrics.summary([p for p in group if p["role"] == idx])
        for idx, name in enumerate((*data.DRIVERS, "unknown"))
        if any(p["role"] == idx for p in group)
    }
    return report


def _check(root, dataset, models, metadata):
    candidate = metadata["candidate_digest"]
    frozen = json.loads((root / "candidate.json").read_text("utf8"))
    if (
        set(models) != {"forest", "fault", "life"}
        or training.identity(metadata) != candidate
        or training.identity(frozen) != candidate
        or metadata["schema"] != features.SCHEMA
        or metadata["versions"] != training.versions()
        or metadata["checksums"] != training.model_checksums(models)
        or metadata["data_sha256"] != dataset["data_sha256"]
    ):
        raise ValueError("candidate changed after lock")
    calibration_record = json.loads((root / "calibration.json").read_text("utf8"))
    cal = metadata["calibration"]
    expected = calibration.summarize(
        calibration_record["members"], data.PROFILES, metadata["checksums"]["life"]
    )
    if (
        calibration_record["summary"] != cal
        or cal["candidate_digest"] != candidate
        or any(cal[key] != value for key, value in expected.items())
    ):
        raise ValueError("calibration mismatch")


def _checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _evaluate(root, dataset, models, metadata):
    _check(root, dataset, models, metadata)
    candidate = metadata["candidate_digest"]
    lock = root / "evaluation.lock.json"
    report_file = root / "report.json"
    outcomes = root / "outcomes.jsonl"
    seal = {
        "candidate_digest": candidate,
        "data_sha256": dataset["data_sha256"],
        "calibration_digest": data.digest(metadata["calibration"]),
        "processing_hours": DELAY,
    }
    if lock.exists():
        if json.loads(lock.read_text("utf8")) != seal:
            raise ValueError("independent test cohort already reserved")
        if report_file.exists():
            report = json.loads(report_file.read_text("utf8"))
            key = report.pop("digest")
            if (
                key != data.digest(report)
                or _checksum(outcomes) != report["outcomes_sha256"]
                or any(report[k] != v for k, v in seal.items())
            ):
                raise ValueError("evaluation integrity failure")
            return {**report, "digest": key}
    else:
        with lock.open("x", encoding="utf8") as file:
            file.write(data.canonical(seal))
    temp = root / "outcomes.tmp"
    with temp.open("wb") as stream:
        main = _cohort(root, dataset, "test", models, metadata, stream)
        stress = _cohort(root, dataset, "stress", models, metadata, stream)
    temp.replace(outcomes)
    independent = [item for records in main.values() for item in records]
    challenges = [item for records in stress.values() for item in records]
    full = not dataset["sample"] and dataset["counts"] == {
        k: v * 20 for k, v in data.PARTITIONS.items()
    }
    shared = metrics.shared_gates(
        independent, challenges, integrity=full, calibration=metadata["calibration"]["valid"]
    )
    profiles = {}
    for code, p in data.PROFILES.items():
        values = _compact(main.get(code, []))
        profiles[code] = metrics.qualify(values, shared, p["revision"])
    report = {
        **seal,
        "profiles": profiles,
        "shared": shared,
        "outcomes_sha256": _checksum(outcomes),
        "aggregate": _compact(independent),
        "stress": {
            **_compact(challenges),
            "profiles": {code: metrics.summary(group) for code, group in stress.items()},
        },
    }
    report["digest"] = data.digest(report)
    tmp_report = root / "report.tmp"
    tmp_report.write_text(data.canonical(report), "utf8")
    tmp_report.replace(report_file)
    return report


def evaluate(path, models, metadata):
    root = Path(path)
    with FileLock(str(root / "training.lock"), timeout=0), threadpool_limits(limits=1):
        return _evaluate(root, data.read(root), models, metadata)
