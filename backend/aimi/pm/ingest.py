"""One validation boundary for live imports, historical warmup and private feed slices."""

import csv
import hashlib
import io
import json
import math
from dataclasses import replace
from typing import Any, Literal
from uuid import uuid4

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from pydantic import Field, ValidationError

from aimi.core import commands, history, permissions
from aimi.core.clock import parse_instant
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, requires
from aimi.core.wire import Input, Output

from .equipment_api import now as cutoff
from .equipment_api import routes, transact

router = routes("Reading imports and operational availability")
LIMIT = 5000
REQUIRED = {"component_signal_id", "observed_at", "value", "unit"}
FIELDS = REQUIRED | {"usage_reading", "operating_condition_id", "context"}
STATUS = {"known_available", "known_unavailable", "unknown"}


class RowProblem(Input):
    row: int
    field: str
    message: str


class ImportResult(Output):
    import_id: str
    accepted_count: int
    rejected_count: int
    duplicates: int
    problems: list[RowProblem]


class Command(Input):
    run_id: str | None = Field(default=None, min_length=1)
    expected_version: int | None = Field(default=None, ge=1)
    seq: int | None = Field(default=None, ge=1, le=2**63 - 1)
    token: str | None = Field(default=None, min_length=1)


class Readings(Command):
    rows: list[dict[str, Any]] = Field(max_length=LIMIT)
    gaps: list[dict[str, Any]] | None = Field(default=None, max_length=LIMIT)
    digest: str | None = None


class Availability(Command):
    status: Literal["known_available", "known_unavailable", "unknown"]
    observed_at: str
    note: str | None = Field(default=None, max_length=1000)


def _validate_command(payload):
    keys = {"run_id", "expected_version", "seq", "token"}
    if keys.intersection(payload) and not all(payload.get(k) for k in keys):
        raise Problem(422, "VALIDATION_FAILED")
    if not payload.get("run_id") and {"gaps", "digest"}.intersection(payload):
        raise Problem(422, "VALIDATION_FAILED")


def _instant(value):
    if type(value) is int and -62135596800000 <= value <= 253402300799999:
        return value
    return parse_instant(value)


def _times(row, now, interval):
    observed = _instant(row["observed_at"])
    if observed > now + 300000 or (interval and not interval[0] <= observed < interval[1]):
        raise ValueError
    # A multi-hour reservation publishes atomically but each synthetic hour
    # has its own receipt boundary. Later slices cannot hide earlier evidence
    # when the worker replays intermediate assessments.
    receipt = min(interval[1], observed + 3_600_000) if interval else now
    received = _instant(row.get("received_at", receipt))
    if received > now:
        raise ValueError
    return observed, received


def _number(value):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError
    return float(value)


def _metadata(c, groups):
    return {
        s.id: s
        for s in c.exec_driver_sql(
            """
        SELECT s.id,t.unit,a.id AS aid,a.asset_group_id AS gid FROM pm_component_signal s
        JOIN pm_signal_type t ON t.id=s.signal_type_id
        JOIN pm_component m ON m.id=s.component_id JOIN pm_asset a ON m.asset_id=a.id
        WHERE a.asset_group_id IN (SELECT value FROM json_each(?))""",
            (groups,),
        )
    }


def _prior(c, keys):
    # The unique(signal,time) index bounds this by the incoming batch, including sparse imports.
    return {
        (r.component_signal_id, r.observed_at): (
            r.value,
            r.usage_reading,
            r.operating_condition_id,
            json.loads(r.context_json or "{}"),
        )
        for r in c.exec_driver_sql(
            """
        SELECT o.* FROM json_each(?) i CROSS JOIN pm_observation o
        WHERE o.component_signal_id=json_extract(i.value,'$[0]')
          AND o.observed_at=json_extract(i.value,'$[1]')""",
            (json.dumps(keys),),
        )
    }


def _same_context(a, b):
    # Python considers True == 1 and False == 0. Keep JSON booleans distinct
    # at every depth while preserving numeric equality and unordered object keys.
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same_context(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same_context(x, y) for x, y in zip(a, b))
    return isinstance(a, bool) == isinstance(b, bool) and a == b


def matching_condition(context, conditions):
    def matches(key, expected):
        # Flat master rules can constrain measured temperature to an inclusive
        # interval. Preserve exact matching for state, load and other fields.
        field, _, bound = key.rpartition("_")
        if field in {"temperature", "operating_temperature", "ambient"} and bound in {"min", "max"}:
            value = context.get(field)
            if type(value) not in (int, float) or type(expected) not in (int, float):
                return False
            return value >= expected if bound == "min" else value <= expected
        return key in context and _same_context(context[key], expected)

    for key, rule in conditions.items():
        if all(matches(k, v) for k, v in rule.items()):
            return key
    return None


def _normalize(c, rows, groups, now, interval):
    signals = _metadata(c, groups)
    conditions = {
        r.id: json.loads(r.match_json)
        for r in c.exec_driver_sql(
            "SELECT id,match_json FROM pm_operating_condition ORDER BY priority,id"
        )
    }
    candidates, problems = validate_rows(rows, signals, conditions, now, interval)
    prior = _prior(c, [(r["component_signal_id"], r["observed_at"]) for _, r in candidates])
    return _deduplicate(candidates, problems, signals, prior)


def validate_rows(rows, signals, conditions, now, interval=None):
    """Shared reading contract for the Playback database and isolated live fleet."""
    candidates = []
    problems = []
    for index, row in enumerate(rows, 1):
        field = "row"
        try:
            if not isinstance(row, dict) or set(row) - FIELDS - {"received_at"}:
                raise ValueError
            field = "component_signal_id"
            sid = row[field]
            if sid not in signals:
                raise KeyError
            field = "unit"
            if row[field] != signals[sid].unit:
                raise ValueError
            field = "observed_at"
            observed, received = _times(row, now, interval)
            field = "value"
            value = _number(row[field])
            field = "usage_reading"
            usage = row.get(field)
            if usage is not None:
                usage = _number(usage)
                if usage < 0:
                    raise ValueError
            field = "context"
            context = row.get(field, {})
            if not isinstance(context, dict):
                raise TypeError
            epoch = context.get("epoch", 1)
            if type(epoch) is not int or epoch < 1:
                raise ValueError
            if context.get("state") == "stopped" and context.get("usage_increment", 0) != 0:
                raise ValueError
            json.dumps(context, allow_nan=False, ensure_ascii=False).encode()
            field = "operating_condition_id"
            oid = row.get(field)
            if oid is not None and oid not in conditions:
                raise ValueError
            if context or oid is None:
                matched = matching_condition(context, conditions)
                if oid and matched and matched != oid:
                    raise ValueError
                # Unknown measured context never inherits a client-selected band.
                oid = matched
            candidates.append(
                (
                    index,
                    {
                        "component_signal_id": sid,
                        "observed_at": observed,
                        "received_at": received,
                        "value": value,
                        "usage_reading": usage,
                        "unit": signals[sid].unit,
                        "operating_condition_id": oid,
                        "context": context,
                    },
                )
            )
        except ValueError, TypeError, KeyError, OverflowError, RecursionError:
            problems.append(
                {"row": index, "field": field, "message": "Unknown or invalid " + field + "."}
            )
    return candidates, problems


def _deduplicate(candidates, problems, signals, prior):
    accepted = []
    duplicates = 0
    affected = {}
    for index, r in candidates:
        sid = r["component_signal_id"]
        key = (sid, r["observed_at"])
        content = (r["value"], r["usage_reading"], r["operating_condition_id"], r["context"])
        if key in prior:
            if prior[key][:3] == content[:3] and _same_context(prior[key][3], content[3]):
                duplicates += 1
            else:
                problems.append(
                    {
                        "row": index,
                        "field": "value",
                        "message": "Conflicting sample. Review required.",
                    }
                )
            continue
        prior[key] = content
        accepted.append(r)
        affected[signals[sid].aid] = signals[sid].gid
    return accepted, problems, duplicates, affected


def normalize_status(c, uid, row, *, now, interval=None):
    scope = permissions.require(c, uid, "pm.availability.record")
    aid = row["asset_id"]
    group = c.exec_driver_sql(
        "SELECT asset_group_id FROM pm_asset WHERE id=? AND "
        "asset_group_id IN (SELECT value FROM json_each(?))",
        (aid, scope.group_json),
    ).scalar()
    if group is None:
        raise Problem(404, "NOT_FOUND")
    try:
        observed, received = _times(row, now, interval)
        if row["status"] not in STATUS or (
            row.get("note") is not None
            and (not isinstance(row["note"], str) or len(row["note"]) > 1000)
        ):
            raise ValueError
    except TypeError, ValueError, KeyError:
        raise Problem(422, "VALIDATION_FAILED") from None
    return {
        "asset_id": aid,
        "status": row["status"],
        "observed_at": observed,
        "received_at": received,
        "note": row.get("note"),
    }, group


def _notify(c, uid, affected, import_id, queue, actor):
    if actor is None:
        actor = replace(history.system(), uid=uid, roles=permissions.roles_for(c, uid))
    for aid, group in sorted(affected.items()):
        history.record(
            c,
            actor,
            "equipment.import",
            "asset",
            aid,
            group=group,
            after={"import_id": import_id, "manual": queue},
        )
        if queue:
            from .pipeline import enqueue_asset

            enqueue_asset(c, aid)


def import_rows(
    c,
    uid,
    rows,
    *,
    now,
    statuses=None,
    queue=True,
    interval=None,
    import_id=None,
    stage=False,
    actor=None,
    checksum=None,
):
    """Caller owns the transaction. Staging creates only private import metadata."""
    statuses = statuses or []
    if len(rows) > LIMIT or len(statuses) > LIMIT or (not rows and not statuses and not interval):
        raise Problem(422, "VALIDATION_FAILED", "Provide 1 to 5,000 readings.")
    accepted, problems, duplicates, affected = [], [], 0, {}
    if rows:
        groups = permissions.require(c, uid, "pm.reading.ingest").group_json
        accepted, problems, duplicates, affected = _normalize(c, rows, groups, now, interval)
    normalized = []
    for row in statuses:
        status, group = normalize_status(c, uid, row, now=now, interval=interval)
        normalized.append(status)
        affected[status["asset_id"]] = group
    if (stage or import_id) and problems:
        if any(p["message"].startswith("Conflict") for p in problems):
            raise Problem(409, "INVALID_TRANSITION", "Conflicting sample. Review required.")
        raise Problem(
            422,
            "VALIDATION_FAILED",
            errors=[
                {"field": f"rows.{p['row']}.{p['field']}", "message": p["message"]}
                for p in problems
            ],
        )
    count = len(accepted) + len(normalized)
    if import_id is None:
        import_id = str(uuid4())
        if not checksum:
            checksum = (
                commands.digest(accepted)
                if stage
                else hashlib.sha256(
                    json.dumps([rows, statuses], sort_keys=True).encode()
                ).hexdigest()
            )
        c.exec_driver_sql(
            """INSERT INTO core_import_batch
            (id,kind,sha256,accepted_count,rejected_count,problems_json,imported_by,imported_at)
            VALUES (?,'pm_readings',?,?,?,?,?,?)""",
            (import_id, checksum, count, len(problems), json.dumps(problems), uid, now),
        )
    else:
        stored = c.exec_driver_sql(
            "SELECT sha256 FROM core_import_batch WHERE id=? AND imported_by=?", (import_id, uid)
        ).scalar()
        if stage or stored != commands.digest(accepted):
            raise Problem(409, "IDEMPOTENCY_MISMATCH")
        c.exec_driver_sql(
            "UPDATE core_import_batch SET accepted_count=? WHERE id=?", (count, import_id)
        )
    result = {
        "data_origin": "synthetic",
        "import_id": import_id,
        "accepted_count": count,
        "rejected_count": len(problems),
        "duplicates": duplicates,
        "problems": problems,
    }
    if stage:
        return dict(**result, rows=accepted, statuses=normalized)
    if accepted:
        c.exec_driver_sql(
            """INSERT INTO pm_observation
            (component_signal_id,observed_at,received_at,value,usage_reading,operating_condition_id,
             context_json,import_batch_id) VALUES (?,?,?,?,?,?,?,?)""",
            [
                (
                    r["component_signal_id"],
                    r["observed_at"],
                    r["received_at"],
                    r["value"],
                    r["usage_reading"],
                    r["operating_condition_id"],
                    json.dumps(r["context"]),
                    import_id,
                )
                for r in accepted
            ],
        )
    if normalized:
        c.exec_driver_sql(
            """INSERT INTO pm_availability_record
            (id,asset_id,status,note,observed_at,received_at,recorded_by) VALUES (?,?,?,?,?,?,?)""",
            [
                (
                    str(uuid4()),
                    s["asset_id"],
                    s["status"],
                    s["note"],
                    s["observed_at"],
                    s["received_at"],
                    uid,
                )
                for s in normalized
            ],
        )
    _notify(c, uid, affected, import_id, queue, actor)
    return result


def _unique(items):
    if len(dict(items)) != len(items):
        raise ValueError
    return dict(items)


def _csv(raw):
    if raw.startswith((b"PK", b"\x1f\x8b", b"7z", b"Rar!")) or b"\0" in raw:
        raise Problem(415, "FILE_TYPE_REJECTED")
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        header = next(reader)
        if len(set(header)) != len(header) or not REQUIRED <= set(header) <= FIELDS:
            raise ValueError
        rows = []
        for cells in reader:
            if len(rows) >= LIMIT:
                raise Problem(422, "VALIDATION_FAILED", "Provide 1 to 5,000 readings.")
            row = {k: v for k, v in zip(header, cells, strict=True) if v or k in REQUIRED}
            for key in ("value", "usage_reading"):
                if key in row:
                    try:
                        row[key] = _number(float(row[key]))
                    except ValueError:
                        pass  # Retain the malformed field for a row-specific error.
            if "context" in row:
                try:
                    context = json.loads(row["context"], object_pairs_hook=_unique)
                    json.dumps(context, allow_nan=False, ensure_ascii=False).encode()
                    row["context"] = context
                except ValueError, RecursionError:
                    pass
            rows.append(row)
        return {"rows": rows}
    except ValueError, csv.Error, StopIteration:
        raise Problem(
            422, "VALIDATION_FAILED", "Invalid UTF-8 CSV header or row structure."
        ) from None


def _readings(request, raw):
    media = request.headers["content-type"].split(";")[0].strip().lower()
    try:
        parsed = _csv(raw) if media == "text/csv" else json.loads(raw)
        body = Readings.model_validate(parsed).model_dump(exclude_unset=True)
    except ValueError, ValidationError:
        raise Problem(
            422, "VALIDATION_FAILED", "Supply a valid batch of at most 5,000 readings."
        ) from None
    _validate_command(body)
    for row in body["rows"]:
        if "received_at" in row or not isinstance(row.get("observed_at", ""), str):
            raise Problem(
                422,
                "VALIDATION_FAILED",
                "Use observed_at with a UTC offset. Receipt time is assigned.",
            )
    if body.get("run_id") and (not body.get("digest") or not isinstance(body.get("gaps"), list)):
        raise Problem(422, "VALIDATION_FAILED")

    def apply(c, ctx):
        if body.get("run_id"):
            from .ledger import stage_readings

            return stage_readings(c, ctx.uid, body)
        return import_rows(
            c,
            ctx.uid,
            body["rows"],
            now=cutoff(c),
            actor=ctx,
            checksum=hashlib.sha256(raw).hexdigest(),
        )

    return transact(request, body, apply)


def _content():
    schema = Readings.model_json_schema()
    schema["properties"]["rows"]["items"] = {
        "type": "object",
        "required": sorted(REQUIRED),
        "additionalProperties": False,
        "properties": {
            "component_signal_id": {"type": "string"},
            "observed_at": {"type": "string", "format": "date-time"},
            "unit": {"type": "string"},
            "value": {"type": "number"},
            "usage_reading": {"type": ["number", "null"]},
            "context": {"type": "object"},
            "operating_condition_id": {"type": ["string", "null"]},
        },
    }
    return {
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": schema},
                "text/csv": {"schema": {"type": "string"}},
            },
        }
    }


@router.post("/readings", dependencies=CREATE, openapi_extra=_content())
@requires("pm.reading.ingest")
async def readings(request: Request) -> ImportResult:
    """Submit up to 5,000 readings. CSV uses the same column names and JSON context."""
    raw = await request.body()
    if not raw:
        raise Problem(422, "VALIDATION_FAILED")
    return await run_in_threadpool(_readings, request, raw)


@router.post("/assets/{aid}/availability", dependencies=CREATE)
@requires("pm.availability.record")
def availability(aid: str, body: Availability, request: Request) -> ImportResult:
    data = dict(asset_id=aid, **body.model_dump(exclude_unset=True))
    _validate_command(data)

    def check(c, scope):
        if not c.exec_driver_sql(
            """SELECT 1 FROM pm_asset WHERE id=?
            AND asset_group_id IN (SELECT value FROM json_each(?))""",
            (aid, scope.group_json),
        ).first():
            raise Problem(404, "NOT_FOUND")

    def apply(c, ctx):
        if data.get("run_id"):
            from .ledger import stage_availability

            return stage_availability(c, ctx.uid, data)
        return import_rows(c, ctx.uid, [], now=cutoff(c), statuses=[data], actor=ctx)

    return transact(request, data, apply, preflight=check)
