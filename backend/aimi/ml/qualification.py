"""Recompute approval from the sealed evaluation evidence before trusting a verdict."""

from . import calibration, data, metrics


def _count(value):
    if type(value) is not int or value < 0:
        raise ValueError("invalid count")
    return value


def _shared(meta, report):
    counts = meta["training"]["split_counts"]
    cohort_sizes = (
        data.EXTENDED_PARTITIONS if meta["policy"].get("extended_cohort") else data.PARTITIONS
    )
    full = counts == {k: n * len(data.PROFILES) for k, n in cohort_sizes.items()}
    test, stress = report["aggregate"], report["stress"]
    if (test["parents"], stress["parents"]) != (counts["test"], counts["stress"]):
        raise ValueError("wrong split sizes")
    cal = meta["calibration"]
    if report["calibration_digest"] != data.digest(cal) or type(cal["valid"]) is not bool:
        raise ValueError("wrong calibration")
    if cal["valid"]:
        if any(_count(cal["counts"][code]) < 10 for code in data.PROFILES):
            raise ValueError("incomplete calibration")
        for code in data.PROFILES:
            calibration.radius(cal, meta["checksums"]["life"], code)

    # metrics.shared_gates counts these episodes across both held-out cohorts.
    challenge = report["shared"]["challenge"]
    confirmed = _count(challenge["confirmed_unknown"])
    controls = _count(challenge["healthy_controls"])
    joint = _count(challenge["joint_parents"])
    if confirmed > joint or controls + joint > stress["parents"]:
        raise ValueError("inconsistent challenge counts")
    for key in ("unknown", "forest"):
        episodes = sum(_count(cohort[key]["episodes"]) for cohort in (test, stress))
        hours = sum(_count(cohort[key]["healthy_hours"]) for cohort in (test, stress))
        if episodes != _count(challenge["episodes"][key]) or hours != _count(
            challenge["healthy_hours"]
        ):
            raise ValueError("wrong challenge burden")
    burden = challenge["episodes"]
    novelty = confirmed > 0 and controls > 0 and burden["unknown"] <= burden["forest"]
    expected = metrics.decide(
        {
            "integrity": metrics.gate(int(full), "==", 1),
            "calibration": metrics.gate(int(cal["valid"]), "==", 1),
            "novelty": metrics.gate(int(novelty), "==", 1),
        }
    )
    # JSON comparison distinguishes booleans from 0 and 1.
    if data.canonical({k: report["shared"][k] for k in expected}) != data.canonical(expected):
        raise ValueError("inconsistent shared gates")
    return expected


def _profile(item, shared, revision):
    model = item["model"]
    tp, fp, fn = (_count(model[k]) for k in ("tp", "fp", "fn"))
    ratios = {
        "recall": metrics.ratio(tp, tp + fn),
        "precision": metrics.ratio(tp, tp + fp),
        "false_per_1000h": metrics.ratio(
            1000 * _count(model["episodes"]), _count(model["healthy_hours"])
        ),
        "coverage": metrics.ratio(_count(model["covered"]), _count(model["issued"])),
    }
    if data.canonical({k: model[k] for k in ratios}) != data.canonical(ratios):
        raise ValueError("inconsistent rates")
    paired = _count(model["paired"])
    for key, allowed in (("paired_durations", data.DAYS), ("paired_drivers", data.DRIVERS[1:])):
        labels = item[key]
        if (
            not isinstance(labels, list)
            or len(labels) > paired
            or len(labels) != len(set(labels) & set(allowed))
        ):
            raise ValueError("invalid paired groups")
    for row in (model, item["formula"]):
        matched = row["paired_metrics"]
        if (
            _count(row["paired"]) != paired
            or _count(matched["issued"]) != paired
            or paired > _count(row["issued"])
            or row["median_absolute_error"] != matched["median_absolute_error"]
            or (row["median_absolute_error"] is not None and row["median_absolute_error"] < 0)
            or any(
                row[k] is not None and type(row[k]) not in (float, int)
                for k in ("median_lead", "median_absolute_error")
            )
        ):
            raise ValueError("inconsistent comparison")
    expected = metrics.qualify(item, shared, revision)
    keys = ("revision", "status", "targets_met", "reasons", "gates")
    if data.canonical({k: item[k] for k in keys}) != data.canonical({k: expected[k] for k in keys}):
        raise ValueError("inconsistent profile gates")
    return expected["targets_met"]


def approvals(meta, report):
    """Reject malformed claims atomically. Genuine blocked profiles remain reportable."""
    try:
        revisions = {k: v["revision"] for k, v in data.PROFILES.items()}
        if (
            meta["revisions"] != revisions
            or report["profiles"].keys() != revisions.keys()
            or report["candidate_digest"] != meta["candidate_digest"]
            or report["data_sha256"] != meta["data_sha256"]
            or report["digest"] != data.digest({k: v for k, v in report.items() if k != "digest"})
        ):
            raise ValueError("wrong source")
        shared = _shared(meta, report)
        return {
            code: _profile(report["profiles"][code], shared, rev) for code, rev in revisions.items()
        }
    except (AttributeError, KeyError, OverflowError, TypeError, ValueError) as error:
        raise ValueError("inconsistent qualification evidence") from error
