"""Operational report projections. Keep the event clock distinct from the as-of boundary."""

import json
from collections import Counter, defaultdict
from datetime import timedelta
from functools import cached_property

from aimi.core.clock import iso
from aimi.core.errors import Problem

from . import calendar, capacity, costs, readiness, subsystems
from .report_data import Detail, Sources, detail, timestamp


class Booking(Detail):
    job_id: str
    booking_id: str
    revision_no: int
    resources: list[dict]
    conflicts: list


class Completion(Detail):
    job_id: str
    finding: str
    downtime_minutes: int
    verification: dict | None
    prediction_reviews: list[dict]


class Readiness(Detail):
    group_id: str
    total: int
    available: int
    minimum: int | None
    checks: list[dict]


class Downtime(Detail):
    intervals: list[dict]
    minutes: int


class Comparison(Detail):
    currency: str
    assumptions: dict
    planned: dict
    alternative: dict
    difference_minor: int | None
    difference_minutes: int


class Summary(Detail):
    group_id: str
    total: int
    available: int
    open_alerts: int
    active_bookings: int
    outcomes: dict
    observed_minor: int | None


class Work(Sources):
    @cached_property
    def revisions(self):
        return self.c.exec_driver_sql(
            """SELECT r.*,b.job_id,j.component_id,j.asset_id,j.code
           FROM pm_booking_revision r JOIN pm_booking b ON b.id=r.booking_id
           JOIN pm_job j ON j.id=b.job_id WHERE j.asset_id IN (SELECT value FROM json_each(?))
           AND r.occurred_at<=? ORDER BY r.booking_id,r.revision_no""",
            (self.assets, self.at),
        ).all()

    @cached_property
    def completions(self):
        return self.c.exec_driver_sql(
            """SELECT k.*, j.component_id,j.asset_id,j.code,j.alert_id FROM
           pm_job_completion k JOIN pm_job j ON j.id=k.job_id WHERE
           j.asset_id IN (SELECT value FROM json_each(?)) AND k.recorded_at<=?
           AND NOT EXISTS(SELECT 1 FROM pm_job_completion newer
             WHERE newer.supersedes_id=k.id AND newer.recorded_at<=?) ORDER BY k.recorded_at,k.rowid""",
            (self.assets, self.at, self.at),
        ).all()

    @cached_property
    def booked(self):
        completed = {r.job_id for r in self.completions}
        return {r.job_id: r for r in self.revisions if r.job_id not in completed}

    def schedule(self) -> list[Booking]:
        rows = []
        for r in self.revisions:
            if not self.period[0] <= r.occurred_at <= self.period[1]:
                continue
            # Join to the audit sequence of this revision. The mutable booking
            # only describes the last window, including when two edits share a clock.
            event = self.c.exec_driver_sql(
                """SELECT seq,new_json FROM core_audit_event
                WHERE object_type='booking' AND object_id=? AND action IN ('booking.confirm','booking.reschedule')
                AND asset_group_id IN (SELECT value FROM json_each(?))
                ORDER BY seq LIMIT 1 OFFSET ?""",
                (r.booking_id, self.groups, r.revision_no - 1),
            ).first()
            snapshot = json.loads(event.new_json) if event else {}
            reserved = (
                self.c.exec_driver_sql(
                    """SELECT new_json FROM core_audit_event
                WHERE object_type='job' AND object_id=? AND action='allocation.reserve'
                AND seq<=? ORDER BY seq DESC LIMIT 1""",
                    (r.job_id, event.seq),
                ).scalar()
                if event
                else None
            )
            candidate = snapshot.get("candidate_id")
            rows.append(
                detail(
                    r.id,
                    r.occurred_at,
                    "booking",
                    **self.component(r.component_id),
                    job_id=r.job_id,
                    job_code=r.code,
                    booking_id=r.booking_id,
                    revision_no=r.revision_no,
                    old_start_at=timestamp(r.old_start_at),
                    old_end_at=timestamp(r.old_end_at),
                    start_at=iso(r.new_start_at),
                    end_at=iso(r.new_end_at),
                    window_id=candidate,
                    actor_id=r.actor_user_id,
                    reason=r.reason,
                    shared_stop_id=snapshot.get("shared_stop_id"),
                    conflicts=snapshot.get("exceptions", []),
                    exception_reason=snapshot.get("exception_reason"),
                    resources=json.loads(reserved or "{}").get("allocations", []),
                    missing=None if event else "No saved booking evidence",
                )
            )
        self.totals["bookings"] = len({r["booking_id"] for r in rows})
        return rows

    def verification(self, k):
        r = self.c.exec_driver_sql(
            """SELECT * FROM pm_outcome WHERE job_id=? AND assessed_at<=?
            AND json_extract(basis_json,'$.completion_id')=? ORDER BY assessed_at DESC,rowid DESC LIMIT 1""",
            (k.job_id, self.at, k.id),
        ).first()
        if not r:
            return None
        return {
            "id": r.id,
            "status": r.status,
            "basis": json.loads(r.basis_json),
            "assessed_at": iso(r.assessed_at),
            "overridden_by": r.overridden_by,
            "override_reason": r.override_reason,
        }

    def completion(self) -> list[Completion]:
        rows = []
        for k in self.completions:
            if not self.period[0] <= k.recorded_at <= self.period[1]:
                continue
            cid = k.component_id
            outcome = self.verification(k)
            reviews = [
                {
                    "id": r.id,
                    "alert_id": r.alert_id,
                    "forecast_id": r.forecast_id,
                    "warning_result": r.warning_result,
                    "forecast_result": r.forecast_result,
                    "crossing_observed_at": timestamp(r.crossing_observed_at),
                    "crossing_usage": r.crossing_usage,
                    "recorded_at": iso(r.recorded_at),
                    "supersedes_id": r.supersedes_id,
                    "correction_reason": r.correction_reason,
                }
                for r in self.c.exec_driver_sql(
                    """SELECT * FROM pm_prediction_review r
                     WHERE job_completion_id=? AND recorded_at<=? AND NOT EXISTS
                     (SELECT 1 FROM pm_prediction_review newer WHERE newer.supersedes_id=r.id AND newer.recorded_at<=?)
                     ORDER BY recorded_at,id""",
                    (k.id, self.at, self.at),
                )
            ]
            rows.append(
                detail(
                    k.id,
                    k.recorded_at,
                    "minutes",
                    **self.component(cid),
                    **self.context(cid, k.recorded_at),
                    job_id=k.job_id,
                    job_code=k.code,
                    alert_id=k.alert_id,
                    finding=k.finding,
                    finding_detail=k.finding_detail,
                    work_performed=k.work_performed,
                    recorded_by=k.recorded_by,
                    downtime_start_at=iso(k.downtime_start_at),
                    downtime_end_at=iso(k.downtime_end_at),
                    downtime_minutes=costs.union([(k.downtime_start_at, k.downtime_end_at)])
                    if k.downtime_end_at > k.downtime_start_at
                    else 0,
                    supersedes_id=k.supersedes_id,
                    correction_reason=k.correction_reason,
                    verification=outcome,
                    prediction_reviews=reviews,
                    subsystem=subsystems.latest(self.c, cid, self.at)
                    if self.components[cid].code in subsystems.SUBSYSTEM
                    else None,
                    missing=None if outcome else "No verification recorded",
                )
            )
        self.totals["jobs"] = len(rows)
        return rows

    @cached_property
    def downtime_intervals(self):
        stops = defaultdict(list)
        for r in self.completions:
            start = max(r.downtime_start_at, self.period[0])
            end = min(r.downtime_end_at, self.period[1])
            if start < end:
                stops[r.asset_id].append((start, end, r.id))
        return stops

    def downtime(self) -> list[Downtime]:
        rows = []
        for aid, times in self.downtime_intervals.items():
            intervals = []
            for start, end, key in sorted(times):
                if not intervals or start > intervals[-1]["end"]:
                    intervals.append({"start": start, "end": end, "completion_ids": [key]})
                else:
                    intervals[-1]["end"] = max(intervals[-1]["end"], end)
                    intervals[-1]["completion_ids"].append(key)
            minutes = costs.union([(i["start"], i["end"]) for i in intervals])
            rows.append(
                detail(
                    aid,
                    intervals[0]["start"],
                    "minutes",
                    **self.parent(aid),
                    minutes=minutes,
                    intervals=[
                        {
                            "start_at": iso(i["start"]),
                            "end_at": iso(i["end"]),
                            "completion_ids": i["completion_ids"],
                        }
                        for i in intervals
                    ],
                )
            )
        self.totals["observed_minutes"] = sum(r["minutes"] for r in rows)
        return rows

    def savings(self) -> list[Comparison]:
        rows = []
        for r in self.c.exec_driver_sql(
            """SELECT * FROM pm_cost_comparison
            WHERE asset_group_id IN (SELECT value FROM json_each(?)) AND created_at BETWEEN ? AND ?""",
            (self.groups, *self.period),
        ):
            saved = json.loads(r.result_json)
            comparison = saved["result"]
            members = saved["scope"]["asset_ids"]
            if not set(members) <= self.parents.keys():
                continue
            diff = comparison["difference"]
            currency = comparison["currency"]
            missing = set(comparison["planned"]["missing"] + comparison["alternative"]["missing"])
            rows.append(
                detail(
                    r.id,
                    r.created_at,
                    currency + " minor units and minutes",
                    basis="Estimate",
                    missing=", ".join(sorted(missing)) or None,
                    group_id=r.asset_group_id,
                    parents=[self.parent(aid) for aid in members],
                    scope=saved["scope"],
                    assumptions=saved["assumptions"],
                    currency=currency,
                    planned=comparison["planned"],
                    alternative=comparison["alternative"],
                    difference_minor=diff["amount_minor"],
                    difference_minutes=diff["minutes"],
                    message=diff.get("message"),
                )
            )
        self.totals["partial"] = sum(bool(r["missing_reason"]) for r in rows)
        return rows

    def groups_of_assets(self):
        # Replace current projection state with assessments and bookings effective at cutoff.
        _ = self.assessments
        capacity._details(self.c, list(self.parents.values()), self.at)
        booked = {r.component_id for r in self.booked.values()}
        for parent in self.parents.values():
            parent["has_work"] = any(r.asset_id == parent["id"] for r in self.booked.values())
            for f in parent["forecasts"]:
                f["booked"] = f["component_id"] in booked
        for group in json.loads(self.groups):
            members = [p for p in self.parents.values() if p["asset_group_id"] == group]
            if members:
                yield group, members

    def readiness(self) -> list[Readiness]:
        rows = []
        for group, members in self.groups_of_assets():
            zone = members[0]["timezone"]
            try:
                first, last = (calendar.local(at, zone).date() for at in self.period)
                if (last - first).days >= 366 or last.year == 9999 or first.year == 1:
                    raise ValueError
            except ValueError, OverflowError:
                raise Problem(
                    422, "VALIDATION_FAILED", "Choose 1 to 366 supported local days for readiness."
                ) from None
            observed, commitments = capacity.sources(self.c, members)
            intervals = [i for i in observed if i["job_id"] is None]
            intervals.extend(
                {
                    "asset_id": k.asset_id,
                    "job_id": k.job_id,
                    "start_at": k.downtime_start_at,
                    "end_at": k.downtime_end_at,
                }
                for k in self.completions
            )
            intervals.extend(
                {
                    "asset_id": b.asset_id,
                    "job_id": b.job_id,
                    "start_at": b.new_start_at,
                    "end_at": b.new_end_at,
                }
                for b in self.booked.values()
            )
            minima = capacity.minima(self.c, "group", group)
            dates = [first + timedelta(days=i) for i in range((last - first).days + 1)]
            days = readiness.ranked(
                [
                    readiness.daily(
                        members, d, intervals, commitments, capacity.minimum(minima, d.isoformat())
                    )
                    for d in dates
                ]
            )
            checks = []
            ids = {p["id"] for p in members}
            for k in self.completions:
                if k.asset_id in ids and self.components[k.component_id].code in subsystems.SPECIAL:
                    outcome = self.verification(k)
                    checks.append(
                        dict(
                            **self.component(k.component_id),
                            completion_id=k.id,
                            evidence=outcome["basis"].get("check_evidence") if outcome else None,
                        )
                    )
            systems = [s for p in members for s in p["subsystems"]]
            rows.append(
                detail(
                    group,
                    self.at,
                    "assets",
                    group_id=group,
                    group_name=members[0]["group_name"],
                    time_zone=zone,
                    **readiness.current(members),
                    minimum=capacity.minimum(
                        minima, calendar.local(self.at, zone).date().isoformat()
                    ),
                    assets=[
                        dict(
                            **self.parent(a["id"]),
                            forecasts=a["forecasts"],
                            availability=a["availability"],
                            condition=a["condition"],
                        )
                        for a in members
                    ],
                    subsystems=systems,
                    checks=checks,
                    projection_basis="Forecast",
                    projection=days,
                )
            )
        self.totals["available"] = sum(row["available"] for row in rows)
        return rows

    def summary(self) -> list[Summary]:
        rows = []
        for group, members in self.groups_of_assets():
            ids = {a["id"] for a in members}
            assets = json.dumps(sorted(ids))
            alerts = self.c.exec_driver_sql(
                """SELECT id,visible_at,closed_at FROM pm_alert
              WHERE asset_id IN (SELECT value FROM json_each(?)) AND visible_at<=?""",
                (assets, self.at),
            ).all()
            outcomes = Counter()
            for k in self.completions:
                if k.asset_id in ids and self.period[0] <= k.recorded_at <= self.period[1]:
                    outcome = self.verification(k)
                    outcomes[outcome["status"] if outcome else "unknown"] += 1
            minutes = sum(
                costs.union([(start, end) for start, end, _ in self.downtime_intervals[aid]])
                for aid in ids
            )
            # One line per charge. Joining shared stops through bookings would multiply their cost.
            lines = self.c.exec_driver_sql(
                """SELECT l.* FROM pm_cost_line l LEFT JOIN pm_job j ON j.id=l.job_id
                LEFT JOIN pm_shared_stop s ON s.id=l.shared_stop_id WHERE
                coalesce(j.asset_id,s.asset_id) IN (SELECT value FROM json_each(?))
                AND l.recorded_at BETWEEN ? AND ? ORDER BY l.recorded_at,l.id""",
                (assets, *self.period),
            ).all()
            known = [
                r.amount_minor
                for r in lines
                if r.amount_minor is not None and r.currency == costs.CURRENCY
            ]
            rows.append(
                detail(
                    group,
                    self.at,
                    "assets, minutes and minor units",
                    group_id=group,
                    group_name=members[0]["group_name"],
                    time_zone=members[0]["timezone"],
                    **readiness.current(members),
                    open_alerts=sum(r.closed_at is None or r.closed_at > self.at for r in alerts),
                    alerts_in_period=sum(
                        self.period[0] <= r.visible_at <= self.period[1] for r in alerts
                    ),
                    active_bookings=sum(b.asset_id in ids for b in self.booked.values()),
                    bookings_in_period=sum(
                        r.asset_id in ids
                        and r.revision_no == 1
                        and self.period[0] <= r.occurred_at <= self.period[1]
                        for r in self.revisions
                    ),
                    outcomes=dict(outcomes),
                    observed_minutes=minutes,
                    currency=costs.CURRENCY,
                    observed_minor=sum(known) if known else None,
                    charge_ids=[r.id for r in lines],
                    missing=None
                    if known and len(known) == len(lines)
                    else "Incomplete or missing recorded charges",
                )
            )
        for key in ("available", "open_alerts", "active_bookings", "observed_minutes"):
            self.totals[key] = sum(row[key] for row in rows)
        amounts = [r["observed_minor"] for r in rows if r["observed_minor"] is not None]
        self.totals.update(
            currency=costs.CURRENCY, observed_minor=sum(amounts) if amounts else None
        )
        return rows
