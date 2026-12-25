"""Profile releases. Trust comes from the stopped local evaluation job, never HTTP."""

import json
from pathlib import Path
from uuid import uuid4

from aimi.core import db, history
from aimi.core.clock import iso, now_ms
from aimi.core.errors import Problem
from aimi.ml import artifacts

from .catalogue import canonical, digest
from .models import ModelPage, ModelVersion


def home(c):
    return Path(c.engine.url.database).parent


def register(c, manifest, report):
    meta = manifest["metadata"]
    bundle = meta["candidate_digest"]
    if (
        manifest["report_sha256"] != digest(report)
        or set(report["profiles"]) != set(meta["revisions"])
        or report["candidate_digest"] != bundle
        or report["data_sha256"] != meta["data_sha256"]
        or report["digest"] != digest({k: v for k, v in report.items() if k != "digest"})
    ):
        raise ValueError("incomplete report")
    previous = c.exec_driver_sql(
        """SELECT training_json FROM pm_model_version
        WHERE json_extract(training_json,'$.candidate_digest')=?""",
        (bundle,),
    ).all()
    if previous:
        if len(previous) != len(report["profiles"]) or any(
            json.loads(r.training_json)["manifest_sha256"] != digest(manifest) for r in previous
        ):
            raise ValueError("different evaluation already registered")
        return
    trained = now_ms()
    for code, item in sorted(report["profiles"].items()):
        rev = meta["revisions"][code]
        if item["revision"] != rev:
            raise ValueError("wrong revision")
        profile = c.exec_driver_sql(
            """SELECT p.* FROM demo_profile p JOIN pm_component_type t
            ON t.id=p.type_id WHERE t.code=? AND p.revision=?""",
            (code, rev),
        ).one()
        number = c.exec_driver_sql(
            """SELECT coalesce(max(version_no),0)+1 FROM pm_model_version
            WHERE component_type_id=?""",
            (profile.type_id,),
        ).scalar()
        passed = bool(
            item["targets_met"]
            and item["status"] == "Qualified"
            and not item["reasons"]
            and meta["calibration"]["valid"]
            and report["shared"]["passed"]
            and all(
                report["shared"]["gates"].get(g, {}).get("passed")
                for g in ("integrity", "calibration", "novelty")
            )
            and all(
                item["gates"].get(g, {}).get("passed")
                for g in (
                    "recall",
                    "precision",
                    "false_per_1000h",
                    "lead",
                    "error",
                    "coverage_low",
                    "coverage_high",
                    "paired",
                    "healthy_hours",
                    "durations",
                    "drivers",
                )
            )
        )
        info = {
            k: meta[k]
            for k in (
                "schema",
                "candidate_digest",
                "versions",
                "checksums",
                "seed",
                "policy",
                "classes",
                "calibration",
                "training",
                "revisions",
            )
        }
        info.update(
            code=code,
            revision=rev,
            profile_digest=profile.digest,
            format=artifacts.FORMAT,
            report_sha256=manifest["report_sha256"],
            manifest_sha256=digest(manifest),
            shared=report["shared"],
            outcome={k: v for k, v in item.items() if k not in ("model", "formula")},
        )
        c.exec_driver_sql(
            """INSERT INTO pm_model_version(id,component_type_id,profile_id,version_no,
            trained_at,training_json,data_sha256,input_version,file_name,file_sha256,warning_level,
            model_accuracy_json,formula_accuracy_json,targets_met) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                str(uuid4()),
                profile.type_id,
                profile.id,
                number,
                trained,
                canonical(info),
                meta["data_sha256"],
                meta["schema"]["version"],
                artifacts.FILE if passed else artifacts.BLOCKED,
                manifest["sha256"],
                meta["policy"]["known_cutoff"],
                canonical(item["model"]),
                canonical(item["formula"]),
                int(passed),
            ),
        )


def health(c, version):
    if not version.targets_met:
        return "blocked"
    try:
        artifacts.inspect_version(home(c), version)
    except FileNotFoundError:
        return "missing"
    except Exception:  # noqa: BLE001 - estimator or I/O failure must preserve statistical operation
        return "invalid"
    return "verified"


def status(path):
    with db.connect(path) as c:
        rows = c.exec_driver_sql("SELECT * FROM pm_model_version WHERE status='active'").all()
        if not rows:
            return "statistical_fallback"
        return "verified" if all(health(c, r) == "verified" for r in rows) else "degraded"


def _view(c, row, *, detail=False):
    info = json.loads(row.training_json or "{}")
    train = info.get("training", {})
    evaluation = info.get("outcome", {})
    if not detail:
        # Keep large breakdown tables on the detail endpoint only.
        evaluation = {k: v for k, v in evaluation.items() if k not in ("by_duration", "by_driver")}
    policy = info.get("policy", {})
    failures = list(evaluation.get("reasons", []))
    if row.status == "active":
        last = c.exec_driver_sql(
            """SELECT json_extract(new_json,'$.reason') FROM core_audit_event
            WHERE action='model.fallback' AND object_type='model' AND object_id=?
            AND occurred_at>=? ORDER BY seq DESC LIMIT 1""",
            (row.id, row.activated_at),
        ).scalar()
        if last:
            failures.append(f"Runtime fallback since activation — {last}")
    return ModelVersion(
        id=row.id,
        profile_id=row.pid,
        code=row.code,
        revision=row.revision,
        version=row.version_no,
        status=row.status or "pending",
        qualified=bool(row.targets_met),
        health=health(c, row) if row.id else "pending",
        bundle=info.get("candidate_digest"),
        trained_at=iso(row.trained_at) if row.id else None,
        counts=train.get("split_counts", {}),
        metrics=json.loads(row.model_accuracy_json or "{}"),
        formula=json.loads(row.formula_accuracy_json or "{}"),
        calibration=info.get("calibration", {}),
        failures=failures,
        shared=info.get("shared", {}),
        thresholds={k: v for k, v in policy.items() if k not in ("minimum", "maximum")},
        limits={k: policy[k] for k in ("minimum", "maximum") if k in policy},
        training={
            **{
                k: train[k]
                for k in (
                    "fit_seconds",
                    "validation_seconds",
                    "calibration_seconds",
                    "cap",
                    "preparation",
                    "eligible_counts",
                    "configuration",
                )
                if k in train
            },
            **{
                k: info[k]
                for k in ("versions", "seed", "schema", "classes", "report_sha256")
                if k in info
            },
            **{
                k: v
                for k, v in evaluation.items()
                if k not in ("reasons", "revision", "status", "targets_met")
            },
        },
    )


_BASE = """SELECT v.*,t.code,p.id AS pid,p.revision FROM demo_profile p
JOIN pm_component_type t ON t.id=p.type_id
LEFT JOIN pm_model_version v ON p.id=v.profile_id AND p.type_id=v.component_type_id"""


def _active(c):
    return [
        list(row)
        for row in c.exec_driver_sql(
            "SELECT id,activated_at FROM pm_model_version WHERE status='active' ORDER BY id"
        )
    ]


def page(c, limit=50, cursor=None):
    # Pending profiles have a deterministic cursor even before their first registration.
    sql = (
        """ FROM (SELECT versions.*,coalesce(id,pid) AS token FROM (""" + _BASE + """) versions)"""
    )
    total = c.exec_driver_sql("SELECT count(*)" + sql).scalar()
    rows = c.exec_driver_sql(
        "SELECT *" + sql + " WHERE token>? ORDER BY token LIMIT ?", (cursor or "", limit + 1)
    ).all()
    return ModelPage(
        items=[_view(c, row) for row in rows[:limit]],
        total=total,
        next_cursor=rows[limit - 1].token if len(rows) > limit else None,
        active_digest=digest(_active(c)),
    )


def get(c, key):
    row = c.exec_driver_sql(_BASE + " WHERE v.id=?", (key,)).first()
    if not row:
        raise Problem(404, "NOT_FOUND")
    return _view(c, row, detail=True)


def _selection(c, anchor, body):
    rows = c.exec_driver_sql(
        _BASE
        + """ WHERE v.id IN (SELECT value FROM json_each(?))
        AND v.targets_met=1 AND p.digest=json_extract(v.training_json,'$.profile_digest')
        AND t.code=json_extract(v.training_json,'$.code')
        AND p.revision=json_extract(v.training_json,'$.revision') ORDER BY v.id""",
        (canonical(body.version_ids),),
    ).all()
    if (
        anchor not in {r.id for r in rows}
        or len(rows) != len(body.version_ids)
        or len({r.component_type_id for r in rows}) != len(rows)
        or len({json.loads(r.training_json)["manifest_sha256"] for r in rows}) != 1
    ):
        raise Problem(409, "MODEL_TARGETS_MISSED")
    return rows


def prepare(c, anchor, body):
    # Preflight failures are raised only after checking for an authorized replay.
    try:
        rows = _selection(c, anchor, body)
        stamps = [artifacts.load(home(c), row)[2] for row in rows]
        return (digest([list(row) for row in rows]), stamps), page(c, 200)
    except Exception:  # noqa: BLE001 - estimator or I/O failure must preserve statistical operation
        return None


def switch(c, actor, anchor, body, release):
    before = _active(c)
    if digest(before) != body.expected_digest:
        raise Problem(409, "VERSION_CONFLICT")
    if not c.exec_driver_sql("SELECT id FROM pm_model_version WHERE id=?", (anchor,)).first():
        raise Problem(404, "NOT_FOUND")
    rows = _selection(c, anchor, body)
    try:
        stamps = [
            artifacts.fingerprint(home(c), json.loads(r.training_json)["candidate_digest"])
            for r in rows
        ]
    except OSError, ValueError:
        raise Problem(409, "MODEL_TARGETS_MISSED") from None
    if not release or release[0] != (digest([list(row) for row in rows]), stamps):
        raise Problem(409, "MODEL_TARGETS_MISSED")
    at = max([actor.at, *(t + 1 for _, t in before)])
    c.exec_driver_sql("UPDATE pm_model_version SET status='retired' WHERE status='active'")
    c.exec_driver_sql(
        """UPDATE pm_model_version SET status='active', activated_at=?,activated_by=?
        WHERE id IN (SELECT value FROM json_each(?))""",
        (at, actor.uid, canonical(body.version_ids)),
    )
    history.record(
        c,
        actor,
        "model.activate",
        "model",
        anchor,
        reason=body.reason,
        before={"selection": before},
        after={"selection": _active(c)},
    )
    # Use the already verified read snapshot. Do not reload old artifacts under the write lock.
    result = release[1]
    result.active_digest = digest(_active(c))
    for item in result.items:
        if item.id in body.version_ids:
            item.status = "active"
        elif item.status == "active":
            item.status = "retired"
    return result.model_dump(mode="json")
