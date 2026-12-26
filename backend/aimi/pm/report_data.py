"""Scope-first, as-of report sources. All providers use the caller's read transaction."""

import hashlib
import json
from collections import Counter, defaultdict
from functools import cached_property
from typing import TYPE_CHECKING, Literal, TypedDict

from sqlalchemy import Connection

from aimi.core.clock import iso, now_ms, parse_instant

from . import anomalies, assessment, capacity, condition, recommendations

if TYPE_CHECKING:
    from .reports import ReportRequest

LABEL = "SYNTHETIC DATA · DEMONSTRATION"


class Detail(TypedDict):
    row_id: str
    event_time: str
    basis: Literal["Observed", "Forecast", "Estimate", "Assumption"]
    unit: str
    missing_reason: str | None


class Health(Detail):
    assessment_id: str | None
    condition: str
    driver: bool
    freshness: list[dict]


class Reading(Detail):
    signal: str
    observed_at: str
    received_at: str | None
    value: float | None
    usage_reading: float | None


class Warning(Detail):
    anomaly_id: str
    onset: str
    detected_at: str
    change: str
    detection_origin: str
    signal_ids: list[str]


class Forecast(Detail):
    version_no: int
    forecast_method: str
    assumptions: dict | list | None
    uncertainty: dict


class Recommendation(Detail):
    decisions: list[dict]
    options: list[dict]


class Profile(Detail):
    profile: str
    revision: int
    model_version: int | None
    qualified: bool | None
    metrics: dict | None
    formula: dict | None
    calibration: dict | None
    gates: dict | None


class Decision(Detail):
    actor_id: str | None
    action: str
    real_time: str
    reason: str | None


class Snapshot(TypedDict):
    meta: dict
    rows: list[Detail]
    totals: dict


def timestamp(value):
    return iso(value) if value is not None else None


def detail(key, at, unit, *, basis="Observed", missing=None, **fields):
    return dict(
        row_id=str(key),
        event_time=iso(at),
        basis=basis,
        unit=unit,
        missing_reason=missing,
        **fields,
    )


class Sources:
    """Bind source IDs to the requested groups before looking up any detail."""

    def __init__(self, c: Connection, request: ReportRequest):
        self.c = c
        self.at = request.as_of
        self.period = request.from_at, request.to_at
        self.groups = json.dumps(request.scope_ids)
        self.totals = {}

    @cached_property
    def parents(self):
        rows = capacity.parents(
            self.c, self.at, "a.asset_group_id IN (SELECT value FROM json_each(?))", (self.groups,)
        )
        return {a["id"]: a for a in rows}

    @cached_property
    def assets(self):
        return json.dumps(list(self.parents))

    @cached_property
    def components(self):
        return {
            r.id: r
            for r in self.c.exec_driver_sql(
                f"""
           SELECT m.id,m.asset_id,m.name,m.is_required,t.code,d.revision,a.usage_unit
           FROM pm_component m JOIN pm_component_type t ON m.component_type_id=t.id
           JOIN pm_asset a ON a.id=m.asset_id {condition.PROFILE_JOIN}
           WHERE m.asset_id IN (SELECT value FROM json_each(?))
           AND (m.installed_at IS NULL OR m.installed_at<=?) ORDER BY m.id""",
                (self.assets, self.at),
            )
        }

    @cached_property
    def members(self):
        return json.dumps(list(self.components))

    @cached_property
    def assessments(self):
        index = {}
        grouped = defaultdict(list)
        for row in self.c.exec_driver_sql(
            """
           SELECT b.* FROM pm_assessment b WHERE b.component_id IN (SELECT value FROM json_each(?))
           AND b.id=(SELECT id FROM pm_assessment WHERE component_id=b.component_id AND assessed_at<=?
            ORDER BY assessed_at DESC,rowid DESC LIMIT 1)""",
            (self.members, self.at),
        ):
            state = json.loads(row.signals_json)
            index[row.component_id] = (
                row,
                state if isinstance(state, dict) else {"signals": state},
            )
        for key, m in self.components.items():
            row, state = index.get(key, (None, {}))
            grouped[m.asset_id].append(
                assessment.Component(
                    key,
                    bool(m.is_required),
                    row.condition if row else "unassessed",
                    bool(row.is_incomplete) if row else True,
                    state.get("deviation", 0.0),
                )
            )
        for aid, parent in self.parents.items():
            parts = grouped[aid]
            level, incomplete, driver = assessment.asset_condition(parts)
            parent.update(
                condition=level,
                incomplete=incomplete,
                driver=driver,
                assessed_at=max(
                    (index[m.id][0].assessed_at for m in parts if m.id in index), default=None
                ),
            )
        return index

    def parent(self, key):
        a = self.parents[key]
        return {
            "asset_id": key,
            "parent_tag": a["tag"],
            "group_id": a["asset_group_id"],
            "time_zone": a["timezone"],
        }

    def component(self, key):
        m = self.components[key]
        return {
            **self.parent(m.asset_id),
            "component_id": key,
            "component": m.name,
            "profile": m.code,
            "revision": m.revision,
        }

    def context(self, key, at=None):
        if at is None:
            _, state = self.assessments.get(key, (None, {}))
        else:
            raw = self.c.exec_driver_sql(
                """SELECT signals_json FROM pm_assessment
               WHERE component_id=? AND assessed_at<=? ORDER BY assessed_at DESC,rowid DESC LIMIT 1""",
                (key, at),
            ).scalar()
            state = json.loads(raw or "{}")
        if not isinstance(state, dict):
            state = {"signals": state}
        return {
            "context": {
                s.get("code") or s.get("id"): s.get("context") for s in state.get("signals", [])
            },
            "service_epoch": state.get("epoch"),
        }

    def health(self) -> list[Health]:
        states = self.assessments
        rows = []
        for key, part in self.components.items():
            a = self.parents[part.asset_id]
            row, state = states.get(key, (None, {}))
            evidence = [
                {
                    **s,
                    "observed_at": timestamp(s.get("observed_at")),
                    "received_at": timestamp(s.get("received_at")),
                }
                for s in state.get("signals", [])
            ]
            rows.append(
                detail(
                    key,
                    row.assessed_at if row else self.at,
                    "condition",
                    **self.component(key),
                    parent_condition=a["condition"],
                    driver=a["driver"] == key,
                    parent_incomplete=a["incomplete"],
                    assessment_id=row.id if row else None,
                    condition=row.condition if row else "unassessed",
                    assessment_basis=row.basis if row else None,
                    evidence_at=timestamp(state.get("evidence_at")),
                    service_epoch=state.get("epoch"),
                    availability=a["availability"],
                    availability_at=timestamp(a["availability_observed_at"]),
                    incomplete=bool(row.is_incomplete) if row else True,
                    freshness=evidence,
                    missing=None if row else "No assessment",
                )
            )
        for aid in set(self.parents) - {p.asset_id for p in self.components.values()}:
            rows.append(
                detail(
                    aid,
                    self.at,
                    "condition",
                    **self.parent(aid),
                    parent_condition="unassessed",
                    condition="unassessed",
                    driver=False,
                    assessment_id=None,
                    freshness=[],
                    missing="No installed components",
                )
            )
        self.totals["conditions"] = dict(Counter(a["condition"] for a in self.parents.values()))
        return rows

    def sensors(self) -> list[Reading]:
        rows = []
        corrected = {
            r[0]
            for r in self.c.exec_driver_sql(
                """SELECT CAST(object_id AS INTEGER)
           FROM core_audit_event WHERE action='site.reading' AND object_type='observation'
           AND asset_group_id IN (SELECT value FROM json_each(?))
           GROUP BY object_id HAVING count(*)>1""",
                (self.groups,),
            )
        }
        signals = {
            r.id: r
            for r in self.c.exec_driver_sql(
                """
            SELECT s.id,s.component_id,t.code,t.unit FROM pm_component_signal s
            JOIN pm_signal_type t ON t.id=s.signal_type_id WHERE s.component_id IN
            (SELECT value FROM json_each(?))""",
                (self.members,),
            )
        }
        seen = set()
        for o in self.c.exec_driver_sql(
            """SELECT o.* FROM pm_observation o
           WHERE o.component_signal_id IN (SELECT value FROM json_each(?))
           AND o.observed_at BETWEEN ? AND ? AND o.received_at<=?""",
            (json.dumps(list(signals)), *self.period, self.at),
        ).mappings():
            if o["import_batch_id"] and o["id"] in corrected:
                from .continuity import as_of_reading

                o = as_of_reading(self.c, o, self.at)
            if o is None or o["received_at"] > self.at:
                continue
            sid = o["component_signal_id"]
            s = signals[sid]
            context = json.loads(o["context_json"] or "{}")
            seen.add((sid, o["observed_at"]))
            rows.append(
                detail(
                    o["id"],
                    o["observed_at"],
                    s.unit,
                    **self.component(s.component_id),
                    signal=s.code,
                    signal_id=sid,
                    value=o["value"],
                    observed_at=iso(o["observed_at"]),
                    received_at=iso(o["received_at"]),
                    usage_reading=o["usage_reading"],
                    usage_unit=self.components[s.component_id].usage_unit,
                    context=context,
                    service_epoch=context.get("epoch"),
                    batch_id=o["import_batch_id"],
                )
            )
        self.totals["observations"] = len(rows)
        for (raw,) in self.c.exec_driver_sql(
            """SELECT payload_json FROM demo_batch WHERE state='committed'
            AND missing>0 AND end_at<=? AND end_at>=? AND start_at<=?""",
            (self.at, *self.period),
        ):
            for gap in json.loads(raw).get("gaps", []):
                sid = gap["component_signal_id"]
                t = parse_instant(gap["observed_at"])
                if (
                    sid in signals
                    and self.period[0] <= t <= self.period[1]
                    and (sid, t) not in seen
                ):
                    s = signals[sid]
                    seen.add((sid, t))
                    rows.append(
                        detail(
                            f"gap-{sid}-{t}",
                            t,
                            s.unit,
                            **self.component(s.component_id),
                            signal=s.code,
                            signal_id=sid,
                            observed_at=iso(t),
                            received_at=None,
                            value=None,
                            usage_reading=None,
                            missing="Missing observation",
                        )
                    )
        self.totals["gaps"] = len(rows) - self.totals["observations"]
        return rows

    def model_result(self, rid):
        row = (
            self.c.exec_driver_sql(
                """SELECT model_version_id,backup_reason,score,inputs_json,explanation_json,formula_json
            FROM pm_model_result WHERE id=? AND assessed_at<=?
            AND component_id IN (SELECT value FROM json_each(?))""",
                (rid, self.at, self.members),
            ).first()
            if rid
            else None
        )
        return {
            "model_result_id": rid,
            "model_version_id": row.model_version_id if row else None,
            "fallback_cause": row.backup_reason if row else None,
            "score": row.score if row else None,
            "inputs": json.loads(row.inputs_json or "null") if row else None,
            "explanation": json.loads(row.explanation_json or "null") if row else None,
            "formula": json.loads(row.formula_json or "null") if row else None,
        }

    def anomalies(self) -> list[Warning]:
        rows = []
        for n in self.c.exec_driver_sql(
            """SELECT n.*,m.asset_id FROM pm_anomaly n JOIN pm_component m
             ON m.id=n.component_id WHERE n.component_id IN (SELECT value FROM json_each(?))
             AND n.detected_at<=?""",
            (self.members, self.period[1]),
        ):
            history = anomalies.view(self.c, n)["history"]
            for event in history:
                t = parse_instant(event["occurred_at"])
                if self.period[0] <= t <= self.period[1]:
                    context = self.context(n.component_id, t)
                    context["service_epoch"] = event.get("epoch", context["service_epoch"])
                    rows.append(
                        detail(
                            event["id"],
                            t,
                            "deviation",
                            **self.component(n.component_id),
                            **context,
                            anomaly_id=n.id,
                            issue_group=n.issue_group,
                            onset=iso(n.change_began_at),
                            detected_at=iso(n.detected_at),
                            first_origin=history[0]["method"],
                            detection_origin=event["method"],
                            change=event["change"],
                            signal_ids=event["signal_ids"],
                            severity=event["severity"],
                            deviation=event.get("deviation"),
                            **self.model_result(event.get("model_result_id")),
                        )
                    )
        self.totals["events"] = dict(Counter(r["change"] for r in rows))
        return rows

    def rul(self) -> list[Forecast]:
        rows = []
        for f in self.c.exec_driver_sql(
            """SELECT * FROM pm_forecast WHERE component_id IN
                    (SELECT value FROM json_each(?)) AND issued_at BETWEEN ? AND ?""",
            (self.members, *self.period),
        ):
            rows.append(
                detail(
                    f.id,
                    f.issued_at,
                    self.components[f.component_id].usage_unit,
                    basis="Forecast",
                    missing=f.unavailable_reason,
                    **self.component(f.component_id),
                    **self.context(f.component_id, f.issued_at),
                    version_no=f.version_no,
                    status=f.status,
                    forecast_method=f.method,
                    threshold_id=f.threshold_id,
                    issued_usage=f.issued_usage,
                    remaining_early=f.remaining_early,
                    remaining_expected=f.remaining_expected,
                    remaining_late=f.remaining_late,
                    early_date=f.early_date,
                    expected_date=f.expected_date,
                    late_date=f.late_date,
                    act_by_date=f.act_by_date,
                    change_cause=f.change_cause,
                    next_review=f.next_review_action,
                    assumptions=json.loads(f.usage_assumption_json or "null"),
                    uncertainty=json.loads(f.uncertainty_json or "null"),
                    **self.model_result(f.model_result_id),
                )
            )
        return rows

    def recommendations(self) -> list[Recommendation]:
        rows = []
        for row in self.c.exec_driver_sql(
            """SELECT r.*,a.component_id,NULL AS decision_id
            FROM pm_recommendation r JOIN pm_alert a ON a.id=r.alert_id WHERE
            a.component_id IN (SELECT value FROM json_each(?)) AND r.created_at BETWEEN ? AND ?""",
            (self.members, *self.period),
        ):
            decisions = [
                {
                    "id": d.id,
                    "option": d.action_option_id,
                    "override": bool(d.is_override),
                    "decided_by": d.decided_by,
                    "decided_at": iso(d.decided_at),
                    "reason": d.reason,
                    "snapshot": json.loads(d.snapshot_json),
                }
                for d in self.c.exec_driver_sql(
                    """SELECT * FROM pm_action_decision WHERE
                           recommendation_id=? AND decided_at<=? ORDER BY decided_at,rowid""",
                    (row.id, self.at),
                )
            ]
            data = recommendations._view(row)
            data["decision_id"] = decisions[-1]["id"] if decisions else None
            rows.append(
                detail(
                    row.id,
                    row.created_at,
                    "action",
                    **self.component(row.component_id),
                    **self.context(row.component_id, row.created_at),
                    **data,
                    decisions=decisions,
                )
            )
        return rows

    def history(self) -> list[Decision]:
        rows = []
        for r in self.c.exec_driver_sql(
            """SELECT * FROM core_audit_event WHERE
             asset_group_id IN (SELECT value FROM json_each(?)) AND synthetic_at BETWEEN ? AND ?""",
            (self.groups, *self.period),
        ):
            rows.append(
                detail(
                    r.seq,
                    r.synthetic_at,
                    "event",
                    group_id=r.asset_group_id,
                    action=r.action,
                    object_type=r.object_type,
                    object_id=r.object_id,
                    actor_id=r.actor_user_id,
                    reason=r.reason,
                    real_time=iso(r.occurred_at),
                    before=json.loads(r.previous_json or "null"),
                    after=json.loads(r.new_json or "null"),
                )
            )
        return rows

    def model(self) -> list[Profile]:
        from aimi.ml import artifacts

        from .registry import _BASE, home

        rows = []
        seen = set()
        stress = {}
        for v in self.c.exec_driver_sql(
            _BASE + " ORDER BY t.code,p.revision DESC,v.version_no DESC"
        ):
            if v.code in seen:
                continue
            seen.add(v.code)
            # Registration is on the real clock. Do not compare trained_at to the synthetic clock.
            info = json.loads(v.training_json or "{}")
            bundle = info.get("candidate_digest")
            pin = info.get("report_sha256")
            # Only the sealed evaluation has the held-out stress cohort. Never
            # unpickle an estimator or merge its scores into the release gates.
            if bundle and pin and pin not in stress:
                stress[pin] = {}
                try:
                    root = artifacts.folder(home(self.c), bundle)
                    raw = artifacts._file(root, "report.json").read_bytes()
                    if hashlib.sha256(raw).hexdigest() == pin:
                        stress[pin] = json.loads(raw).get("stress", {}).get("profiles", {})
                except ValueError, OSError:
                    pass
            train = info.get("training", {})
            outcome = info.get("outcome", {})
            rows.append(
                detail(
                    v.code,
                    self.at,
                    "profiles",
                    profile=v.code,
                    revision=v.revision,
                    model_version=v.version_no,
                    model_version_id=v.id,
                    trained_real_time=timestamp(v.trained_at),
                    status=v.status or "pending",
                    qualification=outcome.get("status"),
                    qualified=bool(v.targets_met) if v.id else None,
                    missing=None if v.id else "No registered evaluation",
                    dataset_sha256=v.data_sha256,
                    report_sha256=info.get("report_sha256"),
                    split_counts=train.get("split_counts"),
                    eligible_counts=train.get("eligible_counts"),
                    metrics=json.loads(v.model_accuracy_json or "null"),
                    formula=json.loads(v.formula_accuracy_json or "null"),
                    calibration=info.get("calibration"),
                    shared=info.get("shared"),
                    gates=outcome.get("gates"),
                    exclusions={k: outcome.get(k) for k in ("abstentions", "censored", "unknown")},
                    reasons=outcome.get("reasons"),
                    policy=info.get("policy"),
                    evaluation={
                        k: value
                        for k, value in outcome.items()
                        if k not in ("by_driver", "by_duration", "gates", "reasons")
                    },
                    by_driver=outcome.get("by_driver"),
                    by_duration=outcome.get("by_duration"),
                    stress=stress.get(pin, {}).get(v.code),
                )
            )
        self.totals.update(
            registered=sum(bool(r["model_version"]) for r in rows),
            qualified=sum(r["qualified"] is True for r in rows),
        )
        return rows


def snapshot(c: Connection, run: str, body: ReportRequest) -> Snapshot:
    from .report_work import Work

    provider = Work(c, body)
    # kind is constrained to the closed ReportRequest literal set.
    rows = getattr(provider, body.kind)()
    rows.sort(key=lambda row: (row["event_time"], row["row_id"]))
    metadata = {
        "label": LABEL,
        "snapshot_version": 1,
        "run_id": run,
        "kind": body.kind,
        "scope_ids": body.scope_ids,
        "from_at": iso(body.from_at),
        "to_at": iso(body.to_at),
        "as_of": iso(body.as_of),
        "generated_at": iso(now_ms()),
        "clock": "UTC · synthetic, except real and generated times",
        "basis_key": "recorded = Observed, projected = Forecast, assumed = Assumption, estimated = Estimate",
    }
    totals = {"count": len(rows), **provider.totals}
    if body.kind != "model":
        totals["scope_assets"] = len(provider.parents)
    return {"meta": metadata, "rows": rows, "totals": totals}
