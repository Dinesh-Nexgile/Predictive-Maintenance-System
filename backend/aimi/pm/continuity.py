"""PM-F14. Receipt-time visibility and replay-safe offline site envelopes."""

import hashlib
import json
import re
from uuid import uuid4

from fastapi import Header, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import Field

from aimi.core import history, permissions
from aimi.core.clock import iso, parse_instant
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, _read, requires
from aimi.core.wire import Input, Output

from . import alerts, assessment, bookings, condition, ingest, ledger, pipeline
from .equipment_api import now, routes, transact

router = routes("Reporting continuity")
INGEST = "pm.reading.ingest"


class SiteFile(Input):
    version: int = Field(ge=1, le=1)
    site: str = Field(min_length=1, max_length=100)
    reporting_group: str = Field(min_length=1, max_length=100)
    records: list[dict] = Field(min_length=1, max_length=1000)


class SiteEffect(Output):
    id: str
    site: str
    reporting_group: str
    sha256: str
    file_name: str
    received_at: str
    accepted_count: int
    rejected_count: int
    duplicates: int
    problems: list[ingest.RowProblem]
    records: list[dict]
    changed_alerts: list[str]
    bookings: list[dict]


class ReportingGroups(Output):
    as_of: str
    items: list[dict]


def as_of_reading(c, row, cutoff):
    """The relational sample is the current projection. Recover its earlier value for exports."""
    result = dict(row)
    previous = c.exec_driver_sql(
        """SELECT new_json FROM core_audit_event WHERE action='site.reading'
       AND object_type='observation' AND object_id=? AND synthetic_at<=? ORDER BY seq DESC LIMIT 1""",
        (str(row["id"]), cutoff),
    ).scalar()
    if previous:
        snapshot = json.loads(previous)
        result.update(snapshot["sample"])
        result["received_at"] = snapshot["visible_at"]
        result["import_batch_id"] = snapshot["batch"]
    return result


def stamp(value):
    return iso(value) if value is not None else None


def coverage(c, s):
    at = now(c)
    rules, bands = condition.configuration(c)
    groups = {}
    # Filter assets before all aggregation, including contact and assessment age.
    for r in c.exec_driver_sql(
        """SELECT a.id,a.tag,a.asset_group_id,a.asset_class,g.code,g.name,g.last_contact_at,t.code AS site,
      m.id AS cid,m.component_type_id,m.name AS component,v.id AS sid,v.signal_type_id,v.is_required,
      p.code AS channel,o.observed_at,o.received_at,o.operating_condition_id,x.condition,
      coalesce(json_extract(x.signals_json,'$.evidence_at'),x.assessed_at) AS assessed_at,
      (SELECT max(z.received_at) FROM pm_observation z WHERE z.component_signal_id=v.id AND z.received_at<=?) AS contact,
      coalesce(json_extract(o.context_json,'$.epoch'),1) AS epoch,
      max(coalesce(json_extract(o.context_json,'$.epoch'),1)) OVER (PARTITION BY m.id) AS latest_epoch,
      (SELECT max(l.visible_at) FROM pm_local_record l WHERE l.component_id=m.id) AS visible_at
      FROM pm_asset a JOIN pm_site t ON t.id=a.site_id JOIN pm_reporting_group g ON g.id=a.reporting_group_id
      JOIN pm_component m ON m.asset_id=a.id JOIN pm_component_signal v ON v.component_id=m.id
      JOIN pm_signal_type p ON p.id=v.signal_type_id
      LEFT JOIN pm_observation o ON o.id=(SELECT z.id FROM pm_observation z WHERE z.component_signal_id=v.id
        AND z.received_at<=? AND z.observed_at<=? AND (m.trend_start_at IS NULL OR z.observed_at>=m.trend_start_at)
        ORDER BY z.observed_at DESC LIMIT 1)
      LEFT JOIN pm_assessment x ON x.rowid=(SELECT y.rowid FROM pm_assessment y WHERE y.component_id=m.id AND y.basis='current'
         AND y.assessed_at<=? AND (m.trend_start_at IS NULL OR y.assessed_at>=m.trend_start_at) AND y.condition<>'unassessed' ORDER BY y.assessed_at DESC,y.rowid DESC LIMIT 1)
      WHERE a.in_scope AND a.asset_group_id IN (SELECT value FROM json_each(?)) ORDER BY g.code,a.tag,m.id,p.code""",
        (at, at, at, at, s.group_json),
    ):
        group = groups.setdefault(
            r.code,
            {
                "site": r.site,
                "asset_group_id": r.asset_group_id,
                "code": r.code,
                "name": r.name,
                "last_contact_at": None,
                "latest_observation": None,
                "assessments": {},
                "affected": 0,
                "stale": 0,
                "missing": 0,
            },
        )
        for key, dates in [
            ("last_contact_at", [r.contact, r.visible_at, r.last_contact_at]),
            ("latest_observation", [r.observed_at]),
        ]:
            values = [v for v in dates + [group[key]] if v is not None and v <= at]
            group[key] = max(values, default=None)
        component = group["assessments"].setdefault(
            r.cid,
            {
                "tag": r.tag,
                "component": r.component,
                "component_id": r.cid,
                "last_known": r.condition,
                "assessed_at": stamp(r.assessed_at),
                "age_minutes": (at - r.assessed_at) // 60000 if r.assessed_at is not None else None,
                "signals": [],
                "affected": False,
            },
        )
        limit = assessment.limit_minutes(rules, r.signal_type_id, r.asset_class)
        status = assessment.freshness(
            at,
            r.observed_at if r.epoch == r.latest_epoch else None,
            limit,
            (r.component_type_id, r.signal_type_id, r.operating_condition_id) in bands,
        )
        if status in ("stale", "missing"):
            group[status] += 1
        if status != "current" and r.is_required and not component["affected"]:
            group["affected"] += 1
            component["affected"] = True
        component["signals"].append(
            {
                "channel": r.channel,
                "status": status,
                "limit_minutes": limit,
                "age_minutes": (at - r.observed_at) // 60000 if r.observed_at is not None else None,
                "observed_at": stamp(r.observed_at),
                "received_at": stamp(r.received_at),
            }
        )
    for group in groups.values():
        group["assessments"] = list(group["assessments"].values())
        for key in ("last_contact_at", "latest_observation"):
            group[key] = stamp(group[key])
    return ReportingGroups(items=list(groups.values()), as_of=iso(at))


@router.get("/reporting-groups")
@requires("pm.asset.read")
def reporting(request: Request) -> ReportingGroups:
    return _read(request, lambda c, u, s: coverage(c, s))


def locate(c, s, body):
    rows = c.exec_driver_sql(
        """SELECT DISTINCT g.id,a.asset_group_id FROM pm_reporting_group g JOIN pm_site t ON t.id=g.site_id
      JOIN pm_asset a ON a.reporting_group_id=g.id AND a.site_id=t.id WHERE g.code=? AND t.code=? AND a.in_scope
      AND a.asset_group_id IN (SELECT value FROM json_each(?))""",
        (body.reporting_group, body.site, s.group_json),
    ).all()
    if len(rows) != 1:
        raise Problem(404, "NOT_FOUND")
    return rows[0]


def effect(c, s, key):
    stored = c.exec_driver_sql(
        """SELECT new_json FROM core_audit_event WHERE action='site.import' AND object_type='import_batch'
         AND object_id=? AND asset_group_id IN (SELECT value FROM json_each(?))""",
        (key, s.group_json),
    ).scalar()
    if not stored:
        raise Problem(404, "NOT_FOUND")
    return SiteEffect.model_validate(json.loads(stored)["effect"])


@router.get("/site-imports/{id}")
@requires(INGEST)
def result(id: str, request: Request) -> SiteEffect:
    return _read(request, lambda c, u, s: effect(c, s, id))


class InvalidRow(ValueError):
    def __init__(self, field, message):
        self.field = field
        self.message = message


def bad(field):
    raise InvalidRow(field, "Unknown or invalid " + field + ".")


def text_field(row, key, maximum=100):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or "\0" in value:
        bad(key)
    return value


def resolve(c, row, group, at, site):
    ref = text_field(row, "external_ref")
    if not re.fullmatch(re.escape(site) + r"[-:][a-zA-Z0-9_.:-]{1,90}", ref):
        bad("external_ref")
    if "supersedes" in row:
        text_field(row, "supersedes")
    kind = text_field(row, "kind")
    base = {"external_ref", "supersedes", "asset_tag", "component_code", "kind"}
    if kind == "reading":
        allowed = {"channel", "value", "unit", "observed_at", "usage_reading", "context"}
    elif kind in ("warning", "finding"):
        allowed = {"occurred_at", "body", "issue_group"}
    else:
        bad("kind")
    if set(row) - base - allowed:
        bad("row")
    entry = c.exec_driver_sql(
        """SELECT m.id,a.id AS asset_id FROM pm_component m JOIN pm_asset a ON a.id=m.asset_id
           JOIN pm_component_type t ON m.component_type_id=t.id
           WHERE a.reporting_group_id=? AND a.asset_group_id=? AND a.tag=? AND t.code=? AND a.in_scope""",
        (
            group.id,
            group.asset_group_id,
            text_field(row, "asset_tag"),
            text_field(row, "component_code"),
        ),
    ).all()
    if len(entry) != 1:
        bad("asset_tag")
    field = "observed_at" if kind == "reading" else "occurred_at"
    try:
        when = parse_instant(text_field(row, field))
    except TypeError, ValueError, OverflowError:
        bad(field)
    if when > at:
        bad(field)
    if kind != "reading":
        text_field(row, "body", 1000)
        if "issue_group" in row:
            text_field(row, "issue_group")
    return entry[0], when


def prior(c, group, ref):
    if not ref:
        return None
    value = c.exec_driver_sql(
        """SELECT new_json FROM core_audit_event WHERE asset_group_id=? AND action IN
           ('site.reading','site.warning','site.finding') AND json_extract(new_json,'$.record.external_ref')=?
           ORDER BY seq DESC LIMIT 1""",
        (group.asset_group_id, ref),
    ).scalar()
    return json.loads(value) if value else None


def check_link(c, group, row):
    ref = row.get("supersedes")
    if not ref:
        return None
    original = prior(c, group, ref)
    if not original or any(
        row.get(k) != original["record"].get(k)
        for k in (
            "asset_tag",
            "component_code",
            "kind",
            "observed_at",
            "occurred_at",
            "channel",
            "issue_group",
        )
    ):
        bad("supersedes")
    if c.exec_driver_sql(
        """SELECT 1 FROM core_audit_event WHERE asset_group_id=? AND action IN
          ('site.reading','site.warning','site.finding') AND json_extract(new_json,'$.record.supersedes')=?""",
        (group.asset_group_id, ref),
    ).first():
        raise InvalidRow("supersedes", "Already corrected. Reference the current record.")
    return original


def measurement(c, row, entry, when, at, group, batch, original):
    signal = c.exec_driver_sql(
        """SELECT s.id,p.unit FROM pm_component_signal s JOIN pm_signal_type p ON s.signal_type_id=p.id
           WHERE s.component_id=? AND p.code=?""",
        (entry.id, text_field(row, "channel")),
    ).first()
    if not signal:
        bad("channel")
    if signal.unit != text_field(row, "unit"):
        bad("unit")
    for key in ("value", "usage_reading"):
        if key == "usage_reading" and row.get(key) is None:
            continue
        try:
            number = ingest._number(row.get(key))
        except TypeError, ValueError, OverflowError:
            bad(key)
        if key == "usage_reading" and number < 0:
            bad(key)
    context = row.get("context", {})
    if (
        not isinstance(context, dict)
        or "epoch" in context
        or any(isinstance(x, (list, dict)) for x in context.values())
    ):
        bad("context")
    if context.get("state") == "stopped" and context.get("usage_increment", 0) != 0:
        bad("context")
    epoch = 1 + sum(
        x["component_id"] == entry.id and x["kind"] in ("replacement", "corrective")
        for x in ledger.work_events(c, when + 1)
    )
    context = {**context, "epoch": epoch}
    conditions = {
        r.id: json.loads(r.match_json)
        for r in c.exec_driver_sql(
            "SELECT id,match_json FROM pm_operating_condition ORDER BY priority,id"
        )
    }
    oid = ingest.matching_condition(context, conditions)
    sample = {
        "value": row["value"],
        "usage_reading": row.get("usage_reading"),
        "context_json": json.dumps(context),
        "operating_condition_id": oid,
    }
    existing = c.exec_driver_sql(
        "SELECT id FROM pm_observation WHERE component_signal_id=? AND observed_at=?",
        (signal.id, when),
    ).scalar()
    if original:
        if not existing or str(existing) != original["id"]:
            bad("supersedes")
        # A unique (channel, time) is a current projection. Both full versions
        # are preserved in the append-only, scope-filtered audit ledger.
        c.exec_driver_sql(
            """UPDATE pm_observation SET value=?,usage_reading=?,context_json=?,operating_condition_id=?
                             WHERE id=?""",
            (*sample.values(), existing),
        )
        key = existing
    elif existing:
        raise InvalidRow("observed_at", "Sample exists. Review required before correction.")
    else:
        key = c.exec_driver_sql(
            """INSERT INTO pm_observation(component_signal_id,observed_at,received_at,value,usage_reading,
             context_json,operating_condition_id,import_batch_id) VALUES(?,?,?,?,?,?,?,?)""",
            (signal.id, when, at, *sample.values(), batch),
        ).lastrowid
    return {"id": str(key), "sample": sample}


def note(c, row, entry, when, at, group, batch, actor, original):
    if c.exec_driver_sql(
        "SELECT 1 FROM pm_local_record WHERE external_ref=?", (row["external_ref"],)
    ).first():
        bad("external_ref")
    key = str(uuid4())
    c.exec_driver_sql(
        "INSERT INTO pm_local_record VALUES(?,?,?,?,?,?,?,?,?)",
        (key, row["external_ref"], group.id, entry.id, row["kind"], row["body"], when, at, batch),
    )
    if row["kind"] == "finding":
        return {"id": key}
    issue = row.get("issue_group", "unclassified")
    match = c.exec_driver_sql(
        """SELECT l.id FROM pm_alert l JOIN pm_anomaly n ON n.id=l.anomaly_id WHERE l.component_id=?
          AND n.issue_group=? AND n.change_began_at<=? AND (n.resolved_at IS NULL OR n.resolved_at>=?)
          ORDER BY l.visible_at DESC LIMIT 1""",
        (entry.id, issue, when, when),
    ).scalar()
    alert_id = original.get("alert_id") if original else match
    if not alert_id:
        alert_id = str(uuid4())
        reasons = {
            "methods": ["site"],
            "origin": "site",
            "issue_group": issue,
            "evidence_at": iso(when),
            "external_ref": row["external_ref"],
        }
        c.exec_driver_sql(
            """INSERT INTO pm_alert(id,asset_id,component_id,local_record_id,urgency,urgency_score,urgency_reasons_json,
          next_action,first_identified_at,visible_at) VALUES(?,?,?,?,'medium',50,?,?,?,?)""",
            (
                alert_id,
                entry.asset_id,
                entry.id,
                key,
                json.dumps(reasons),
                "Review the site warning",
                when,
                at,
            ),
        )
        alerts._record(c, alert_id, actor, at, "opened")
    else:
        old = alerts.find(c, alert_id)
        c.exec_driver_sql(
            "UPDATE pm_alert SET local_record_id=?,version=version+1 WHERE id=?", (key, alert_id)
        )
        alerts._record(c, alert_id, actor, at, "site_linked", old)
    return {"id": key, "alert_id": alert_id}


def process(c, actor, body, sha, name):
    scope = permissions.require(c, actor.uid, INGEST)
    group = locate(c, scope, body)
    batch = c.exec_driver_sql(
        """SELECT object_id FROM core_audit_event WHERE action='site.import'
        AND asset_group_id=? AND json_extract(new_json,'$.effect.sha256')=?""",
        (group.asset_group_id, sha),
    ).scalar()
    if batch:
        return effect(c, scope, batch).model_dump()
    batch = str(uuid4())
    at = now(c)
    c.exec_driver_sql(
        """INSERT INTO core_import_batch(id,kind,file_name,sha256,accepted_count,rejected_count,
       problems_json,imported_by,imported_at) VALUES(?,'pm_site',?,?,0,0,'[]',?,?)""",
        (batch, name, sha, actor.uid, at),
    )
    problems = []
    accepted = []
    affected = set()
    duplicates = 0
    before = {
        x.id: x.version
        for x in c.exec_driver_sql(
            """SELECT l.id,l.version FROM pm_alert l JOIN pm_asset a ON a.id=l.asset_id
                 WHERE a.reporting_group_id=? AND a.asset_group_id=?""",
            (group.id, group.asset_group_id),
        )
    }
    for index, row in enumerate(body.records, 1):
        try:
            entry, when = resolve(c, row, group, at, body.site)
            duplicate = prior(c, group, row["external_ref"])
            if duplicate:
                if not ingest._same_context(duplicate["record"], row):
                    raise InvalidRow(
                        "external_ref",
                        "Reference already used. Review required, submit an explicit correction.",
                    )
                duplicates += 1
                continue
            original = check_link(c, group, row)
            if row["kind"] == "reading":
                stored = measurement(c, row, entry, when, at, group, batch, original)
            else:
                stored = note(c, row, entry, when, at, group, batch, actor, original)
            history.record(
                c,
                actor,
                "site." + row["kind"],
                "observation" if row["kind"] == "reading" else "local_record",
                stored["id"],
                group=group.asset_group_id,
                after={**stored, "batch": batch, "record": row, "visible_at": at},
            )
            affected.add(entry.asset_id)
            accepted.append(
                {
                    "external_ref": row["external_ref"],
                    "body": row.get("body"),
                    "kind": row["kind"],
                    "tag": row["asset_tag"],
                    "occurred_at": iso(when),
                    "visible_at": iso(at),
                    "id": stored["id"],
                    "alert_id": stored.get("alert_id"),
                    "supersedes": row.get("supersedes"),
                }
            )
        except InvalidRow as e:
            problems.append({"row": index, "field": e.field, "message": e.message})
    if accepted:
        c.exec_driver_sql(
            "UPDATE pm_reporting_group SET last_contact_at=? WHERE id=?", (at, group.id)
        )
    for aid in sorted(affected):
        pipeline.reassess(c, aid, at)
        bookings.review(c, actor, "Delayed site evidence", asset_id=aid)
    assets = json.dumps(sorted(affected))
    changed = [
        x.id
        for x in c.exec_driver_sql(
            """SELECT id,version FROM pm_alert WHERE asset_id IN
          (SELECT value FROM json_each(?)) ORDER BY id""",
            (assets,),
        )
        if x.version != before.get(x.id)
    ]
    flagged = [
        {
            "id": x.id,
            "job_id": x.job_id,
            "asset_id": x.asset_id,
            "approved_start": iso(x.start_at),
            "approved_end": iso(x.end_at),
            "causes": json.loads(x.review_causes_json),
        }
        for x in c.exec_driver_sql(
            """SELECT b.*,j.asset_id FROM pm_booking b
              JOIN pm_job j ON j.id=b.job_id WHERE j.asset_id IN (SELECT value FROM json_each(?))
              AND b.review_required ORDER BY b.id""",
            (assets,),
        )
    ]
    c.exec_driver_sql(
        "UPDATE core_import_batch SET accepted_count=?,rejected_count=?,problems_json=? WHERE id=?",
        (len(accepted), len(problems), json.dumps(problems), batch),
    )
    response = SiteEffect(
        id=batch,
        site=body.site,
        reporting_group=body.reporting_group,
        sha256=sha,
        file_name=name,
        received_at=iso(at),
        accepted_count=len(accepted),
        rejected_count=len(problems),
        duplicates=duplicates,
        problems=problems,
        records=accepted,
        changed_alerts=changed,
        bookings=flagged,
    ).model_dump()
    history.record(
        c,
        actor,
        "site.import",
        "import_batch",
        batch,
        group=group.asset_group_id,
        after={"effect": response},
    )
    return response


def unique_fields(items):
    row = dict(items)
    if len(row) != len(items):
        raise ValueError
    return row


@router.post("/site-imports", dependencies=CREATE, status_code=201)
@requires(INGEST)
async def upload(
    body: SiteFile,
    request: Request,
    x_file_sha256: str = Header(pattern="^[0-9a-fA-F]{64}$"),
    x_file_name: str = Header(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\.json$"),
) -> SiteEffect:
    data = await request.body()
    if len(data) > 1048576:
        raise Problem(413, "PAYLOAD_TOO_LARGE")
    if request.headers.get("content-type", "").split(";")[0].lower() != "application/json":
        raise Problem(422, "VALIDATION_FAILED", "Choose a UTF-8 JSON site file.")
    sha = hashlib.sha256(data).hexdigest()
    if sha != x_file_sha256.lower():
        raise Problem(422, "VALIDATION_FAILED", "File checksum mismatch. Check the original file.")
    try:
        parsed = json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields)
        json.dumps(parsed, allow_nan=False, ensure_ascii=False).encode("utf8")
        for row in body.records:
            if isinstance(row.get("context"), dict) and any(
                any(x in field.lower() for x in ("password", "csrf", "secret", "cookie", "token"))
                for field in row["context"]
            ):
                raise ValueError
    except ValueError, UnicodeError, RecursionError:
        raise Problem(
            422, "VALIDATION_FAILED", "Use unique JSON fields and valid UTF-8 values."
        ) from None
    return await run_in_threadpool(
        transact,
        request,
        {"sha256": sha, "name": x_file_name},
        lambda c, actor: process(c, actor, body, sha, x_file_name),
        created=True,
        preflight=lambda c, s: locate(c, s, body),
    )
