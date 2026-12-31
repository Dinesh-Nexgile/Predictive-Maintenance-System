"""Operator-owned model store. Never deserialize a user-selected file or a sidecar alone."""

import hashlib
import io
import json
import math
import re
from functools import lru_cache

from aimi.pm.catalogue import REFERENCE_DIGEST, canonical, digest

FORMAT = "aimi-local-v3.2.1"
FILE = "estimators.joblib"
BLOCKED = "NOT_QUALIFIED"


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _checked(path):
    if path.is_symlink() or path.is_junction() or path.resolve() != path:
        raise ValueError("untrusted model path")
    return path


def folder(home, bundle):
    if not re.fullmatch("[0-9a-f]{64}", bundle):
        raise ValueError("invalid bundle")
    return _checked(_checked(home / "models") / bundle)


def _file(root, name):
    return _checked(root / name)


def _write(path, raw):
    if path.exists() and path.read_bytes() == raw:
        return
    with path.open("xb") as stream:
        stream.write(raw)


def _pin(home, seed):
    return _file(_checked(home / ".model-registry"), f"{int(seed)}.json")


def _schema(meta, *, calibrated):
    from . import calibration, data, features, training

    if (
        meta["schema"] != features.SCHEMA
        or meta["versions"] != training.versions()
        or meta["classes"] != sorted(data.DRIVERS)
        or meta["revisions"] != {k: p["revision"] for k, p in data.PROFILES.items()}
        or training.identity(meta) != meta["candidate_digest"]
    ):
        raise ValueError("incompatible candidate")
    cal = meta["calibration"]
    if (
        cal["regressor_checksum"] != meta["checksums"]["life"]
        or cal["alpha"] != calibration.ALPHA
        or cal["selection"] != meta["selection"]
        or cal["selection"] not in (calibration.SELECTION, calibration.PROFILE_SELECTION)
        or cal["n"] != sum(cal["counts"].values())
        or cal["k"] != (4 * (cal["n"] + 1) + 4) // 5
        or set(cal["counts"]) != set(meta["revisions"])
    ):
        raise ValueError("incompatible calibration")
    profile_mode = cal["selection"] == calibration.PROFILE_SELECTION
    usage_agnostic = meta["policy"].get("rul_usage_agnostic", False)
    if type(usage_agnostic) is not bool or (usage_agnostic and not profile_mode):
        raise ValueError("incompatible lifetime inputs")
    extended = meta["policy"].get("extended_cohort", False)
    if type(extended) is not bool or (extended and not profile_mode):
        raise ValueError("incompatible evaluation cohort")
    if profile_mode and set(cal.get("profile_q", {})) != set(meta["revisions"]):
        raise ValueError("incomplete profile calibration")
    score_hours = meta["policy"].get("score_hours", features.STANDARD_SCORE_HOURS)
    if score_hours != (
        features.PROFILE_SCORE_HOURS if profile_mode else features.STANDARD_SCORE_HOURS
    ):
        raise ValueError("incompatible scoring cadence")
    profiles = meta["policy"].get("profile_thresholds", {})
    if profiles and (
        not profile_mode
        or set(profiles) != set(meta["revisions"])
        or any(
            set(thresholds) != {"known_cutoff", "novelty_cutoff"}
            or any(
                type(cutoff) not in (float, int)
                or not math.isfinite(cutoff)
                or not 0 <= cutoff <= 1
                for cutoff in thresholds.values()
            )
            for thresholds in profiles.values()
        )
    ):
        raise ValueError("incompatible profile thresholds")
    if calibrated:
        if min(cal["counts"].values()) < 10:
            raise ValueError("insufficient calibration")
        for code in meta["revisions"]:
            calibration.radius(cal, meta["checksums"]["life"], code)


def _probe(models, meta, points):
    import numpy as np
    from sklearn.ensemble import (
        HistGradientBoostingClassifier,
        HistGradientBoostingRegressor,
        IsolationForest,
    )
    from threadpoolctl import threadpool_limits

    from .features import USAGE_INDEX
    from .training import model_checksums

    types = {
        "forest": IsolationForest,
        "fault": HistGradientBoostingClassifier,
        "life": HistGradientBoostingRegressor,
    }
    if (
        type(models) is not dict
        or models.keys() != types.keys()
        or any(type(models[k]) is not t or models[k].n_features_in_ != 42 for k, t in types.items())
        or list(models["fault"].classes_) != meta["classes"]
        or model_checksums(models) != meta["checksums"]
    ):
        raise ValueError("unexpected estimator")
    if meta["policy"].get("rul_usage_agnostic"):
        for stage in models["life"]._predictors:
            for tree in stage:
                nodes = tree.nodes
                if np.any(nodes["feature_idx"][nodes["is_leaf"] == 0] == USAGE_INDEX):
                    raise ValueError("usage-dependent lifetime estimator")
    x = np.asarray(points, dtype=np.float64)
    if x.ndim != 2 or not len(x) or x.shape[1] != 42 or not np.isfinite(x).all():
        raise ValueError("invalid probe")
    with threadpool_limits(limits=1):
        raw = np.column_stack(
            (
                -models["forest"].score_samples(x),
                models["fault"].predict_proba(x),
                models["life"].predict(x),
            )
        )
        labels = models["fault"].predict(x).tolist()
    if not np.isfinite(raw).all():
        raise ValueError("nonfinite smoke inference")
    return {"values": raw.tolist(), "classes": labels}


def _load(raw, manifest):
    import joblib
    import numpy as np

    if _sha(raw) != manifest["sha256"]:
        raise ValueError("artifact integrity")
    # The bytes consumed here are exactly those hashed, never a reopened filename.
    models = joblib.load(io.BytesIO(raw))
    probe = _probe(models, manifest["metadata"], manifest["points"])
    expected = manifest["probe"]
    if expected["classes"] != probe["classes"] or not np.allclose(
        probe["values"], expected["values"], rtol=0, atol=1e-9
    ):
        raise ValueError("reload parity")
    return models


def save(home, models, metadata, points):
    """Called only by the stopped CLI on freshly fitted estimators."""
    import joblib

    _schema(metadata, calibrated=False)
    bundle = metadata["candidate_digest"]
    root = folder(home, bundle)
    root.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    probe = _probe(models, metadata, points)
    joblib.dump(models, buffer, compress=3)
    raw = buffer.getvalue()
    manifest = {
        "format": FORMAT,
        "catalogue": REFERENCE_DIGEST,
        "metadata": metadata,
        "sha256": _sha(raw),
        "points": points,
        "probe": probe,
    }
    _write(_file(root, FILE), raw)
    _write(_file(root, "candidate.json"), canonical(manifest).encode())
    pin = _pin(home, metadata["seed"])
    pin.parent.mkdir(parents=True, exist_ok=True)
    _write(pin, canonical({"bundle": bundle, "digest": digest(manifest)}).encode())
    return bundle


def _manifest(root, name, pin):
    raw = _file(root, name).read_bytes()
    if _sha(raw) != pin:
        raise ValueError("untrusted manifest")
    record = json.loads(raw)
    if (
        record["format"] != FORMAT
        or record["catalogue"] != REFERENCE_DIGEST
        or record["metadata"]["candidate_digest"] != root.name
    ):
        raise ValueError("wrong source")
    return record


def candidate(home, seed):
    """The protected CLI registry, outside the artifact tree, pins unevaluated candidates."""
    pin = json.loads(_pin(home, seed).read_bytes())
    root = folder(home, pin["bundle"])
    manifest = _manifest(root, "candidate.json", pin["digest"])
    meta = manifest["metadata"]
    if meta["seed"] != seed:
        raise ValueError("wrong seed")
    _schema(meta, calibrated=False)
    return manifest, _load(_file(root, FILE).read_bytes(), manifest)


def seal(home, manifest, report):
    root = folder(home, manifest["metadata"]["candidate_digest"])
    # No raw parents or traces in the aggregate report in the serving store.
    final = {**manifest, "report_sha256": digest(report)}
    _write(_file(root, "report.json"), canonical(report).encode())
    _write(_file(root, "manifest.json"), canonical(final).encode())
    return final


def fingerprint(home, bundle):
    root = folder(home, bundle)

    def stat(name):
        s = _file(root, name).stat()
        return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)

    return tuple(stat(k) for k in (FILE, "manifest.json", "report.json"))


@lru_cache(maxsize=4)
def pinned(home, bundle, pin, sha, report_sha, stamp):
    """Verify the independent database pins before any deserialization."""
    from .qualification import approvals

    root = folder(home, bundle)
    manifest = _manifest(root, "manifest.json", pin)
    report = _file(root, "report.json").read_bytes()
    if (
        manifest["sha256"] != sha
        or manifest["report_sha256"] != report_sha
        or _sha(report) != report_sha
    ):
        raise ValueError("unverified report")
    metadata = manifest["metadata"]
    _schema(metadata, calibrated=True)
    report = json.loads(report)
    if not any(approvals(metadata, report).values()):
        raise ValueError("wrong or blocked candidate")
    return manifest, report


@lru_cache(maxsize=1)
def verified(home, bundle, pin, sha, report_sha, stamp):
    manifest, _ = pinned(home, bundle, pin, sha, report_sha, stamp)
    return _load(_file(folder(home, bundle), FILE).read_bytes(), manifest)


def _validate_version(home, version):
    from .scoring import profile_policy

    info = json.loads(version.training_json)
    bundle = info["candidate_digest"]
    if not version.targets_met or version.file_name != FILE or info["format"] != FORMAT:
        raise ValueError("unapproved version")
    stamp = fingerprint(home, bundle)
    pins = home, bundle, info["manifest_sha256"], version.file_sha256, info["report_sha256"], stamp
    manifest, report = pinned(*pins)
    meta = manifest["metadata"]
    result = report["profiles"][info["code"]]
    outcome = {k: v for k, v in result.items() if k not in ("model", "formula")}
    if (
        not result["targets_met"]
        or result["status"] != "Qualified"
        or result["reasons"]
        or canonical(info.get("shared")) != canonical(report["shared"])
        or canonical(info.get("outcome")) != canonical(outcome)
        or version.model_accuracy_json != canonical(result["model"])
        or version.formula_accuracy_json != canonical(result["formula"])
        or version.input_version != meta["schema"]["version"]
        or version.data_sha256 != meta["data_sha256"]
        or info["revision"] != meta["revisions"][info["code"]]
        or result["revision"] != info["revision"]
        or any(
            info[key] != meta[key]
            for key in (
                "schema",
                "versions",
                "seed",
                "training",
                "classes",
                "checksums",
                "policy",
                "calibration",
                "revisions",
            )
        )
        or version.warning_level != profile_policy(meta["policy"], info["code"])["known_cutoff"]
    ):
        raise ValueError("incompatible registration")
    return pins, meta, stamp


def load(home, version):
    pins, meta, stamp = _validate_version(home, version)
    return verified(*pins), meta, stamp


@lru_cache(maxsize=16)
def _probe_receipt(*pins):
    # Remember successful smoke checks without retaining every past model in RAM.
    # A change to any file identity or database pin requires a new check.
    verified(*pins)
    return True


def inspect_version(home, version):
    pins, _, _ = _validate_version(home, version)
    return _probe_receipt(*pins)
