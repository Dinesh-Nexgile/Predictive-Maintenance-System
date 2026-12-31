"""One private reservation. Readers only see evidence after the acknowledgement commits."""

import json
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import Field

from aimi.core import commands, history, permissions
from aimi.core.clock import iso, now_ms, parse_instant
from aimi.core.errors import Problem
from aimi.core.identity import CREATE, Protected, requires
from aimi.core.wire import Instant, Output, RunCommand
from aimi.feed.protocol import payload_digest, wire_rows
from aimi.feed.simulation import service_timeline
from aimi.worker.queue import Handler, enqueue

from . import runs

LEASE = 60_000
router = APIRouter(route_class=Protected, tags=["Feed service"])


class FeedCheckpoint(Output):
    run_id: str
    version: int
    state: str
    committed_seq: int
    processed_seq: int


class Reservation(FeedCheckpoint):
    seq: int | None = None
    start_at: Instant | None = None
    end_at: Instant | None = None
    token: str | None = None
    expected: int | None = None
    variant_digest: str | None = None
    manifest: dict | None = None
    scenarios: list[dict] | None = None
    events: list[dict] | None = None


class Ack(RunCommand):
    token: str
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    import_id: str
    expected: int = Field(gt=0)
    received: int = Field(ge=0)
    missing: int = Field(ge=0)
    end_at: Instant


class Receipt(Output):
    run_id: str
    committed_seq: int
    version: int
    clock: Instant


def service_checkpoint(c, uid):
    permissions.require(c, uid, runs.EXECUTE).require_all(runs.groups(c))
    run = runs.current(c)
    feed = runs.feed_row(c)
    return {
        "run_id": run["id"],
        "version": run["version"],
        "state": feed["state"],
        "committed_seq": feed["batch_no"],
        "processed_seq": runs.checkpoint(run).get("processed_seq", feed["batch_no"]),
    }


@router.get("/feed/checkpoint")
@requires(runs.EXECUTE)
def status(request: Request) -> FeedCheckpoint:
    """An ingest-only principal can reconnect without receiving a planner grant."""
    return runs.read(request, service_checkpoint)


def work_events(c, end):
    # Actual job events only. A booking never implies recorded downtime or a repair.
    events = []
    for row in c.exec_driver_sql(
        """SELECT j.component_id,j.started_at,k.downtime_end_at,d.snapshot_json,
            (SELECT json_extract(o.basis_json,'$.action_kind') FROM pm_outcome o
             WHERE o.job_id=j.id AND json_extract(o.basis_json,'$.completion_id')=k.id
             ORDER BY o.rowid LIMIT 1) AS actual
        FROM pm_job j JOIN pm_action_decision d ON d.id=j.action_decision_id
        LEFT JOIN pm_job_completion k ON k.job_id=j.id AND NOT EXISTS
            (SELECT 1 FROM pm_job_completion newer WHERE newer.supersedes_id=k.id)
        WHERE j.started_at<? ORDER BY j.started_at,j.id""",
        (end,),
    ):
        events.append(
            {"component_id": row.component_id, "kind": "start", "effective_at": row.started_at}
        )
        if row.downtime_end_at is not None and row.downtime_end_at < end:
            # Existing, pre-completion-contract fixtures only have the decision.
            # All technician commands record the actual intervention explicitly.
            action = row.actual or json.loads(row.snapshot_json).get("action_kind", "inspection")
            events.append(
                {
                    "component_id": row.component_id,
                    "effective_at": row.downtime_end_at,
                    "kind": action if action in ("corrective", "replacement") else "inspection",
                }
            )
    return sorted(events, key=lambda item: item["effective_at"])


def _pending_feedback(c, manifest, events, start, end):
    """Include backdated transitions once, even after a delayed recording."""
    if not events:
        return
    _, _, all_changes = service_timeline(
        manifest, events, min(e["effective_at"] for e in events), end
    )
    parents = {m["component_id"]: m["asset_id"] for m in manifest["components"]}
    pending = set()
    for change in all_changes:
        at = change["observed_at"]
        if at >= start:
            continue
        if not c.exec_driver_sql(
            """SELECT 1 FROM pm_availability_record
            WHERE asset_id=? AND observed_at=? AND status=? AND note=?""",
            (change["asset_id"], at, change["status"], change["note"]),
        ).first():
            pending.add((change["asset_id"], at))
    for event in events:
        if (parents[event["component_id"]], event["effective_at"]) in pending:
            event["unreported"] = True


def _boundaries(c, start, stop, cp):
    candidates = [stop]
    for key in ("next_action_at", "story_boundary_at"):
        if start < cp.get(key, 0) < stop:
            candidates.append(cp[key])
    repair_end = cp.get("quick_assessment", {}).get("repair_boundary")
    if repair_end is not None and start < repair_end < stop:
        candidates.append(repair_end)
    boundary = c.exec_driver_sql(
        """SELECT min(t) FROM (
        SELECT start_at t FROM pm_booking UNION ALL SELECT end_at FROM pm_booking
        UNION ALL SELECT start_at FROM demo_scenario WHERE state='running'
        UNION ALL SELECT started_at FROM pm_job
        UNION ALL SELECT downtime_end_at FROM pm_job_completion
        ) WHERE t>? AND t<?""",
        (start, stop),
    ).scalar()
    if boundary is not None:
        candidates.append(boundary)
    return min(candidates)


def _expected(c, manifest, start, end):
    declared = {
        s["component_signal_id"] for comp in manifest["components"] for s in comp["signals"]
    }
    # New master records outside the frozen fixture are not simulated slots.
    parents = sorted({comp["asset_id"] for comp in manifest["components"]})
    actual = set(
        c.exec_driver_sql(
            """SELECT cs.id FROM pm_component_signal cs
            JOIN pm_component p ON p.id=cs.component_id JOIN pm_asset a ON a.id=p.asset_id
            WHERE a.in_scope=1 AND a.id IN (SELECT value FROM json_each(?))""",
            (json.dumps(parents),),
        ).scalars()
    )
    if not actual or actual != declared:
        raise Problem(
            409, "VERSION_CONFLICT", "The published channels no longer match this fixture."
        )
    return {(key, at) for key in actual for at in range(start, end, runs.HOUR)}


def reserve(c, uid, ctx):
    from .fixtures import load_manifest

    info = service_checkpoint(c, uid)
    feed = runs.feed_row(c)
    run = runs.current(c)
    cp = runs.checkpoint(run)
    c.exec_driver_sql("UPDATE core_feed SET last_contact_real_at=?", (ctx.at,))
    if info["state"] != "running" or info["committed_seq"] != info["processed_seq"]:
        return info
    seq = feed["batch_no"] + 1
    row = c.exec_driver_sql("SELECT * FROM demo_batch WHERE state<>'committed'").first()
    manifest = load_manifest(c)
    if row:
        data = json.loads(row.payload_json)
        if row.seq != seq or row.run_id != run["id"] or data["owner"] != uid:
            raise Problem(409, "VERSION_CONFLICT")
        start, end, token = row.start_at, row.end_at, row.token
        if data["expires"] <= ctx.at:
            token = str(uuid4())
            data["expires"] = ctx.at + LEASE
            c.exec_driver_sql(
                "UPDATE demo_batch SET token=?,payload_json=? WHERE run_id=? AND seq=?",
                (token, json.dumps(data), row.run_id, seq),
            )
    else:
        token = str(uuid4())
        start = feed["batch_to_at"]
        stop = cp.get("carry_to", start + 2 * feed["speed"] * runs.HOUR)
        end = _boundaries(c, start, stop, cp)
        scenarios = runs.scenario_configs(c)
        data = {
            "owner": uid,
            "expires": ctx.at + LEASE,
            "carry_to": stop,
            "scenarios": scenarios,
            "variant_digest": commands.digest([run["script_digest"], scenarios]),
            "events": work_events(c, end),
            "statuses": [],
        }
        _pending_feedback(c, manifest, data["events"], start, end)
        _, _, transitions = service_timeline(manifest, data["events"], start, end)
        data["required_statuses"] = wire_rows(transitions)
        expected = len(_expected(c, manifest, start, end))
        c.exec_driver_sql(
            """INSERT INTO demo_batch(run_id,seq,token,start_at,end_at,expected,state,payload_json)
              VALUES(?,?,?,?,?,?,'reserved',?)""",
            (run["id"], seq, token, start, end, expected, json.dumps(data)),
        )

    # Keep all externally visible instants offset-qualified, including nested objects.
    def external(item):
        return {k: iso(v) if k.endswith("_at") and type(v) is int else v for k, v in item.items()}

    return {
        **info,
        "seq": seq,
        "token": token,
        "expected": len(_expected(c, manifest, start, end)),
        "start_at": iso(start),
        "end_at": iso(end),
        "variant_digest": data["variant_digest"],
        "manifest": external(manifest),
        "scenarios": [external(s) for s in data["scenarios"]],
        "events": [external(e) for e in data["events"]],
    }


@router.post("/feed/next", dependencies=CREATE, response_model_exclude_none=True)
@requires(runs.EXECUTE)
def next_batch(request: Request, body: RunCommand) -> Reservation:
    return runs.write(request, body, reserve, permission=runs.EXECUTE)


def _batch(c, uid, body):
    permissions.require(c, uid, runs.EXECUTE).require_all(runs.groups(c))
    row = c.exec_driver_sql(
        "SELECT * FROM demo_batch WHERE run_id=? AND seq=? AND token=?",
        (body["run_id"], body["seq"], body["token"]),
    ).first()
    feed = runs.feed_row(c)
    if (
        not row
        or row.state == "committed"
        or row.start_at != feed["batch_to_at"]
        or row.seq != feed["batch_no"] + 1
        or runs.current(c)["version"] != body["expected_version"]
    ):
        raise Problem(409, "VERSION_CONFLICT")
    data = json.loads(row.payload_json)
    if data["expires"] <= now_ms() or data["owner"] != uid:
        raise Problem(409, "VERSION_CONFLICT")
    return row, data


def _slots(c, row, readings, gaps):
    from .fixtures import load_manifest

    try:
        if any(set(g) != {"component_signal_id", "observed_at"} for g in gaps):
            raise ValueError
        keys = [
            (r["component_signal_id"], parse_instant(r["observed_at"])) for r in [*readings, *gaps]
        ]
        if (
            len(keys) != row.expected
            or len(set(keys)) != len(keys)
            or set(keys) != _expected(c, load_manifest(c), row.start_at, row.end_at)
        ):
            raise ValueError
    except ValueError, KeyError, TypeError:
        raise Problem(
            422, "VALIDATION_FAILED", "Supply every reserved signal and time exactly once."
        ) from None


def stage_readings(c, uid, body):
    from .ingest import import_rows

    row, data = _batch(c, uid, body)
    gaps = body.get("gaps") or []
    readings = body["rows"]
    digest = body.get("digest")
    if not isinstance(digest, str) or len(digest) != 64:
        raise Problem(422, "VALIDATION_FAILED")
    _slots(c, row, readings, gaps)
    if payload_digest(data["variant_digest"], readings, gaps, data["required_statuses"]) != digest:
        raise Problem(409, "IDEMPOTENCY_MISMATCH")
    if row.state == "staged":
        if digest != row.digest or readings != data["readings"] or gaps != data["gaps"]:
            raise Problem(409, "IDEMPOTENCY_MISMATCH")
        return data["result"]
    result = import_rows(
        c,
        uid,
        readings,
        now=row.end_at,
        interval=(row.start_at, row.end_at),
        stage=True,
        queue=False,
    )
    if (
        result["duplicates"]
        or result["rejected_count"]
        or result["accepted_count"] != len(readings)
    ):
        raise Problem(409, "IDEMPOTENCY_MISMATCH")
    result.pop("rows")
    result.pop("statuses")
    data.update(result=result, readings=readings, gaps=gaps)
    c.exec_driver_sql(
        """UPDATE demo_batch SET state='staged',import_id=?,digest=?,received=?,missing=?,payload_json=?
        WHERE run_id=? AND seq=?""",
        (
            result["import_id"],
            digest,
            len(readings),
            len(gaps),
            json.dumps(data),
            row.run_id,
            row.seq,
        ),
    )
    return result


def stage_availability(c, uid, body):
    from .ingest import normalize_status

    row, data = _batch(c, uid, body)
    if row.state != "staged":
        raise Problem(409, "INVALID_TRANSITION")
    item = {key: body.get(key) for key in ("asset_id", "status", "observed_at", "note")}
    if item not in data["required_statuses"]:
        raise Problem(422, "VALIDATION_FAILED", "Status must match recorded work at this boundary.")
    normalize_status(c, uid, item, now=row.end_at)
    for existing in data["statuses"]:
        if existing == item:
            return data["result"]
        if (
            existing["asset_id"] == item["asset_id"]
            and existing["observed_at"] == item["observed_at"]
        ):
            raise Problem(409, "IDEMPOTENCY_MISMATCH")
    data["statuses"].append(item)
    data["statuses"].sort(key=data["required_statuses"].index)
    c.exec_driver_sql(
        "UPDATE demo_batch SET payload_json=? WHERE run_id=? AND seq=?",
        (json.dumps(data), row.run_id, row.seq),
    )
    return data["result"]


def _receipt(c, uid, seq, body, fingerprint):
    row = c.exec_driver_sql(
        "SELECT * FROM demo_batch WHERE run_id=? AND seq=? AND state='committed'",
        (body.run_id, seq),
    ).first()
    if row is None:
        return None
    payload = json.loads(row.payload_json)
    if row.token != body.token or payload["owner"] != uid:
        raise Problem(409, "VERSION_CONFLICT")
    if payload["fingerprint"] != fingerprint:
        raise Problem(409, "IDEMPOTENCY_MISMATCH")
    return payload["receipt"]


def acknowledge(c, uid, ctx, seq, body, fingerprint):
    from .ingest import import_rows

    row, data = _batch(c, uid, dict(body.model_dump(), seq=seq))
    if row.state != "staged":
        raise Problem(409, "INVALID_TRANSITION")
    if (body.import_id, body.digest, body.expected, body.received, body.missing, body.end_at) != (
        row.import_id,
        row.digest,
        row.expected,
        row.received,
        row.missing,
        row.end_at,
    ):
        raise Problem(409, "IDEMPOTENCY_MISMATCH")
    _slots(c, row, data["readings"], data["gaps"])
    if (
        row.received != len(data["readings"])
        or row.missing != len(data["gaps"])
        or data["variant_digest"]
        != commands.digest([runs.current(c)["script_digest"], runs.scenario_configs(c)])
        or payload_digest(data["variant_digest"], data["readings"], data["gaps"], data["statuses"])
        != row.digest
    ):
        raise Problem(409, "IDEMPOTENCY_MISMATCH")
    delayed = [s for s in data["statuses"] if parse_instant(s["observed_at"]) < row.start_at]
    if delayed:
        import_rows(c, uid, [], now=row.start_at, statuses=delayed, queue=False, actor=ctx)
    published = import_rows(
        c,
        uid,
        data["readings"],
        now=row.end_at,
        statuses=[s for s in data["statuses"] if s not in delayed],
        queue=False,
        interval=(row.start_at, row.end_at),
        import_id=row.import_id,
        actor=ctx,
    )
    if published["duplicates"] or published["rejected_count"]:
        raise Problem(409, "IDEMPOTENCY_MISMATCH")
    run = runs.current(c)
    cp = runs.checkpoint(run)
    cp.update(confirmed_at=row.end_at, batch_no=seq, processed_seq=seq - 1, updated_at=ctx.at)
    if data["carry_to"] > row.end_at:
        cp["carry_to"] = data["carry_to"]
    else:
        cp.pop("carry_to", None)
    pending = cp.pop("pending", None)
    c.exec_driver_sql(
        """UPDATE core_feed SET batch_no=?,batch_from_at=?,batch_to_at=?,items_sent=?,
        last_contact_real_at=?,batch_confirmed=1,version=version+1""",
        (seq, row.start_at, row.end_at, row.received, ctx.at),
    )
    c.exec_driver_sql("UPDATE demo_run SET version=version+1,checkpoint_json=?", (json.dumps(cp),))
    if pending:
        actor = pending["uid"]
        if set(permissions.scopes_for(c, actor).get(runs.CONTROL, [])) >= runs.groups(c):
            caller = history.Actor(
                actor, permissions.roles_for(c, actor), ctx.at, pending["correlation_id"], None
            )
            runs.apply_control(c, pending["action"], pending["params"], caller)
        else:
            runs.event(c, ctx, "feed.control_revoked", row.run_id)
    receipt = {
        "run_id": row.run_id,
        "committed_seq": seq,
        "version": runs.current(c)["version"],
        "clock": iso(row.end_at),
    }
    evidence = {
        "receipt": receipt,
        "fingerprint": fingerprint,
        "owner": uid,
        "variant_digest": data["variant_digest"],
        "gaps": data["gaps"],
        "statuses": len(data["statuses"]),
    }
    c.exec_driver_sql(
        "UPDATE demo_batch SET state='committed',payload_json=? WHERE run_id=? AND seq=?",
        (json.dumps(evidence), row.run_id, seq),
    )
    runs.event(
        c,
        ctx,
        "batch.committed",
        str(seq),
        details={
            "expected": row.expected,
            "received": row.received,
            "missing": row.missing,
            "digest": row.digest,
        },
    )
    enqueue(
        c,
        "pm.batch",
        {"seq": seq, "uid": uid, "start": row.start_at, "end": row.end_at},
        version=seq,
        run_id=row.run_id,
        dedupe_key=str(seq),
    )
    return receipt


@router.post("/feed/batches/{seq}/ack", dependencies=CREATE)
@requires(runs.EXECUTE)
def ack(request: Request, seq: int, body: Ack) -> Receipt:
    fp = commands.digest(
        [
            body.model_dump(mode="json"),
            sorted(request.query_params.multi_items()),
            body.expected_version,
            request.headers.get("if-match"),
        ]
    )
    return runs.write(
        request,
        body,
        lambda c, uid, ctx: acknowledge(c, uid, ctx, seq, body, fp),
        permission=runs.EXECUTE,
        permanent=lambda c, uid, hash_value: _receipt(c, uid, seq, body, hash_value),
    )


def _holds(c, cp, end):
    seen = set(cp.get("holds", []))
    current = set()
    selected = cp.get("selected_component")
    first = c.exec_driver_sql(
        """SELECT id FROM pm_alert WHERE visible_at<=? AND (? IS NULL OR component_id=?)
        ORDER BY visible_at,id LIMIT 1""",
        (end, selected, selected),
    ).scalar()
    if first:
        current.add("alert:" + first)
    for table, col in (
        ("pm_action_decision", "decided_at"),
        ("pm_booking", "start_at"),
        ("pm_job_completion", "downtime_end_at"),
    ):
        current.update(
            table + ":" + key
            for key in c.exec_driver_sql(f"SELECT id FROM {table} WHERE {col}<=?", (end,)).scalars()
        )
    cp["holds"] = sorted(current | seen)
    return bool(current - seen)


def processed(c, data, slices):
    from . import playback_repair
    from .pipeline import Prepared, prepare, publish
    from .quick_assessment import advance, selected_assets

    run = runs.current(c)
    cp = runs.checkpoint(run)
    if cp.get("processed_seq") != data["seq"] - 1:
        raise Problem(409, "VERSION_CONFLICT")
    publish(c, slices if isinstance(slices, Prepared) else prepare(c, slices, asset_ids=selected_assets(cp)))
    cp["processed_seq"] = data["seq"]
    ctx = history.Actor(
        data["uid"], permissions.roles_for(c, data["uid"]), now_ms(), str(uuid4()), None
    )
    holds = _holds(c, cp, data["end"]) and runs.feed_row(c)["pause_points_on"]
    if demo := cp.get("quick_assessment"):
        if not demo.get("finished_at"):
            advance(c, demo, data["end"], ctx)
            holds = False
        elif demo.get("manual_repair") and playback_repair.advance(c, demo, data["end"], ctx):
            holds = False
    playback = cp.get("playback", {})
    # Publish the interval and its intervention boundary in one transaction.
    # No extra reservation can pass a decision point while the presenter reads it.
    if playback.get("state") == "running":
        check = playback.get("hold_each")
        if check and playback["phase"] == "Warning":
            deadline = c.exec_driver_sql(
                "SELECT act_by_date FROM pm_alert WHERE id=?",
                (playback["facts"]["alert_id"],),
            ).scalar()
            # While the evidence is still accumulating the worker can keep
            # processing. Pause at the first supported planning checkpoint.
            check = deadline and (
                playback["journey"] != "J1" or "2026-06-11" <= deadline <= "2026-06-15"
            )
        holds = holds or check or data["end"] >= cp.get("next_action_at", 2**63 - 1)
    if playback.pop("hold_reserved", False) or holds:
        runs.apply_control(c, "pause", {}, ctx)
    c.exec_driver_sql("UPDATE demo_run SET checkpoint_json=?", (json.dumps(cp),))
    runs.event(c, ctx, "batch.processed", str(data["seq"]))
    runs.notice(c, "condition", run["id"])


def batch_handler(path=None):
    def compute(d):
        from aimi.core import db

        from .pipeline import prepare
        from .quick_assessment import selected_assets

        slices = [min(t + runs.HOUR, d["end"]) for t in range(d["start"], d["end"], runs.HOUR)]
        if not path:
            return slices
        with db.connect(path) as c:
            c.exec_driver_sql("BEGIN")
            cp = runs.checkpoint(runs.current(c))
            return prepare(c, slices, asset_ids=selected_assets(cp))

    return Handler(
        lambda c, data: runs.feed_row(c)["batch_no"],
        compute,
        processed,
    )
