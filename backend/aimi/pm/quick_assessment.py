"""A bounded synthetic drift demonstration using the normal assessment worker."""

import json
from typing import Literal
from uuid import uuid4

from pydantic import Field

from aimi.core.clock import iso
from aimi.core.errors import Problem
from aimi.core.wire import Instant, Output, RunCommand
from aimi.feed.simulation import validate_scenario

from . import demo_mode, playback_repair

Domain = Literal["land", "factory", "air", "marine"]
TARGETS = {
    "land": ("LV-07", "L01"),
    "factory": ("M-01", "M01"),
    "air": ("A-04", "A04"),
    "marine": ("N-01", "N03"),
}


class QuickStart(RunCommand):
    domain: Domain | None = None


class LoadDataset(RunCommand):
    domain: Domain


class QuickAssessmentView(Output):
    component_id: str
    asset_id: str
    tag: str
    component: str
    domain: str
    signal: str
    status: Literal["running", "paused", "complete", "limit_reached", "insufficient_evidence"]
    started_at: Instant
    finished_at: Instant | None = None
    alert_id: str | None = None
    finding: str | None = None
    detection_method: str | None = None
    detection_seconds: float | None = None
    life_hours: float | None = None
    estimate_method: str | None = None
    estimate_seconds: float | None = None
    repair: playback_repair.RepairView | None = None
    dataset_repairs: list[playback_repair.RepairView] = Field(default_factory=list)


def selected_assets(checkpoint):
    record = checkpoint.get("quick_assessment", {})
    if record.get("manual_repair"):
        if record.get("repair_boundary"):
            return [record.get("repair_asset_id", record["asset_id"])]
        if not record.get("finished_at"):
            return [record["asset_id"]]
    return None


def view(c, record, feed_state, groups):
    start = record["started_at"]
    finished = record.get("finished_at")
    detection = record.get("detected_at")
    return {
        **{
            key: record[key]
            for key in ("component_id", "asset_id", "tag", "component", "domain", "signal")
        },
        "status": record.get("status", feed_state),
        "started_at": iso(start),
        "finished_at": iso(finished) if finished is not None else None,
        "alert_id": record.get("alert_id"),
        "finding": record.get("finding"),
        "detection_method": record.get("detection_method"),
        "life_hours": record.get("life_hours"),
        "estimate_method": record.get("estimate_method"),
        "detection_seconds": (detection - start) / 1000 if detection is not None else None,
        "estimate_seconds": (record.get("estimated_at", finished) - start) / 1000
        if record.get("life_hours") is not None
        else None,
        "repair": playback_repair.view(c, record) if record.get("manual_repair") else None,
        "dataset_repairs": playback_repair.dataset_jobs(c, record, groups)
        if record.get("manual_repair") and finished is not None else [],
    }


def _paused_checkpoint(c):
    from . import runs

    run, feed = runs.current(c), runs.feed_row(c)
    checkpoint = runs.checkpoint(run)
    if (
        feed["state"] != "paused"
        or runs.owned(c)
        or checkpoint.get("pending")
        or checkpoint.get("processed_seq", 0) != feed["batch_no"]
        or checkpoint.get("playback", {}).get("state") == "running"
    ):
        raise Problem(
            409, "INVALID_TRANSITION", "Pause and wait for the current interval to finish."
        )
    return run, feed, checkpoint


def load_dataset(c, uid, actor, domain):
    from . import runs

    run, _, checkpoint = _paused_checkpoint(c)
    previous = checkpoint.get("quick_assessment")
    if previous and (not previous.get("finished_at") or playback_repair.in_progress(c, previous)):
        raise Problem(
            409, "INVALID_TRANSITION", "Finish the current simulation before loading a dataset."
        )
    if not c.exec_driver_sql(
        "SELECT 1 FROM pm_asset WHERE asset_class=? AND in_scope=1 LIMIT 1", (domain,)
    ).first():
        raise Problem(
            409, "INVALID_TRANSITION", "Open the All equipment workspace to load this dataset."
        )
    if checkpoint.get("loaded_dataset") != domain:
        checkpoint["loaded_dataset"] = domain
        c.exec_driver_sql(
            "UPDATE demo_run SET checkpoint_json=?,version=version+1", (json.dumps(checkpoint),)
        )
        runs.event(c, actor, "dataset.loaded", run["id"], details={"domain": domain})
    return runs.view(c, uid)


def clear_playback(c, actor):
    from . import runs

    run = runs.current(c)
    checkpoint = runs.checkpoint(run)
    record = checkpoint.pop("quick_assessment", None)
    loaded = checkpoint.pop("loaded_dataset", None)
    if record is None and loaded is None:
        return
    if record:
        speed = record.get("repair_previous_speed") if record.get("repair_boundary") else None
        if not record.get("finished_at"):
            speed = record["previous_speed"]
        if speed is not None:
            runs.apply_control(c, "pause", {}, actor)
            runs.apply_control(c, "speed", {"speed": speed}, actor)
        scenario = record["scenario_id"]
        state = c.exec_driver_sql(
            "SELECT state FROM demo_scenario WHERE id=?", (scenario,)
        ).scalar()
        if state in ("ready", "running", "paused"):
            runs.apply_control(c, "stop", {"scenario_id": scenario}, actor)
        if checkpoint.get("selected_component") == record["component_id"]:
            checkpoint.pop("selected_component", None)
    c.exec_driver_sql(
        "UPDATE demo_run SET checkpoint_json=?,version=version+1", (json.dumps(checkpoint),)
    )
    runs.event(c, actor, "feed.playback_refreshed", run["id"])


def start(c, uid, actor, domain=None):
    from . import fixtures, runs
    from .subsystems import SPECIAL

    run, feed, checkpoint = _paused_checkpoint(c)
    if (
        domain is None
        and run["fixture"] != fixtures.ALL_EQUIPMENT
        and not checkpoint.get("quick_assessment")
    ):
        raise Problem(409, "INVALID_TRANSITION", "Choose an equipment dataset before starting.")
    if previous := checkpoint.get("quick_assessment"):
        if not previous.get("finished_at"):
            if domain and previous["domain"] != domain:
                raise Problem(
                    409,
                    "INVALID_TRANSITION",
                    "Finish the current simulation before changing datasets.",
                )
            runs.apply_control(c, "start", {}, actor)
            return runs.view(c, uid)
        if playback_repair.in_progress(c, previous):
            raise Problem(
                409, "INVALID_TRANSITION", "Finish verification for the current repair first."
            )
        if previous.get("manual_repair"):
            runs.apply_control(c, "stop", {"scenario_id": previous["scenario_id"]}, actor)

    manifest = fixtures.load_manifest(c)
    if demo_mode.selected(c)[0] != "trained_models":
        raise Problem(409, "INVALID_TRANSITION", "Select Trained models to start this assessment.")
    used = {
        item["component_id"]
        for item in runs.scenario_configs(c, include_ready=True)
        if item.get("stop_at", item["start_at"] + 1) > item["start_at"]
    }
    active = set(
        c.exec_driver_sql("SELECT profile_id FROM pm_model_version WHERE status='active'").scalars()
    )
    tag, profile = TARGETS[domain or "factory"]
    if domain:
        asset_ids = set(
            c.exec_driver_sql(
                "SELECT id FROM pm_asset WHERE asset_class=? AND in_scope=1", (domain,)
            ).scalars()
        )
        eligible = [item for item in manifest["components"] if item["asset_id"] in asset_ids]
    else:
        eligible = [item for item in manifest["components"] if item["code"] in ("M01", "L01")]
    candidates = sorted(
        eligible,
        key=lambda item: (
            (item["tag"], item["code"]) != (tag, profile),
            item["code"] in SPECIAL,
            item["tag"],
            item["code"],
        ),
    )
    target = next(
        (
            item
            for item in candidates
            if item["tag"] != "LV-05"
            and item["component_id"] not in used
            and item["profile_id"] in active
        ),
        None,
    )
    if target is None:
        if domain and not candidates:
            raise Problem(
                409, "INVALID_TRANSITION", "Load the All equipment workspace to use this dataset."
            )
        raise Problem(
            409, "INVALID_TRANSITION", "A qualified model and a fresh demo component are required."
        )

    channel = next(signal["code"] for signal in target["signals"] if signal["slot"] == "primary")
    start = feed["batch_to_at"]
    config = validate_scenario(
        manifest,
        {
            "component_id": target["component_id"],
            "profile_id": target["profile_id"],
            "code": "S05",
            "variant": "directional",
            "channels": [channel],
            "days": 14 if domain == "marine" else 7,
            "severity": 1 if domain is not None else 2,
            "start_at": start,
            "state": "ready",
        },
    )
    component = c.exec_driver_sql(
        """SELECT p.name, a.asset_class, a.asset_group_id FROM pm_component p
           JOIN pm_asset a ON a.id=p.asset_id WHERE p.id=? AND a.in_scope=1""",
        (target["component_id"],),
    ).one()
    scenario = str(uuid4())
    c.exec_driver_sql(
        """INSERT INTO demo_scenario
           (id,run_id,component_id,profile_id,code,days,severity,channels_json,start_at,state)
           VALUES(?,?,?,?,?,?,?,?,?,'ready')""",
        (
            scenario,
            run["id"],
            target["component_id"],
            target["profile_id"],
            config["code"],
            config["days"],
            config["severity"],
            json.dumps(config["channels"]),
            start,
        ),
    )
    checkpoint["quick_assessment"] = {
        "scenario_id": scenario,
        "component_id": target["component_id"],
        "asset_id": target["asset_id"],
        "tag": target["tag"],
        "component": component.name,
        "domain": component.asset_class,
        "signal": {"T": "Temperature", "P": "Pressure", "V": "Vibration"}.get(channel, channel),
        "group_id": component.asset_group_id,
        "started_at": actor.at,
        "synthetic_start": start,
        "previous_speed": feed["speed"],
        "manual_repair": domain is not None,
    }
    if domain is not None:
        checkpoint["loaded_dataset"] = domain
    c.exec_driver_sql("UPDATE demo_run SET checkpoint_json=?", (json.dumps(checkpoint),))
    runs.event(
        c,
        actor,
        "scenario.create",
        scenario,
        affected=[component.asset_group_id],
        details={
            "variant": config["variant"],
            "channels": config["channels"],
            "profile_id": target["profile_id"],
            "component_id": target["component_id"],
        },
    )
    runs.apply_control(c, "speed", {"speed": 4}, actor)
    runs.apply_control(c, "start", {"scenario_id": scenario}, actor)
    return runs.view(c, uid)


def advance(c, record, end, actor):
    """Record actual publication times and hold the first usable result on screen."""
    from . import runs

    component = record["component_id"]
    start = record["synthetic_start"]
    scenario_state = c.exec_driver_sql(
        "SELECT state FROM demo_scenario WHERE id=?", (record["scenario_id"],)
    ).scalar_one()
    alert = c.exec_driver_sql(
        """SELECT l.id, l.first_identified_at, l.urgency, n.issue_group, n.method
           FROM pm_alert l JOIN pm_anomaly n ON n.id=l.anomaly_id
           WHERE l.component_id=? AND l.first_identified_at>=?
           ORDER BY l.first_identified_at,l.id LIMIT 1""",
        (component, start),
    ).first()
    if alert and not record.get("alert_id"):
        record.update(
            alert_id=alert.id,
            finding=alert.issue_group,
            detection_method=alert.method,
            detected_at=actor.at,
        )

    life = (
        c.exec_driver_sql(
            """SELECT method,remaining_expected FROM pm_forecast
           WHERE component_id=? AND issued_at>=? AND status='available' AND remaining_expected>0
           ORDER BY issued_at,version_no LIMIT 1""",
            (component, alert.first_identified_at),
        ).first()
        if alert
        else None
    )
    if life is not None and not record.get("life_hours"):
        record.update(
            life_hours=life.remaining_expected, estimate_method=life.method, estimated_at=actor.at
        )
    expired = scenario_state == "stopped" or end >= start + 72 * runs.HOUR
    awaiting_action = (
        record.get("manual_repair")
        and alert
        and alert.urgency != "urgent"
        and not expired
        and not c.exec_driver_sql(
            "SELECT failure_mode_id FROM pm_recommendation WHERE alert_id=? ORDER BY version_no DESC LIMIT 1",
            (alert.id,),
        ).scalar()
    )
    if record.get("life_hours") is not None and not awaiting_action:
        record["status"] = "complete"
    elif c.exec_driver_sql(
        "SELECT 1 FROM pm_forecast WHERE component_id=? AND issued_at>=? AND status='available' AND remaining_expected=0 LIMIT 1",
        (component, start),
    ).first():
        record["status"] = "limit_reached"
    elif expired:
        record["status"] = "insufficient_evidence"
    else:
        return False

    record["finished_at"] = actor.at
    runs.apply_control(c, "pause", {}, actor)
    runs.apply_control(c, "speed", {"speed": record["previous_speed"]}, actor)
    if scenario_state != "stopped" and (not record.get("manual_repair") or not alert):
        runs.apply_control(c, "stop", {"scenario_id": record["scenario_id"]}, actor)
    return True
