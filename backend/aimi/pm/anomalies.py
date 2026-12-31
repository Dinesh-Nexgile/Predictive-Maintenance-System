"""Transactional PM-F02 episodes and append-only decision history."""

import json
from itertools import groupby
from uuid import uuid4

from aimi.core import history
from aimi.core.clock import iso

from .assessment import RANK, WarningEvidence


def _details(raw):
    data = json.loads(raw)
    return data if isinstance(data, dict) else {"signal_ids": data}


def view(c, row):
    events = []
    for event in c.exec_driver_sql(
        "SELECT * FROM pm_anomaly_history WHERE anomaly_id=? ORDER BY occurred_at,rowid", (row.id,)
    ):
        data = _details(event.signals_json)
        events.append(
            {
                "id": event.id,
                "occurred_at": iso(event.occurred_at),
                "change": event.change,
                "severity": event.severity,
                "deviation": event.deviation,
                "method": data.get("method", row.method),
                "signal_ids": data.get("signal_ids", []),
                "epoch": data.get("epoch", 1),
                "model_result_id": data.get("model_result_id", row.model_result_id),
            }
        )
    for key, raw in c.exec_driver_sql(
        """SELECT seq,new_json FROM core_audit_event WHERE object_type='anomaly'
             AND object_id=? AND action='anomaly.confirmed' ORDER BY seq""",
        (row.id,),
    ):
        events.append({"id": "confirmation-" + str(key), **json.loads(raw)["event"]})
    events.sort(key=lambda event: event["occurred_at"])
    return {
        "id": row.id,
        "component_id": row.component_id,
        "asset_id": row.asset_id,
        "issue_group": row.issue_group,
        "status": row.status,
        "severity": row.severity,
        "change_began_at": iso(row.change_began_at),
        "detected_at": iso(row.detected_at),
        "deviation": row.deviation,
        "method": row.method,
        "model_result_id": row.model_result_id,
        "signal_ids": _details(row.signals_json).get("signal_ids", []),
        "history": events,
    }


def _transition(c, packet, key, action, severity, deviation, data, make_id):
    at = packet["cutoff"]
    if action != "confirmed":
        c.exec_driver_sql(
            "INSERT INTO pm_anomaly_history VALUES(?,?,?,?,?,?,?)",
            (str(make_id()), key, at, action, severity, deviation, json.dumps(data)),
        )
    event = {
        "occurred_at": iso(at),
        "change": action,
        "severity": severity,
        "deviation": deviation,
        **{field: data[field] for field in ("signal_ids", "method", "epoch", "model_result_id")},
    }
    history.record(
        c,
        history.system(),
        "anomaly." + action,
        "anomaly",
        key,
        group=packet["asset_group_id"],
        after={"event": event},
    )


def _write(c, packet, decision, group, sources, existing, make_id, corroboration=()):
    old = _details(existing.signals_json) if existing else {}
    old_methods = set(old.get("methods", [])) if old.get("epoch") == packet["epoch"] else set()
    # A classifier score is not a normalized distance. At equal severity use
    # the measured statistical deviation, keeping model scores on their result.
    strongest = max(sources, key=lambda w: (RANK[w["severity"]], w["method"] == "formula"))
    methods = {s["method"] for s in sources} | set(corroboration)
    method = next(iter(sorted(methods - old_methods)), strongest["method"])
    severity = strongest["severity"]
    deviation = strongest["deviation"] if strongest["method"] == "formula" else 0.0
    oid = strongest["operating_condition_id"]
    data = {
        "epoch": packet["epoch"],
        "methods": sorted(old_methods | methods),
        "method": method,
        "signal_ids": sorted({sid for s in sources for sid in s["signal_ids"]}),
        "observed_at": strongest["observed_at"],
        "model_result_id": decision["model_result_id"],
        "operating_condition_id": oid,
    }
    if not existing:
        # A sweep or usage revision can reuse exactly the boundary the planner
        # has already closed. Only later evidence can start a recurrence.
        if c.exec_driver_sql(
            """SELECT 1 FROM pm_anomaly n JOIN pm_alert l ON l.anomaly_id=n.id
             WHERE n.component_id=? AND n.issue_group=? AND n.status='resolved'
             AND json_extract(l.urgency_reasons_json,'$.assessment_id')=?""",
            (packet["component_id"], group, decision["model_result_id"]),
        ).first():
            return
        key = str(make_id())
        origin = min(
            sources, key=lambda s: (s.get("confirmed_at") or packet["cutoff"], s["method"])
        )
        data["method"] = origin["method"]
        c.exec_driver_sql(
            """INSERT INTO pm_anomaly(id,component_id,issue_group,status,severity,
             change_began_at,detected_at,deviation,signals_json,operating_condition_id,method,model_result_id)
             VALUES(?,?,?,'active',?,?,?,?,?,?,?,?)""",
            (
                key,
                packet["component_id"],
                group,
                severity,
                origin["change_began_at"],
                packet["cutoff"],
                deviation,
                json.dumps(data),
                oid,
                origin["method"],
                decision["model_result_id"],
            ),
        )
        action = "opened"
    else:
        key = existing.id
        before = (RANK[existing.severity], existing.deviation)
        after = (RANK[severity], deviation)
        if existing.status == "inactive" or old.get("epoch", 1) != packet["epoch"]:
            action = "reactivated"
        elif methods - old_methods and before[0] == after[0]:
            action = "confirmed"
        elif before != after:
            action = "worsened" if after > before else "improved"
        elif (
            methods - old_methods
            or data["signal_ids"] != old.get("signal_ids")
            or group != existing.issue_group
        ):
            action = "confirmed"
        else:
            return
        c.exec_driver_sql(
            """UPDATE pm_anomaly SET issue_group=?,status='active',severity=?,deviation=?,
             signals_json=?,operating_condition_id=? WHERE id=?""",
            (group, severity, deviation, json.dumps(data), oid, key),
        )
    _transition(c, packet, key, action, severity, deviation, data, make_id)


def publish(c, packet, decision, clear, *, make_id=uuid4):
    """Merge evidence without changing an episode's first detector or opening result ID."""
    cid = packet["component_id"]
    rows = c.exec_driver_sql(
        """SELECT * FROM pm_anomaly WHERE component_id=? AND status<>'resolved'
        ORDER BY detected_at,id""",
        (cid,),
    ).all()
    existing = {row.issue_group: row for row in rows}
    statistical = packet["statistical"]
    if decision.get("demo_mode") == "trained_models" and statistical:
        from .detection import detect

        statistical, _ = detect(packet["channels"], observed_only=True)
    evidence = [*statistical, *decision.get("warnings", [])]
    evidence = [{"method": "formula", **w} for w in evidence]

    def key(w):
        return w["issue_group"]

    grouped = {group: list(items) for group, items in groupby(sorted(evidence, key=key), key)}
    if "unclassified" in grouped:
        drivers = {sid for w in grouped["unclassified"] for sid in w["signal_ids"]}
        # A new novelty signal corroborates an already-supported driver. Avoid
        # a second episode on the same channel, including simultaneous onset.
        for group in [*grouped, *existing]:
            if group == "unclassified":
                continue
            prior = existing.get(group)
            overlaps = bool(
                prior
                and prior.status == "active"
                and _details(prior.signals_json).get("epoch") == packet["epoch"]
                and drivers.intersection(_details(prior.signals_json)["signal_ids"])
            )
            if overlaps or any(
                drivers.intersection(w["signal_ids"]) for w in grouped.get(group, [])
            ):
                grouped.setdefault(group, []).extend(grouped.pop("unclassified"))
                break
    # A later supported interpretation of the same channel refines the first episode.
    unknown = existing.get("unclassified")
    corroboration = {}
    if unknown and _details(unknown.signals_json).get("epoch") == packet["epoch"]:
        drivers = set(_details(unknown.signals_json)["signal_ids"])
        for group, items in list(grouped.items()):
            if group == "unclassified" or not any(
                drivers.intersection(w["signal_ids"]) for w in items
            ):
                continue
            items.extend(grouped.pop("unclassified", []))
            target = existing.get(group)
            if not target:
                existing[group] = existing.pop("unclassified")
            elif _details(target.signals_json).get("epoch", 1) == packet["epoch"]:
                # Two previously independent drivers now have one supported
                # interpretation. Resolve the duplicate before renaming either
                # episode so the partial unique indexes hold throughout.
                from .alerts import merge

                existing[group] = merge(c, packet, unknown, target)
                other = target if existing[group].id == unknown.id else unknown
                corroboration[group] = _details(other.signals_json).get("methods", [other.method])
                existing.pop("unclassified")
            break
    for group, sources in grouped.items():
        _write(
            c,
            packet,
            decision,
            group,
            sources,
            existing.get(group),
            make_id,
            corroboration.get(group, ()),
        )
    for group, row in existing.items():
        if group in grouped or row.status == "inactive":
            continue
        data = _details(row.signals_json)
        reset = data.get("epoch", 1) != packet["epoch"]
        recovered = group in clear
        if group == "unclassified":
            # Joint evidence can span independent groups. A clean channel in just one
            # of those groups is insufficient to clear a multi-channel inspection.
            recovered_ids = {
                ch["signal_id"] for ch in packet["channels"] if ch["issue_group"] in clear
            }
            affected = set(data.get("signal_ids", []))
            recovered = bool(affected) and not packet["gap"] and affected <= recovered_ids
        if not reset and not recovered:
            continue
        data.update(model_result_id=decision["model_result_id"], epoch=packet["epoch"])
        c.exec_driver_sql(
            "UPDATE pm_anomaly SET status='inactive',signals_json=? WHERE id=?",
            (json.dumps(data), row.id),
        )
        _transition(c, packet, row.id, "inactive", row.severity, row.deviation, data, make_id)
    active = []
    for row in c.exec_driver_sql(
        """SELECT * FROM pm_anomaly WHERE component_id=? AND status='active'
                  ORDER BY issue_group""",
        (cid,),
    ):
        data = _details(row.signals_json)
        if data.get("epoch", 1) != packet["epoch"]:
            continue
        if packet["gap"] and row.issue_group not in grouped:
            continue  # PM-F01 keeps the previous adverse evidence as last known.
        active.append(
            WarningEvidence(
                cid,
                packet["epoch"],
                data.get("observed_at", row.detected_at),
                "model" if row.method == "model" else "statistical",
                row.severity,
                row.deviation,
            )
        )
    return active
