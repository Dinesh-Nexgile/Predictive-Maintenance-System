"""Offline, operator-only model jobs. No endpoint accepts Python model bytes."""

from aimi.core import db
from aimi.ml import artifacts, data
from aimi.pm.registry import register


def run_model(
    home, action, seed, *, profile_campaign=False, extended_cohort=False, robust_campaign=False
):
    root = home / "cohorts" / str(seed)
    if action == "generate":
        metadata = data.generate(
            root,
            seed,
            profile_campaign=profile_campaign,
            extended_cohort=extended_cohort,
            robust_campaign=robust_campaign,
        )
        return {k: metadata[k] for k in ("data_sha256", "counts", "preparation")}
    if profile_campaign or extended_cohort or robust_campaign:
        raise ValueError("choose the profile protocol when generating the cohort")
    dataset = data.read(root)
    if dataset["seed"] != seed or dataset["sample"]:
        raise ValueError("full matching cohort required")
    if action == "train":
        from aimi.ml.training import train

        models, meta = train(root, seed)
        probes = [rows["x"][0].tolist() for _, _, rows in data.batches(root, dataset, "validation")]
        bundle = artifacts.save(home, models, meta, probes)
        return {
            "bundle": bundle,
            "fit_seconds": meta["training"]["fit_seconds"],
            "calibration": meta["calibration"]["valid"],
        }
    from aimi.ml.evaluation import evaluate

    path = home / "aimi.db"
    with db.connect(path) as c:
        if c.exec_driver_sql("SELECT count(*) FROM demo_profile").scalar() < 20:
            raise ValueError("install the catalogue first")
    manifest, models = artifacts.candidate(home, seed)
    meta = manifest["metadata"]
    if dataset["data_sha256"] != meta["data_sha256"]:
        raise ValueError("different parents")
    report = evaluate(root, models, meta)
    release = artifacts.seal(home, manifest, report)
    db.write(path, lambda c: register(c, release, report))
    return {
        "bundle": meta["candidate_digest"],
        "report_sha256": release["report_sha256"],
        "profiles": {k: v["status"] for k, v in report["profiles"].items()},
    }
