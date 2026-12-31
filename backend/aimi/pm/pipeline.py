"""Lease-fenced reassessment. Pure fits can run before taking the writer lock."""

import json
from collections.abc import Callable
from dataclasses import dataclass

from aimi.core import commands, db, history
from aimi.core.errors import Problem
from aimi.worker.queue import Handler, current_run, enqueue

from . import anomalies, condition, demo_mode, evidence, forecast_history
from .equipment_api import now


@dataclass(frozen=True)
class Stages:
    """Tests may substitute the ordered transactional consumers as a unit."""

    recommendation: Callable | None = None
    urgency: Callable | None = None
    schedule_review: Callable | None = None
    verification: Callable | None = None


@dataclass
class Prepared:
    frames: list
    asset_ids: list | None
    versions: dict
    config: tuple
    plans: dict
    zones: dict
    run_id: str | None
    inference: tuple


def enqueue_asset(c, aid):
    data = {"asset_id": aid}
    return enqueue(
        c,
        "pm.reassess_component",
        data,
        version=condition.input_version(c, data),
        run_id=current_run(c),
        dedupe_key=aid,
    )


def _pending(c, aid):
    # Queued work may coalesce. Consume every intervening manual import, never
    # only the last batch. Seed and committed feed slices have separate cutoffs.
    return [
        r[0]
        for r in c.exec_driver_sql(
            """SELECT json_extract(new_json,'$.import_id')
        FROM core_audit_event WHERE object_type='asset' AND object_id=? AND action='equipment.import'
          AND json_extract(new_json,'$.manual')=1 AND seq>coalesce((
            SELECT json_extract(new_json,'$.version') FROM core_audit_event WHERE
            object_type='asset_reassessment' AND object_id=? ORDER BY seq DESC LIMIT 1),0)""",
            (aid, aid),
        )
    ]


def _events(c, cid, imports, at):
    if not imports:
        return []
    return list(
        c.exec_driver_sql(
            """SELECT DISTINCT o.observed_at FROM pm_component_signal s
        JOIN pm_observation o ON o.component_signal_id=s.id WHERE s.component_id=? AND
        o.observed_at<=? AND o.received_at<=? AND o.import_batch_id IN (SELECT value FROM json_each(?))
        ORDER BY o.observed_at""",
            (cid, at, at, json.dumps(imports)),
        ).scalars()
    )


def prepare(c, slices, *, asset_ids=None, manual=False):
    """Build bounded chronological windows using only visible evidence."""
    config = condition.configuration(c)
    limits = evidence.limits(c)
    by_time = {t: [] for t in slices}
    frames = []
    versions = {}
    plans = {}
    zones = {}
    pending = {}
    for m in evidence.components(c, asset_ids):
        aid = m.asset_id
        if aid not in plans:
            versions[aid] = condition.input_version(c, {"asset_id": aid})
            plans[aid] = forecast_history.plans(c, aid)
            zones[aid] = m.timezone
            pending[aid] = _pending(c, aid) if manual else []
        incoming = _events(c, m.component_id, pending[aid], slices[-1])
        start = incoming[0] if incoming else slices[0] - evidence.HOUR
        source = evidence.Source(c, m, config, limits, start, slices[-1])
        if incoming:
            changed = sorted(
                {
                    r["observed_at"]
                    for s in source.signals
                    for r in s.rows
                    if start <= r["observed_at"] <= slices[-1]
                }
            )
            final_epoch = max(
                (r["context"].get("epoch", 1) for s in source.signals for r in s.rows), default=1
            )
            for through in changed:
                if through == slices[-1]:
                    continue
                packet = source.packet(through, slices[-1], historical=True)
                packet["historical"] = packet["epoch"] != final_epoch or (
                    m.trend_start_at is not None and through < m.trend_start_at
                )
                by_time[slices[-1]].append(packet)
        for at in slices:
            by_time[at].append(source.packet(at, at))
    for at, packets in sorted(by_time.items()):
        packets.sort(key=lambda p: (p["observed_at"], p["component_id"]))
        frames.append((at, packets))
    from . import runtime

    evidence.fill_formulas(frames)
    runtime.prime(c, frames)
    return Prepared(
        frames, asset_ids, versions, config, plans, zones, current_run(c), demo_mode.selected(c)
    )


def snapshot(path, slices, *, asset_ids=None, manual=False):
    with db.connect(path) as c:
        c.exec_driver_sql("BEGIN")
        return prepare(c, slices or [now(c)], asset_ids=asset_ids, manual=manual)


def _decision(c, packet, decide, inference):
    cid = packet["component_id"]
    model = (
        None
        if inference[0] == "synthetic_fallback"
        else c.exec_driver_sql(
            """SELECT id,activated_at,json_extract(training_json,'$.candidate_digest') AS bundle FROM pm_model_version WHERE status='active'
                  AND component_type_id=? AND profile_id=?""",
            (packet["component_type_id"], packet["profile_id"]),
        ).first()
    )
    stamp = None
    if model:
        from aimi.ml.artifacts import fingerprint as file_state

        from .registry import home

        try:
            stamp = file_state(home(c), model.bundle)
        except ValueError, OSError, TypeError:
            stamp = "unavailable"
    fingerprint = commands.digest(
        [
            packet["epoch"],
            packet["revision"],
            packet["trend_start_at"],
            (tuple(model), stamp) if model else None,
            [
                (ch["signal_id"], ch["freshness"], [s["id"] for s in ch["samples"][-72:]])
                for ch in packet["channels"]
            ],
            packet["formula"]["threshold_id"],
            packet["gap"],
            *([inference] if inference[0] else []),
        ]
    )
    old = c.exec_driver_sql(
        """SELECT new_json FROM core_audit_event WHERE object_type='component'
        AND object_id=? AND action='assessment.publish' ORDER BY seq DESC LIMIT 1""",
        (cid,),
    ).scalar()
    prior = json.loads(old) if old else {}
    if prior.get("fingerprint") == fingerprint:
        return prior["decision"]
    decision = decide(c, packet)
    # Retain enough to review approaching dates without resubmitting an ML checkpoint.
    saved = {
        k: decision.get(k)
        for k in (
            "model_result_id",
            "signal_id",
            "method",
            "issued_at",
            "issued_usage",
            "hours",
            "reason",
            "warnings",
            "evidence_ids",
            "q",
            "demo_mode",
            "demo_mode_version",
        )
    }
    history.record(
        c,
        history.system(),
        "assessment.publish",
        "component",
        cid,
        group=packet["asset_group_id"],
        after={"fingerprint": fingerprint, "decision": saved},
    )
    return decision


def publish(c, work, *, stages=Stages(), decide=None, manual=False):
    if decide is None:
        from .runtime import decide
    if (
        current_run(c) != work.run_id
        or demo_mode.selected(c) != work.inference
        or any(
            condition.input_version(c, {"asset_id": aid}) != version
            for aid, version in work.versions.items()
        )
    ):
        raise Problem(409, "VERSION_CONFLICT")
    for at, packets in work.frames:
        active = {}
        effects = []
        for packet in packets:
            cid = packet["component_id"]
            if packet.get("historical"):
                history.record(
                    c,
                    history.system(),
                    "assessment.historical",
                    "component",
                    cid,
                    group=packet["asset_group_id"],
                    after={
                        k: packet[k]
                        for k in ("observed_at", "cutoff", "epoch", "statistical", "formula")
                    },
                    notify=False,
                )
                continue
            decision = _decision(c, packet, decide, work.inference)
            active[cid] = anomalies.publish(c, packet, decision, set(packet["clear_groups"]))
            aid = packet["asset_id"]
            key, changed = forecast_history.publish(
                c, packet, decision, work.plans[aid], work.zones[aid]
            )
            if stages == Stages():
                # A second delayed observation can refine the same episode in this
                # transaction. Capture the first visible warning before advancing.
                from . import alerts, bookings, reviews, verification

                alerts.publish(c, packet, decision, key, changed)
                if packet["formula"].get("observed_limit"):
                    reviews.measured(c, packet)
                if changed:
                    bookings.review(c, history.system(), "forecast", component_id=cid)
                verification.publish(c, packet, decision, key, changed)
            else:
                effects.append((packet, decision, key, changed))
        condition.rebuild(
            c,
            at,
            asset_ids=work.asset_ids,
            config=work.config,
            warnings=tuple(w for groups in active.values() for w in groups),
        )
        for packet, decision, key, changed in effects:
            for stage in (
                stages.recommendation,
                stages.urgency,
                stages.schedule_review,
                stages.verification,
            ):
                if stage is not None:
                    stage(c, packet, decision, key, changed)
    if manual:
        for aid, version in work.versions.items():
            history.record(
                c,
                history.system(),
                "reassessment.complete",
                "asset_reassessment",
                aid,
                after={"version": version},
                notify=False,
            )


def reassess(c, aid, at, *, stages=Stages(), decide=None):
    """Entry point for usage, late reports and completion workflows owning the transaction."""
    publish(
        c, prepare(c, [at], asset_ids=[aid], manual=True), stages=stages, decide=decide, manual=True
    )


def handler(path=None, *, stages=Stages()):
    def compute(data):
        if path:
            return snapshot(path, None, asset_ids=[data["asset_id"]], manual=True)
        return None

    def commit(c, data, result):
        work = result or prepare(c, [now(c)], asset_ids=[data["asset_id"]], manual=True)
        publish(c, work, manual=True, stages=stages)

    return Handler(condition.input_version, compute, commit)
