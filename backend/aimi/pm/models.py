"""Global release metadata and separately group-scoped operational evidence."""

import json
from typing import Literal

from fastapi import Request
from pydantic import Field

from aimi.core import history
from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, Cursor, Limit, _read, requires
from aimi.core.wire import Input, Output, Page

from .demo_mode import DemoMode
from .equipment_api import routes, transact

router = routes("Model evidence")


class ModelVersion(Output):
    id: str | None
    profile_id: str
    code: str
    revision: int
    version: int | None
    status: Literal["pending", "registered", "active", "retired"]
    qualified: bool
    health: str
    bundle: str | None
    trained_at: str | None
    counts: dict
    metrics: dict
    formula: dict
    calibration: dict
    limits: dict
    failures: list[str]
    shared: dict
    thresholds: dict
    training: dict


class ModelPage(Page[ModelVersion]):
    active_digest: str


class Activate(Input):
    version_ids: list[str] = Field(min_length=1, max_length=20)
    reason: str = Field(max_length=1000)
    expected_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class Impact(Input):
    signal: str
    unit: str
    novelty: float | None
    score: float | None
    hours: float | None
    reason: str | None


class Decision(Output):
    id: str
    component_id: str
    assessed_at: str
    origin: str
    method: Literal["model", "formula"]
    reason: str | None
    model_version_id: str | None
    problem_class: str | None
    score: float | None
    novelty: float | None
    scores: dict
    decision: str
    issued_at: str | None
    issued_usage: float | None
    consumed: float | None
    hours: list[float] | None
    q: float | None
    formula: dict
    evidence_ids: list[int]
    inputs: dict
    explanation: dict
    impacts: list[Impact]
    demo_mode: DemoMode | None = None
    demo_mode_version: int | None = None


class DecisionPage(Page[Decision]):
    pass


def _decision(row):
    data = json.loads(row.explanation_json or "{}")
    inputs = json.loads(row.inputs_json)
    return Decision(
        id=row.id,
        component_id=row.component_id,
        assessed_at=iso(row.assessed_at),
        origin=data.get("origin", row.method),
        method=data.get("method", row.method),
        reason=row.backup_reason,
        model_version_id=row.model_version_id,
        problem_class=row.problem_class,
        score=row.score,
        novelty=data.get("novelty"),
        scores=data.get("scores", {}),
        decision=data.get("decision", "unknown"),
        issued_at=iso(data["issued_at"]) if data.get("issued_at") is not None else None,
        issued_usage=data.get("issued_usage"),
        consumed=data.get("consumed"),
        hours=data.get("hours"),
        q=data.get("q"),
        formula=json.loads(row.formula_json),
        evidence_ids=inputs.get("evidence_ids", []),
        inputs=inputs,
        explanation=data,
        impacts=data.get("impacts", []),
        demo_mode=data.get("demo_mode"),
        demo_mode_version=data.get("demo_mode_version"),
    )


@router.get("/components/{cid}/model-results")
@requires("pm.asset.read")
def decisions(cid: str, request: Request, limit: Limit = 50, cursor: Cursor = None) -> DecisionPage:
    def select(c, user, scope):
        if not c.exec_driver_sql(
            """SELECT 1 FROM pm_component m JOIN pm_asset a ON a.id=m.asset_id
          WHERE m.id=? AND a.asset_group_id IN (SELECT value FROM json_each(?))""",
            (cid, scope.group_json),
        ).first():
            raise Problem(404, "NOT_FOUND")
        total = c.exec_driver_sql(
            "SELECT count(*) FROM pm_model_result WHERE component_id=?", (cid,)
        ).scalar()
        rows = c.exec_driver_sql(
            """SELECT * FROM pm_model_result WHERE component_id=?
            AND (? IS NULL OR (assessed_at,rowid)<(SELECT assessed_at,rowid FROM pm_model_result
                WHERE component_id=? AND id=?)) ORDER BY assessed_at DESC,rowid DESC LIMIT ?""",
            (cid, cursor, cid, cursor, limit + 1),
        ).all()
        return DecisionPage(
            items=[_decision(r) for r in rows[:limit]],
            total=total,
            next_cursor=rows[limit - 1].id if len(rows) > limit else None,
        )

    return _read(request, select)


@router.get("/models")
@requires("pm.model.read")
def versions(request: Request, limit: Limit = 50, cursor: Cursor = None) -> ModelPage:
    from .registry import page

    return _read(request, lambda c, *_: page(c, limit, cursor))


@router.get("/models/{id}")
@requires("pm.model.read")
def detail(id: str, request: Request) -> ModelVersion:
    from .registry import get

    return _read(request, lambda c, *_: get(c, id))


@router.post("/models/{id}/activate", dependencies=CREATE)
@requires("pm.model.activate")
def activate(id: str, body: Activate, request: Request) -> ModelPage:
    from .registry import prepare, switch

    history.required_reason(body.reason)
    release = _read(request, lambda c, *_: prepare(c, id, body))
    return transact(
        request, body.model_dump(), lambda c, actor: switch(c, actor, id, body, release)
    )
