"""Audit one operator-registered release and exercise eligible P9 fixtures in isolation.

Run with the model home stopped. Read pins only from its local registry. No live
activation, status changes, model fitting, imports or writes to that home.
"""

import argparse
import json
import shutil
import tempfile
from pathlib import Path
from uuid import uuid4

from aimi.core import db, history
from aimi.ml import artifacts
from aimi.pm import registry
from aimi.pm.catalogue import digest, reference
from aimi.pm.models import Activate
from verify_matrix import build_id, cases, install, run_case
from verify_models import check


def source(home, seed, directory):
    with db.connect(home / "aimi.db") as c:
        c.exec_driver_sql("PRAGMA query_only=ON")
        versions = c.exec_driver_sql(
            """SELECT * FROM pm_model_version
            WHERE json_extract(training_json, '$.seed')=?""",
            (seed,),
        ).all()
    if len(versions) != 20:
        raise ValueError("expected a complete registration for this seed")
    info = [json.loads(v.training_json) for v in versions]
    if len({i["manifest_sha256"] for i in info}) != 1:
        raise ValueError("mixed releases")
    bundle = info[0]["candidate_digest"]
    root = artifacts.folder(home, bundle)
    dest = directory / "models" / bundle
    dest.mkdir(parents=True)
    for name in [artifacts.FILE, "manifest.json", "report.json"]:
        shutil.copyfile(root / name, dest / name)
    manifest = json.loads((dest / "manifest.json").read_bytes())
    report = json.loads((dest / "report.json").read_bytes())
    if digest(manifest) != info[0]["manifest_sha256"] or digest(report) != info[0]["report_sha256"]:
        raise ValueError("registered pins do not match files")
    return manifest, report


def approve(c, manifest, report, qualified):
    registry.register(c, manifest, report)
    versions = c.exec_driver_sql(
        "SELECT id, training_json FROM pm_model_version WHERE targets_met=1 ORDER BY id"
    ).all()
    if sorted(json.loads(r.training_json)["code"] for r in versions) != qualified:
        raise ValueError("different qualification outcomes")
    if not versions:
        return
    uid = c.exec_driver_sql("SELECT id FROM core_user WHERE username='platform_admin'").scalar_one()
    actor = history.Actor(uid, ("PLATFORM_ADMIN",), history.system().at, str(uuid4()), None)
    body = Activate(
        version_ids=[r.id for r in versions],
        expected_digest=digest([]),
        reason="Isolated synthetic test of registered qualified profiles",
    )
    anchor = versions[0].id
    registry.switch(c, actor, anchor, body, registry.prepare(c, anchor, body))


def verify(output, home, seed, replay_seed, reviewer=None):
    home = home.absolute()
    build = build_id()
    independent = check(home, seed, replay_seed)
    selected = [x for x in cases() if x["category"] == "functional"]
    totals = {"blocked": 0, "failed": 0, "passed": 0, "not run": 0}
    with (
        tempfile.TemporaryDirectory(prefix="trained-p9-") as temp,
        output.open("x", encoding="utf8") as stream,
    ):
        directory = Path(temp)
        manifest, report = source(home, seed, directory)

        def emit(row):
            totals[row["result"]] += 1
            print(json.dumps(row, allow_nan=False), file=stream, flush=True)
            print(row["case"], row["result"], flush=True)

        for fixture, config in reference()["fixtures"].items():
            path, data = install(directory, fixture)
            db.write(path, lambda c: approve(c, manifest, report, independent["qualified"]))
            for code in sorted({s for group in config["parent_profiles"].values() for s in group}):
                comp = next(x for x in data["components"] if x["code"] == code)
                shared = {
                    "profile": code,
                    "build": build,
                    "reviewer": reviewer,
                    "method": "model",
                    "revision": comp["revision"],
                    "profile_digest": comp["digest"],
                    "fixture": fixture,
                    "fixture_digest": data["digest"],
                    "parent": comp["tag"],
                    "seed": data["seed"],
                    "candidate": report["candidate_digest"],
                    "training_seed": seed,
                }
                blocked = code not in independent["qualified"]
                reasons = report["profiles"][code]["reasons"]
                emit(
                    dict(
                        shared,
                        run=str(uuid4()),
                        case=f"qualification-{code}",
                        category="qualification",
                        expected="All frozen profile and shared activation gates pass",
                        result="blocked" if blocked else "passed",
                        reasons=reasons,
                        gates=report["profiles"][code]["gates"],
                    )
                )
                observed = [r for r in independent["checks"] if r["profile"] == code]
                demonstrated = any(r["confirmed"] and r["selected"] for r in observed)
                emit(
                    dict(
                        shared,
                        run=str(uuid4()),
                        case=f"replay-{code}",
                        category="replay",
                        expected="Independent known confirmation with a selected regressor",
                        replay_seed=replay_seed,
                        observations=observed,
                        reasons=reasons,
                        result="blocked" if blocked else "passed" if demonstrated else "failed",
                    )
                )
                for case in selected:
                    if case["profile"] != code:
                        continue
                    record = {
                        **shared,
                        **case,
                        "case": "model-" + case["case"],
                        "run": str(uuid4()),
                        "expected": f"Exercise {case['kind']} with qualified model and production policy",
                    }
                    if blocked:
                        record.update(result="blocked", reasons=reasons)
                    else:
                        with db.connect(path) as c:
                            c.exec_driver_sql("BEGIN")
                            try:
                                record.update(run_case(c, data, comp, case, trained=True))
                            finally:
                                c.rollback()
                    emit(record)
        print(totals)
        if sum(totals.values()) != 140 or totals["failed"]:
            raise ValueError("incomplete or failed replay checks")
        return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--replay-seed", type=int, required=True)
    parser.add_argument("--reviewer")
    args = parser.parse_args()
    counts = verify(
        args.output, db.local_path(args.home), args.seed, args.replay_seed, args.reviewer
    )
    if counts["blocked"]:
        raise SystemExit(2)
