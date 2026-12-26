"""PM-F13. Keep warning confirmation separate from measured lifetime evidence."""

import json
from typing import Literal
from uuid import uuid4

from fastapi import Request
from pydantic import Field

from aimi.core import history
from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, _read, requires
from aimi.core.wire import Input, Instant, Output

from .equipment_api import now, routes, transact

router = routes("Prediction reviews")
READ = "pm.asset.read"
WRITE = "pm.review.record"
WarningResult = Literal["confirmed", "different_or_absent", "awaiting"]


class IndependentFault(Input):
    component_id: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    occurred_at: Instant


class ReviewCorrection(Input):
    warning_result: WarningResult
    reason: str = Field(min_length=1, max_length=1000, pattern=r"\S")


class ReviewReceipt(Output):
    id: str
    prior_alert_id: str | None = None
    supersedes_id: str | None = None
    recorded_at: str


class Cases(Output):
    items: list[dict]
    counts: dict[str, int]
    eligible: int
    excluded: int
    percentage: float | None
    components: list[dict] = Field(default_factory=list)


def classify(usage, early, late):
    if usage is None or early is None or late is None or usage < 0:
        return "unverified"
    return "before" if usage < early else "after" if usage > late else "within"


def crossing(c, forecast, until, at):
    if not forecast or forecast.status != "available" or forecast.issued_usage is None:
        return None
    meta = json.loads(forecast.uncertainty_json)
    if (
        meta.get("threshold") is None
        or meta.get("direction") not in ("above", "below")
        or meta.get("observed_limit")
    ):
        return None
    return c.exec_driver_sql(
        """SELECT o.observed_at,o.usage_reading FROM pm_observation o
        JOIN pm_component_signal s ON s.id=o.component_signal_id WHERE s.component_id=? AND s.id=?
        AND o.observed_at>? AND o.observed_at<=? AND o.received_at<=?
        AND json_extract(o.context_json,'$.epoch')=? AND json_extract(o.context_json,'$.state')='steady'
        AND ((?='above' AND o.value>=?) OR (?='below' AND o.value<=?))
        ORDER BY o.observed_at LIMIT 1""",
        (
            forecast.component_id,
            meta.get("signal_id"),
            forecast.issued_at,
            until,
            at,
            meta.get("epoch"),
            meta["direction"],
            meta["threshold"],
            meta["direction"],
            meta["threshold"],
        ),
    ).first()


def measured(c, packet):
    """An unattended crossing has no approval snapshot or technician result."""
    at = packet["cutoff"]
    cid = packet["component_id"]
    for warning in c.exec_driver_sql(
        """SELECT l.id FROM pm_alert l WHERE l.component_id=?
         AND l.visible_at<=? AND l.state<>'closed' AND json_extract(l.urgency_reasons_json,'$.epoch')=?
         AND NOT EXISTS(SELECT 1 FROM pm_job j WHERE j.alert_id=l.id)
         AND NOT EXISTS(SELECT 1 FROM pm_prediction_review r WHERE r.alert_id=l.id)
         ORDER BY l.visible_at DESC,l.id""",
        (cid, at, packet["epoch"]),
    ):
        forecast = c.exec_driver_sql(
            """SELECT * FROM pm_forecast WHERE component_id=? AND issued_at<?
            AND status='available' AND json_extract(uncertainty_json,'$.epoch')=?
            AND NOT json_extract(uncertainty_json,'$.observed_limit')
            ORDER BY issued_at DESC,version_no DESC LIMIT 1""",
            (cid, packet["observed_at"], packet["epoch"]),
        ).first()
        observed = crossing(c, forecast, packet["observed_at"], at)
        if not observed or observed.usage_reading is None:
            continue
        if c.exec_driver_sql(
            """SELECT 1 FROM pm_prediction_review WHERE component_id=? AND crossing_observed_at=?""",
            (cid, observed.observed_at),
        ).first():
            return
        result = classify(
            observed.usage_reading - forecast.issued_usage,
            forecast.remaining_early,
            forecast.remaining_late,
        )
        key = str(uuid4())
        c.exec_driver_sql(
            """INSERT INTO pm_prediction_review(id,component_id,alert_id,forecast_id,warning_result,
             crossing_observed_at,crossing_usage,forecast_result,recorded_at) VALUES(?,?,?,?,'awaiting',?,?,?,?)""",
            (
                key,
                cid,
                warning.id,
                forecast.id,
                observed.observed_at,
                observed.usage_reading,
                result,
                at,
            ),
        )
        history.record(
            c,
            history.system(),
            "review.measured",
            "prediction_review",
            key,
            group=packet["asset_group_id"],
            after={"alert_id": warning.id, "forecast_id": forecast.id, "forecast_result": result},
        )
        return


def completion(c, job, actor, at, uid, body):
    approval = json.loads(
        c.exec_driver_sql(
            "SELECT snapshot_json FROM pm_action_decision WHERE id=?", (job.action_decision_id,)
        ).scalar_one()
    )["alert"]
    until = c.exec_driver_sql(
        "SELECT downtime_start_at FROM pm_job_completion WHERE id=?", (uid,)
    ).scalar_one()
    forecast = c.exec_driver_sql(
        "SELECT * FROM pm_forecast WHERE id=? AND component_id=? AND status='available'",
        (approval.get("forecast_id"), job.component_id),
    ).first()
    observed = crossing(c, forecast, until, at)
    if not forecast:
        # Resolve a missing approval range against the last issue *before* a
        # measured crossing, never the zero-hour estimate produced by it.
        epoch = approval.get("urgency_reasons", {}).get("epoch")
        for item in c.exec_driver_sql(
            """SELECT * FROM pm_forecast WHERE component_id=? AND issued_at<?
               AND status='available' AND json_extract(uncertainty_json,'$.epoch')=?
               ORDER BY issued_at DESC,version_no DESC""",
            (job.component_id, until, epoch),
        ):
            observed = crossing(c, item, until, at)
            if observed:
                forecast = item
                break
    usage = observed.usage_reading if observed else None
    result = (
        classify(usage - forecast.issued_usage, forecast.remaining_early, forecast.remaining_late)
        if usage is not None
        else "unverified"
    )
    warning = {
        "suspected_confirmed": "confirmed",
        "different_condition": "different_or_absent",
        "no_issue_found": "different_or_absent",
        "not_verified": "awaiting",
    }[body.finding]
    prior = c.exec_driver_sql(
        """SELECT r.id FROM pm_prediction_review r WHERE job_completion_id=? AND NOT EXISTS
          (SELECT 1 FROM pm_prediction_review n WHERE n.supersedes_id=r.id)""",
        (getattr(body, "supersedes_id", None),),
    ).scalar()
    key = str(uuid4())
    c.exec_driver_sql(
        "INSERT INTO pm_prediction_review VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            key,
            job.component_id,
            job.alert_id,
            forecast.id if forecast else None,
            uid,
            warning,
            observed.observed_at if observed else None,
            usage,
            result,
            at,
            actor.uid,
            prior,
            body.correction_reason if prior else None,
        ),
    )
    history.record(
        c,
        actor,
        "review.recorded",
        "prediction_review",
        key,
        group=job.asset_group_id,
        after={
            "alert_id": job.alert_id,
            "completion_id": uid,
            "warning_result": warning,
            "forecast_result": result,
        },
    )


def component(c, s, key):
    row = c.exec_driver_sql(
        """SELECT a.asset_group_id FROM pm_component m JOIN pm_asset a ON a.id=m.asset_id
       WHERE m.id=? AND a.in_scope AND a.asset_group_id IN (SELECT value FROM json_each(?))""",
        (key, s.group_json),
    ).first()
    if not row:
        raise Problem(404, "NOT_FOUND")
    return row.asset_group_id


@router.post("/independent-faults", dependencies=CREATE, status_code=201)
@requires(WRITE)
def fault(body: IndependentFault, request: Request) -> ReviewReceipt:
    def check(c, s):
        return component(c, s, body.component_id)

    def apply(c, actor):
        at = now(c)
        if body.occurred_at > at:
            raise Problem(
                422, "VALIDATION_FAILED", "The fault must have occurred by the current run time."
            )
        prior = c.exec_driver_sql(
            """SELECT id FROM pm_alert WHERE component_id=? AND visible_at<? AND first_identified_at<?
                 ORDER BY visible_at DESC,id LIMIT 1""",
            (body.component_id, body.occurred_at, body.occurred_at),
        ).scalar()
        key = str(uuid4())
        c.exec_driver_sql(
            "INSERT INTO pm_independent_fault VALUES(?,?,?,?,?,?,?)",
            (
                key,
                body.component_id,
                body.description.strip(),
                body.occurred_at,
                prior,
                actor.uid,
                at,
            ),
        )
        gid = c.exec_driver_sql(
            "SELECT asset_group_id FROM pm_asset a JOIN pm_component m ON a.id=m.asset_id WHERE m.id=?",
            (body.component_id,),
        ).scalar_one()
        history.record(
            c,
            actor,
            "fault.recorded",
            "independent_fault",
            key,
            group=gid,
            after={**body.model_dump(), "prior_alert_id": prior},
        )
        return ReviewReceipt(id=key, prior_alert_id=prior, recorded_at=iso(at)).model_dump()

    return transact(request, body.model_dump(), apply, created=True, preflight=check)


@router.post("/reviews/{id}/corrections", dependencies=CREATE, status_code=201)
@requires(WRITE)
def correct(id: str, body: ReviewCorrection, request: Request) -> ReviewReceipt:
    def check(c, s):
        r = c.exec_driver_sql(
            "SELECT component_id FROM pm_prediction_review WHERE id=?", (id,)
        ).first()
        if not r:
            raise Problem(404, "NOT_FOUND")
        component(c, s, r.component_id)

    def apply(c, actor):
        if c.exec_driver_sql(
            "SELECT 1 FROM pm_prediction_review WHERE supersedes_id=?", (id,)
        ).first():
            raise Problem(409, "VERSION_CONFLICT", "This review has already been corrected.")
        row = c.exec_driver_sql(
            """SELECT r.*,a.asset_group_id FROM pm_prediction_review r JOIN pm_component m
                ON m.id=r.component_id JOIN pm_asset a ON a.id=m.asset_id WHERE r.id=?""",
            (id,),
        ).first()
        at = now(c)
        key = str(uuid4())
        c.exec_driver_sql(
            "INSERT INTO pm_prediction_review VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                key,
                row.component_id,
                row.alert_id,
                row.forecast_id,
                row.job_completion_id,
                body.warning_result,
                row.crossing_observed_at,
                row.crossing_usage,
                row.forecast_result,
                at,
                actor.uid,
                id,
                body.reason.strip(),
            ),
        )
        history.record(
            c,
            actor,
            "review.corrected",
            "prediction_review",
            key,
            group=row.asset_group_id,
            before={"id": id, "warning_result": row.warning_result},
            after={"warning_result": body.warning_result},
            reason=body.reason.strip(),
        )
        return ReviewReceipt(id=key, supersedes_id=id, recorded_at=iso(at)).model_dump()

    return transact(request, body.model_dump(), apply, created=True, preflight=check)


@router.get("/reviews/missed")
@requires(READ)
def missed(request: Request) -> Cases:
    def read(c, u, s):
        components = [
            dict(row)
            for row in c.exec_driver_sql(
                """SELECT m.id,a.tag,m.name,a.asset_group_id FROM pm_component m
            JOIN pm_asset a ON a.id=m.asset_id WHERE a.in_scope AND a.asset_group_id IN (SELECT value FROM json_each(?))
            ORDER BY a.tag,m.name""",
                (s.group_json,),
            ).mappings()
        ]
        items = []
        for r in c.exec_driver_sql(
            """SELECT f.*,a.tag,m.name FROM pm_independent_fault f JOIN pm_component m ON m.id=f.component_id
           JOIN pm_asset a ON a.id=m.asset_id WHERE a.in_scope AND a.asset_group_id IN (SELECT value FROM json_each(?))
           ORDER BY f.occurred_at DESC,f.id""",
            (s.group_json,),
        ).mappings():
            items.append(
                {**r, "recorded_at": iso(r["recorded_at"]), "occurred_at": iso(r["occurred_at"])}
            )
        count = sum(not i["prior_alert_id"] for i in items)
        return Cases(
            items=items,
            components=components,
            eligible=count,
            excluded=len(items) - count,
            percentage=None,
            counts={"missed": count, "prior_warning": len(items) - count},
        )

    return _read(request, read)


def cases(c, s, life, filters):
    items = []
    keys = (
        ("before", "within", "after", "unverified")
        if life
        else ("confirmed", "different_or_absent", "awaiting")
    )
    counts = dict.fromkeys(keys, 0)
    for r in c.exec_driver_sql(
        """SELECT a.tag,a.asset_group_id,m.name,l.id,l.first_identified_at,l.visible_at,l.component_id,
      l.urgency_reasons_json,h.snapshot_json,r.id AS review_id,r.warning_result,r.forecast_result,r.crossing_usage,
      r.crossing_observed_at,k.finding,k.finding_detail,f.id AS fid,f.version_no AS forecast_version,f.method,f.issued_usage,f.issued_at,
      f.remaining_early,f.remaining_expected,f.remaining_late,f.uncertainty_json,f.model_result_id,oc.name AS context
      FROM pm_alert l JOIN pm_asset a ON a.id=l.asset_id JOIN pm_component m ON m.id=l.component_id AND m.asset_id=a.id
      LEFT JOIN pm_alert_history h ON h.rowid=(SELECT min(x.rowid) FROM pm_alert_history x WHERE x.alert_id=l.id)
      LEFT JOIN pm_prediction_review r ON r.rowid=(SELECT max(x.rowid) FROM pm_prediction_review x WHERE x.alert_id=l.id)
      LEFT JOIN pm_job_completion k ON k.id=r.job_completion_id
      LEFT JOIN pm_forecast f ON f.id=CASE WHEN r.id IS NULL THEN json_extract(h.snapshot_json,'$.forecast_id') ELSE r.forecast_id END
      LEFT JOIN pm_anomaly n ON n.id=l.anomaly_id LEFT JOIN pm_operating_condition oc ON oc.id=n.operating_condition_id
      WHERE a.in_scope AND a.asset_group_id IN (SELECT value FROM json_each(?)) ORDER BY l.visible_at DESC,l.id""",
        (s.group_json,),
    ):
        info = json.loads(r.snapshot_json or "{}").get("urgency_reasons") or json.loads(
            r.urgency_reasons_json
        )
        meta = json.loads(r.uncertainty_json or "{}")
        model = c.exec_driver_sql(
            """SELECT v.id,v.version_no,v.training_json FROM pm_model_result m JOIN pm_model_version v
              ON v.id=m.model_version_id WHERE m.id=?""",
            (r.model_result_id if life else info.get("model_result_id"),),
        ).first()
        training = json.loads(model.training_json) if model else {}
        methods = info.get("methods") or ["site"]
        origins = sorted(
            {
                "known"
                if x in ("known", "model", "classifier")
                and info.get("issue_group") != "unclassified"
                else "novelty"
                if x == "model"
                else "statistical"
                if x == "formula"
                else x
                for x in methods
            }
        )
        facets = {
            "method": r.method,
            "model_version": model.id if model else None,
            "cohort": str(
                training.get("cohort")
                or training.get("validation_cohort")
                or training.get("data_version")
                or training.get("report_sha256")
                or ""
            )
            or None,
            "calibration": (training.get("calibration") or {}).get("regressor_checksum")
            if model
            else None,
            "calibration_q": meta.get("q"),
        }
        if any(
            value and (value not in origins if key == "origin" else value != facets[key])
            for key, value in filters.items()
        ):
            continue
        warning = r.warning_result or "awaiting"
        result = r.forecast_result or "unverified"
        counts[result if life else warning] += 1
        prior = [
            dict(x, recorded_at=iso(x["recorded_at"]))
            for x in c.exec_driver_sql(
                """SELECT id,warning_result,
          correction_reason,recorded_at,recorded_by,supersedes_id FROM pm_prediction_review WHERE alert_id=? ORDER BY rowid""",
                (r.id,),
            ).mappings()
        ]
        items.append(
            dict(
                **facets,
                origins=origins,
                alert_id=r.id,
                asset_group_id=r.asset_group_id,
                review_id=r.review_id,
                tag=r.tag,
                component=r.name,
                component_id=r.component_id,
                issue_group=info.get("issue_group"),
                condition=r.context,
                identified_at=iso(r.first_identified_at),
                visible_at=iso(r.visible_at),
                version=model.version_no if model else None,
                issued_at=iso(r.issued_at) if r.issued_at is not None else None,
                warning_result=warning,
                forecast_result=result,
                finding=r.finding,
                finding_detail=r.finding_detail,
                forecast_id=r.fid,
                forecast_version=r.forecast_version,
                early=r.remaining_early,
                expected=r.remaining_expected,
                late=r.remaining_late,
                issued_usage=r.issued_usage,
                crossing_usage=r.crossing_usage,
                usage=(r.crossing_usage - r.issued_usage)
                if r.crossing_usage is not None and r.issued_usage is not None
                else None,
                crossing_observed_at=iso(r.crossing_observed_at)
                if r.crossing_observed_at is not None
                else None,
                history=prior,
            )
        )
    excluded = counts[keys[-1]]
    eligible = len(items) - excluded
    return Cases(
        items=items,
        counts=counts,
        eligible=eligible,
        excluded=excluded,
        percentage=100 * counts["within" if life else "confirmed"] / eligible if eligible else None,
    )


def endpoint(life):
    def get(
        request: Request,
        origin: Literal["statistical", "novelty", "known", "site"] | None = None,
        model_version: str | None = None,
        method: Literal["formula", "model"] | None = None,
        cohort: str | None = None,
        calibration: str | None = None,
    ) -> Cases:
        filters = {
            "origin": origin,
            "model_version": model_version,
            "method": method,
            "cohort": cohort,
            "calibration": calibration,
        }
        return _read(request, lambda c, u, s: cases(c, s, life, filters))

    get.__name__ = "review_forecasts" if life else "review_warnings"
    return get


router.get("/reviews/warnings")(requires(READ)(endpoint(False)))
router.get("/reviews/forecasts")(requires(READ)(endpoint(True)))
