"""One observation-ordered source for statistical, model and verification consumers."""

import json
from bisect import bisect_right
from dataclasses import asdict

from . import detection, forecasting
from .assessment import freshness, limit_minutes
from .condition import PROFILE_JOIN

HOUR = 3_600_000


def components(c, asset_ids):
    where = " WHERE a.id IN (SELECT value FROM json_each(?))" if asset_ids else ""
    return c.exec_driver_sql(
        f"""SELECT m.id AS component_id,m.asset_id,m.component_type_id,
       m.trend_start_at,a.asset_class,a.asset_group_id,t.code AS profile,d.id AS profile_id,
       d.revision,d.config_json,s.timezone FROM pm_component m JOIN pm_asset a ON a.id=m.asset_id
       JOIN pm_site s ON s.id=a.site_id JOIN pm_component_type t ON t.id=m.component_type_id
       {PROFILE_JOIN} {where} ORDER BY m.id""",
        (json.dumps(asset_ids),) if asset_ids else (),
    ).all()


def limits(c):
    return {
        (r.component_type_id, r.signal_type_id, r.operating_condition_id, r.version_no): {
            "threshold_id": r.id,
            "threshold_version": r.version_no,
            "threshold": r.threshold,
            "lead_time_days": r.lead_time_days,
            "direction": r.direction,
        }
        for r in c.exec_driver_sql("SELECT * FROM pm_maintenance_threshold")
    }


def _read(c, sid, start, end):
    # The working set contains all hours being processed, the latest row even
    # if stopped, and the preceding 100 comparable readings. Use the unique
    # signal/time index so a long-running feed does not rescan its entire past.
    return c.exec_driver_sql(
        """SELECT * FROM (
          SELECT * FROM pm_observation WHERE component_signal_id=? AND observed_at>=?
          AND observed_at<=? AND received_at<=? UNION ALL SELECT * FROM (
            SELECT * FROM pm_observation WHERE component_signal_id=? AND observed_at<?
            AND received_at<=? AND (json_extract(context_json,'$.state')='steady' OR id=(
                 SELECT id FROM pm_observation WHERE component_signal_id=? AND observed_at<?
                 AND received_at<=? ORDER BY observed_at DESC LIMIT 1))
            ORDER BY observed_at DESC LIMIT 101))
          ORDER BY observed_at""",
        (sid, start, end, end, sid, start, end, sid, start, end),
    )


class Series:
    def __init__(self, c, m, s, config, thresholds, start, end, profile):
        self.signal = s
        rules, bands = config
        self.limit = limit_minutes(rules, s.signal_type_id, m.asset_class)
        self.rows = []
        self.times = []
        for row in _read(c, s.id, start, end):
            context = json.loads(row.context_json or "{}")
            key = (m.component_type_id, s.signal_type_id, row.operating_condition_id)
            band = bands.get(key)
            offset = 0.0
            if band and profile and context.get("state") == "steady":
                offset = (band[0] + band[1] - profile["low"] - profile["high"]) / 2.0
            sample = {
                "id": row.id,
                "observed_at": row.observed_at,
                "received_at": row.received_at,
                "value": row.value,
                "unit": s.unit,
                "context": context,
                "usage": row.usage_reading,
                "low": band[0] if band else None,
                "high": band[1] if band else None,
                "offset": offset,
                "operating_condition_id": row.operating_condition_id,
                "threshold": None,
                "direction": None,
            }
            if band:
                sample.update(thresholds.get((*key, m.revision or s.version_no), {}))
            self.rows.append(sample)
            self.times.append(row.observed_at)

    def visible(self, through, cutoff, start):
        end = bisect_right(self.times, through)
        points = []
        for i in range(end - 1, -1, -1):
            sample = self.rows[i]
            if start is not None and sample["observed_at"] < start:
                break
            if sample["received_at"] > cutoff:
                continue
            context = sample["context"]
            if points and context.get("epoch", 1) != points[0]["context"].get("epoch", 1):
                break
            if not points or context.get("state") == "steady" and sample["low"] is not None:
                points.append(sample)
                if len(points) == 101:
                    break
        return points[::-1]

    def channel(self, samples, epoch, through):
        s = self.signal
        if samples and samples[-1]["context"].get("epoch", 1) != epoch:
            samples = []
        latest = samples[-1] if samples else {}
        state = freshness(
            through, latest.get("observed_at"), self.limit, latest.get("low") is not None
        )
        return {
            "signal_id": s.id,
            "code": s.code,
            "unit": s.unit,
            "issue_group": s.issue_group,
            "operating_condition_id": latest.get("operating_condition_id"),
            "freshness": state,
            "samples": samples,
            "required": bool(s.is_required),
        }


def fill_formulas(frames):
    """Complete per-frame results together, before any runtime model call."""
    packets = [packet for _, frame in frames for packet in frame]
    estimates = forecasting.fit_many(
        forecasting.inputs(ch["samples"], packet["epsilon"], fresh=ch["freshness"] == "current")
        for packet in packets
        for ch in packet["channels"]
    )
    for packet in packets:
        packet.pop("epsilon")
        packet["formula"] = formula(packet["channels"], estimates, packet.pop("incomplete"))


def formula(channels, estimates, incomplete):
    candidates = []
    for channel in channels:
        samples = channel["samples"]
        latest = samples[-1] if samples else {}
        estimate = next(estimates)
        candidate = {
            **asdict(estimate),
            "signal_id": channel["signal_id"],
            "unit": channel["unit"],
            "evidence_ids": [s["id"] for s in samples[-72:]],
            "usage": latest.get("usage"),
            **{
                k: latest.get(k)
                for k in ("threshold_id", "threshold", "direction", "lead_time_days", "offset")
            },
        }
        if candidate["hours"] is not None:
            candidate["hours"] = list(candidate["hours"])
        if candidate["slopes"] is not None:
            candidate["slopes"] = list(candidate["slopes"])
        if candidate["level"] is not None and not candidate["observed_limit"]:
            candidate["threshold"] -= candidate["offset"]
        candidates.append(candidate)
    winner = forecasting.choose(candidates)
    if not winner and candidates:
        winner = max(candidates, key=lambda item: len(item["evidence_ids"]))
    absent = {
        **asdict(forecasting.Estimate(reason="No configured channels")),
        "signal_id": None,
        "threshold_id": None,
        "usage": None,
        "threshold": None,
        "direction": None,
        "evidence_ids": [],
    }
    return {
        **(winner or absent),
        "is_incomplete": incomplete,
        "alternatives": [item for item in candidates if item is not winner],
    }


class Source:
    def __init__(self, c, component, config, thresholds, start, end):
        self.component = component
        profile = json.loads(component.config_json or "{}")
        self.epsilon = profile.get("defaults", {}).get("epsilon", 1e-6)
        self.signals = []
        slots = {item["code"]: item for item in profile.get("signals", [])}
        rows = c.exec_driver_sql(
            """SELECT s.*,t.code,t.unit,coalesce((SELECT max(version_no)
            FROM pm_expected_profile WHERE component_type_id=? AND signal_type_id=s.signal_type_id),1) AS version_no
            FROM pm_component_signal s JOIN pm_signal_type t ON s.signal_type_id=t.id
            WHERE s.component_id=? ORDER BY s.id""",
            (component.component_type_id, component.component_id),
        )
        for row in rows:
            self.signals.append(
                Series(c, component, row, config, thresholds, start, end, slots.get(row.code))
            )
        priority = {code: i for i, code in enumerate(slots)}
        self.signals.sort(key=lambda s: priority.get(s.signal.code, len(priority)))

    def packet(self, through, cutoff, *, historical=False):
        m = self.component
        points = [
            s.visible(through, cutoff, None if historical else m.trend_start_at)
            for s in self.signals
        ]
        epoch = max((items[-1]["context"].get("epoch", 1) for items in points if items), default=1)
        channels = [
            s.channel(items, epoch, through) for s, items in zip(self.signals, points, strict=True)
        ]
        latest = [ch["samples"][-1] for ch in channels if ch["samples"]]
        at = max((r["observed_at"] for r in latest), default=through)
        usage = max(
            (s["usage"] for s in latest if s["observed_at"] == at and s["usage"] is not None),
            default=None,
        )
        gap = not channels or any(
            ch["required"]
            and (
                ch["freshness"] != "current"
                or ch["samples"][-1]["observed_at"] != at
                or ch["samples"][-1]["usage"] != usage
            )
            for ch in channels
        )
        incomplete = gap or any(
            not ch["samples"] or ch["samples"][-1].get("threshold") is None for ch in channels
        )
        fresh = (
            not gap and bool(latest) and all(s["context"].get("state") == "steady" for s in latest)
        )
        statistical, clear = detection.detect(channels)
        return {
            "component_id": m.component_id,
            "asset_id": m.asset_id,
            "asset_group_id": m.asset_group_id,
            "component_type_id": m.component_type_id,
            "profile": m.profile,
            "profile_id": m.profile_id,
            "revision": m.revision,
            "trend_start_at": m.trend_start_at,
            "epoch": epoch,
            "cutoff": cutoff,
            "observed_at": at,
            "usage": usage,
            "fresh": fresh,
            "gap": gap,
            "epsilon": self.epsilon,
            "incomplete": incomplete,
            "statistical": statistical,
            "channels": channels,
            "clear_groups": sorted(clear),
        }
