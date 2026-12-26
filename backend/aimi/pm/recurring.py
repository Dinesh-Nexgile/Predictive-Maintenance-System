"""PM-F11. Compare like-for-like evidence, then preserve the decision set."""

import json
from collections import defaultdict
from datetime import date
from typing import Annotated
from uuid import uuid4

from fastapi import Request
from pydantic import Field

from aimi.core import commands, history, permissions
from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, EDIT, _read, requires
from aimi.core.wire import Input, LocalDate, Output

from . import alerts, calendar, readiness
from .catalogue import digest
from .equipment_api import now, routes, transact

router = routes("Recurring issues")
WRITE = "pm.finding.manage"
READ = "pm.asset.read"
Key = Annotated[str, Field(min_length=1, max_length=100, pattern=r"\S")]


class GroupInput(Input):
    name: Key
    component_type_id: Key
    group_ids: list[Key] = Field(min_length=1, max_length=100)
    operating_condition_id: Key | None = None
    parts_batch: Key | None = None
    from_date: LocalDate
    to_date: LocalDate


class GroupList(Output):
    items: list[dict]
    types: list[dict]
    groups: list[dict]
    conditions: list[dict]


class SavePattern(Input):
    comparison_group_id: Key
    signature: Key
    evidence_digest: Key


class FollowUp(Input):
    action: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    owner_user_id: Key
    due_date: LocalDate


class Analysis(Output):
    group: dict
    total: int
    assessed: int
    unassessed: int
    patterns: list[dict]
    assets: list[dict]
    evidence_digest: str
    as_of: str


class FindingView(Output):
    id: str
    status: str
    group: dict
    pattern: dict
    assets: list[dict]
    owners: list[dict]
    follow_ups: list[dict]
    created_at: str
    version: int
    outdated: bool


class FindingList(Output):
    items: list[dict]


def rows(c, sql, *args):
    return [dict(r) for r in c.exec_driver_sql(sql, args).mappings()]


def hidden():
    raise Problem(404, "NOT_FOUND")


def group(c, scope, key):
    # The V3 schema has no scope column on a comparison. Each scope member
    # gets an immutable projection at creation, also used to authorize reads.
    groups = list(
        c.exec_driver_sql(
            """SELECT DISTINCT asset_group_id FROM core_audit_event
        WHERE action='comparison.created' AND object_type='comparison_group'
        AND object_id=? ORDER BY asset_group_id""",
            (key,),
        ).scalars()
    )
    if not groups or not scope.groups.issuperset(groups):
        hidden()
    entry = rows(c, "SELECT * FROM pm_comparison_group WHERE id=?", key)
    if not entry:
        hidden()
    return {**entry[0], "group_ids": groups}


def catalog(c, scope):
    allowed = scope.group_json
    types = rows(
        c,
        """SELECT DISTINCT t.id,t.code,t.name,a.asset_group_id FROM pm_component_type t
        JOIN pm_component m ON t.id=m.component_type_id JOIN pm_asset a ON a.id=m.asset_id
        WHERE a.in_scope AND a.asset_group_id IN (SELECT value FROM json_each(?)) ORDER BY t.code,a.asset_group_id""",
        allowed,
    )
    groups = rows(
        c,
        "SELECT id,code,name FROM pm_asset_group WHERE id IN (SELECT value FROM json_each(?)) ORDER BY name",
        allowed,
    )
    conditions = rows(c, "SELECT id,code,name FROM pm_operating_condition ORDER BY priority")
    items = []
    for key in c.exec_driver_sql(
        """SELECT g.id FROM pm_comparison_group g JOIN core_audit_event e ON e.object_id=g.id
       AND e.object_type='comparison_group' AND e.action='comparison.created'
       GROUP BY g.id HAVING min(e.asset_group_id IN (SELECT value FROM json_each(?)))=1 ORDER BY max(e.seq) DESC""",
        (allowed,),
    ).scalars():
        items.append(group(c, scope, key))
    return GroupList(items=items, types=types, groups=groups, conditions=conditions)


@router.get("/comparison-groups")
@requires(READ)
def groups(request: Request) -> GroupList:
    return _read(request, lambda c, u, s: catalog(c, s))


@router.post("/comparison-groups", dependencies=CREATE, status_code=201)
@requires(WRITE)
def define(body: GroupInput, request: Request) -> GroupList:
    def check(c, s):
        if not set(body.group_ids) <= s.groups:
            hidden()
        if (
            len(set(body.group_ids)) != len(body.group_ids)
            or body.from_date > body.to_date
            or body.from_date == "0001-01-01"
            or body.to_date == "9999-12-31"
        ):
            raise Problem(422, "VALIDATION_FAILED", "Choose distinct groups and an ordered period.")
        if (
            body.operating_condition_id
            and not c.exec_driver_sql(
                "SELECT id FROM pm_operating_condition WHERE id=?", (body.operating_condition_id,)
            ).first()
        ):
            hidden()
        if not c.exec_driver_sql(
            """SELECT 1 FROM pm_component m JOIN pm_asset a ON a.id=m.asset_id
                 WHERE a.in_scope AND m.component_type_id=? AND a.asset_group_id IN (SELECT value FROM json_each(?))""",
            (body.component_type_id, json.dumps(body.group_ids)),
        ).first():
            hidden()

    def apply(c, actor):
        key = str(uuid4())
        c.exec_driver_sql(
            """INSERT INTO pm_comparison_group VALUES (?,?,?,?,?,?,?,?)""",
            (
                key,
                body.name.strip(),
                body.component_type_id,
                body.operating_condition_id,
                body.parts_batch,
                body.from_date,
                body.to_date,
                actor.uid,
            ),
        )
        for gid in body.group_ids:
            history.record(
                c,
                actor,
                "comparison.created",
                "comparison_group",
                key,
                group=gid,
                after=body.model_dump(exclude={"group_ids"}),
            )
        # Return just the new object to avoid caching other groups on command replay.
        return GroupList(
            items=[group(c, permissions.require(c, actor.uid, WRITE), key)],
            types=[],
            groups=[],
            conditions=[],
        ).model_dump()

    return transact(request, body.model_dump(), apply, created=True, preflight=check)


def analyze(c, definition):
    at = now(c)
    members = rows(
        c,
        """SELECT a.id AS asset_id,a.tag,a.asset_group_id,m.id AS component_id,m.name,s.timezone
      FROM pm_component m JOIN pm_asset a ON a.id=m.asset_id JOIN pm_site s ON s.id=a.site_id
      WHERE a.in_scope=1 AND a.asset_group_id IN (SELECT value FROM json_each(?))
      AND m.component_type_id=? AND (? IS NULL OR m.parts_batch=?) ORDER BY a.tag,m.id""",
        json.dumps(definition["group_ids"]),
        definition["component_type_id"],
        definition["parts_batch"],
        definition["parts_batch"],
    )
    context = definition["operating_condition_id"]
    by_asset = {}
    matched = defaultdict(dict)
    for m in members:
        aid = m["asset_id"]
        cid = m["component_id"]
        parent = by_asset.setdefault(
            aid, {"asset_id": aid, "tag": m["tag"], "assessed": False, "evidence": []}
        )
        start = readiness.midnight(date.fromisoformat(definition["from_date"]), m["timezone"])
        end = min(
            at + 1, readiness.limits(date.fromisoformat(definition["to_date"]), m["timezone"])[1]
        )
        if end <= start:
            continue
        # Never join persistence samples across service epochs or contexts.
        series = defaultdict(list)
        for r in c.exec_driver_sql(
            """SELECT o.id,o.component_signal_id AS sid,t.code,o.observed_at,o.value,
             o.operating_condition_id AS oid,coalesce(json_extract(o.context_json,'$.epoch'),1) AS epoch,
             p.expected_low AS low,p.expected_high AS high
             FROM pm_component_signal s JOIN pm_signal_type t ON t.id=s.signal_type_id
             JOIN pm_observation o ON o.component_signal_id=s.id
             JOIN pm_expected_profile p ON p.component_type_id=? AND p.signal_type_id=s.signal_type_id
             AND p.operating_condition_id=o.operating_condition_id AND p.version_no=(SELECT max(q.version_no)
               FROM pm_expected_profile q WHERE q.component_type_id=p.component_type_id
               AND q.signal_type_id=p.signal_type_id AND q.operating_condition_id=p.operating_condition_id)
             WHERE s.component_id=? AND o.observed_at>=? AND o.observed_at<? AND o.received_at<=?
             AND json_extract(o.context_json,'$.state')='steady' AND (? IS NULL OR o.operating_condition_id=?)
             ORDER BY o.observed_at,o.id""",
            (definition["component_type_id"], cid, start, end, at, context, context),
        ):
            series[r.sid, r.oid, r.epoch].append(r)
        eligible = {k: v for k, v in series.items() if len(v) >= 5}
        if not eligible:
            continue
        parent["assessed"] = True
        for samples in eligible.values():
            parent["evidence"].append(
                {
                    "component_id": cid,
                    "signal": samples[0].code,
                    "context": samples[0].oid,
                    "epoch": samples[0].epoch,
                    "observations": [x.id for x in samples[-5:]],
                }
            )
        for n in c.exec_driver_sql(
            """SELECT * FROM pm_anomaly WHERE component_id=? AND detected_at<=?
                     AND (? IS NULL OR operating_condition_id=?) ORDER BY detected_at,id""",
            (cid, at, context, context),
        ):
            info = json.loads(n.signals_json)
            if isinstance(info, list):
                info = {"signal_ids": info}
            seen = info.get("observed_at") or n.detected_at
            if not start <= seen < end:
                continue
            signals = []
            for sid in sorted(set(info.get("signal_ids", []))):
                candidates = [
                    r
                    for (signal, oid, epoch), values in eligible.items()
                    if signal == sid
                    and oid == n.operating_condition_id
                    and epoch == info.get("epoch", 1)
                    for r in values
                    if r.observed_at <= seen
                ]
                if not candidates:
                    break
                tail = candidates[-5:]
                deviating = [x for x in tail if x.value < x.low or x.value > x.high]
                if not deviating:
                    break
                latest = deviating[-1]
                signals.append(
                    {
                        "code": latest.code,
                        "direction": "above" if latest.value > latest.high else "below",
                        "observations": [x.id for x in tail],
                    }
                )
            else:
                if not signals:
                    continue
                pairs = tuple(sorted((s["code"], s["direction"]) for s in signals))
                matched[n.issue_group, pairs][aid] = {
                    "asset_id": aid,
                    "component_id": cid,
                    "anomaly_id": n.id,
                    "observed_at": iso(seen),
                    "signals": signals,
                }
    patterns = []
    for (issue, pairs), assets in sorted(matched.items()):
        if len(assets) < 2:
            continue
        patterns.append(
            {
                "signature": digest([issue, pairs]),
                "issue_group": issue,
                "directions": list(map(list, pairs)),
                "affected": len(assets),
                "matches": list(assets.values()),
            }
        )
    population = list(by_asset.values())
    assessed = sum(a["assessed"] for a in population)
    return Analysis(
        group=definition,
        assets=population,
        total=len(population),
        assessed=assessed,
        unassessed=len(population) - assessed,
        patterns=patterns,
        as_of=iso(at),
        evidence_digest=digest([population, patterns]),
    )


@router.get("/comparison-groups/{id}/patterns")
@requires(READ)
def patterns(id: str, request: Request) -> Analysis:
    return _read(request, lambda c, u, s: analyze(c, group(c, s, id)))


def lookup(c, scope, key):
    row = c.exec_driver_sql("SELECT * FROM pm_shared_finding WHERE id=?", (key,)).first()
    if not row:
        hidden()
    definition = group(c, scope, row.comparison_group_id)
    if c.exec_driver_sql(
        """SELECT 1 FROM pm_shared_finding_asset x JOIN pm_asset a ON a.id=x.asset_id
      WHERE x.shared_finding_id=? AND a.asset_group_id NOT IN (SELECT value FROM json_each(?))""",
        (key, scope.group_json),
    ).first():
        hidden()
    return row, definition


def saved(c, scope, key):
    row, definition = lookup(c, scope, key)
    pattern = json.loads(row.pattern_json)
    members = [
        {**json.loads(a.evidence_json), "result": a.result}
        for a in c.exec_driver_sql(
            "SELECT * FROM pm_shared_finding_asset WHERE shared_finding_id=? ORDER BY asset_id",
            (key,),
        )
    ]
    owners = None
    for gid in definition["group_ids"]:
        allowed = {p["id"]: p for p in alerts.people(c, gid)}
        owners = allowed if owners is None else {k: v for k, v in owners.items() if k in allowed}
    actions = rows(
        c, "SELECT * FROM pm_group_followup WHERE shared_finding_id=? ORDER BY created_at,id", key
    )
    for action in actions:
        action["created_at"] = iso(action["created_at"])
    return FindingView(
        id=key,
        status="To be checked",
        pattern=pattern,
        group=definition,
        assets=members,
        owners=list(owners.values()),
        follow_ups=actions,
        version=row.version,
        created_at=iso(row.created_at),
        outdated=analyze(c, definition).evidence_digest != pattern["evidence_digest"],
    )


@router.get("/shared-findings")
@requires(READ)
def findings(request: Request) -> FindingList:
    def read(c, _, s):
        visible = {g["id"] for g in catalog(c, s).items}
        items = []
        for r in c.exec_driver_sql("SELECT * FROM pm_shared_finding ORDER BY created_at DESC,id"):
            if r.comparison_group_id in visible:
                try:
                    lookup(c, s, r.id)
                except Problem:
                    continue
                data = json.loads(r.pattern_json)
                items.append(
                    {
                        "id": r.id,
                        "name": data["name"],
                        "status": "To be checked",
                        "affected": data["affected"],
                        "assessed": data["assessed"],
                        "created_at": iso(r.created_at),
                    }
                )
        return FindingList(items=items)

    return _read(request, read)


@router.post("/shared-findings", dependencies=CREATE, status_code=201)
@requires(WRITE)
def save(body: SavePattern, request: Request) -> FindingView:
    def check(c, s):
        group(c, s, body.comparison_group_id)

    def apply(c, actor):
        scope = permissions.require(c, actor.uid, WRITE)
        definition = group(c, scope, body.comparison_group_id)
        analysis = analyze(c, definition)
        pattern = next((p for p in analysis.patterns if p["signature"] == body.signature), None)
        if not pattern or analysis.evidence_digest != body.evidence_digest:
            raise Problem(
                409, "VERSION_CONFLICT", "The population changed. Review the current evidence."
            )
        if c.exec_driver_sql(
            """SELECT 1 FROM pm_shared_finding WHERE comparison_group_id=?
           AND json_extract(pattern_json,'$.signature')=? AND json_extract(pattern_json,'$.evidence_digest')=?""",
            (body.comparison_group_id, body.signature, body.evidence_digest),
        ).first():
            raise Problem(409, "VERSION_CONFLICT", "This evidence has already been saved.")
        key = str(uuid4())
        snapshot = {
            **pattern,
            "evidence_digest": body.evidence_digest,
            "name": definition["name"],
            "assessed": analysis.assessed,
            "unassessed": analysis.unassessed,
            "total": analysis.total,
            "as_of": analysis.as_of,
        }
        c.exec_driver_sql(
            """INSERT INTO pm_shared_finding(id,comparison_group_id,issue_group,pattern_json,created_by,created_at)
                       VALUES(?,?,?,?,?,?)""",
            (
                key,
                body.comparison_group_id,
                pattern["issue_group"],
                json.dumps(snapshot),
                actor.uid,
                now(c),
            ),
        )
        affected = {a["asset_id"] for a in pattern["matches"]}
        for a in analysis.assets:
            result = (
                "affected"
                if a["asset_id"] in affected
                else "not_affected"
                if a["assessed"]
                else "unassessed"
            )
            c.exec_driver_sql(
                "INSERT INTO pm_shared_finding_asset VALUES(?,?,?,?)",
                (key, a["asset_id"], result, json.dumps(a)),
            )
        for gid in definition["group_ids"]:
            history.record(
                c,
                actor,
                "finding.saved",
                "shared_finding",
                key,
                group=gid,
                after={"status": "To be checked", "issue_group": pattern["issue_group"]},
            )
        return saved(c, scope, key).model_dump()

    return transact(request, body.model_dump(), apply, created=True, preflight=check)


@router.get("/shared-findings/{id}")
@requires(READ)
def finding(id: str, request: Request) -> FindingView:
    return _read(request, lambda c, u, s: saved(c, s, id))


@router.post("/shared-findings/{id}/follow-ups", dependencies=EDIT, status_code=201)
@requires(WRITE)
def follow(id: str, body: FollowUp, request: Request) -> FindingView:
    def check(c, s):
        lookup(c, s, id)

    def apply(c, actor):
        scope = permissions.require(c, actor.uid, WRITE)
        row, definition = lookup(c, scope, id)
        commands.match(request, row.version)
        if row.version != 1:
            raise Problem(409, "INVALID_TRANSITION", "A follow-up already exists.")
        for gid in definition["group_ids"]:
            alerts.staff(c, body.owner_user_id, gid)
        if body.due_date < calendar.local(now(c), "Asia/Kolkata").date().isoformat():
            raise Problem(422, "VALIDATION_FAILED", "Choose today or a later date.")
        c.exec_driver_sql(
            "INSERT INTO pm_group_followup VALUES(?,?,?,?,?,?,?)",
            (
                str(uuid4()),
                id,
                body.action.strip(),
                body.owner_user_id,
                body.due_date,
                actor.uid,
                now(c),
            ),
        )
        c.exec_driver_sql("UPDATE pm_shared_finding SET version=version+1 WHERE id=?", (id,))
        for gid in definition["group_ids"]:
            history.record(
                c,
                actor,
                "finding.follow_up",
                "shared_finding",
                id,
                group=gid,
                after=body.model_dump(),
            )
        return saved(c, scope, id).model_dump()

    return transact(request, body.model_dump(), apply, created=True, preflight=check)
