"""Private SQLite snapshots adapt existing SQL readers without touching approved state."""

import json
from contextlib import contextmanager
from datetime import date, timedelta

from sqlalchemy import create_engine

from aimi.core.clock import iso

from . import capacity, costs, finance, plans, readiness, resources, scheduling
from .calendar import local
from .catalogue import digest
from .equipment_api import now


def capture(c, group):
    # Shared sites, fleets and types constrain PM-F06 even for a single-group plan.
    related = c.exec_driver_sql(
        """SELECT DISTINCT a.id FROM pm_asset a JOIN pm_asset b
        ON a.asset_group_id=b.asset_group_id OR a.site_id=b.site_id
        OR a.equipment_type_id=b.equipment_type_id OR a.fleet_id=b.fleet_id
        WHERE b.asset_group_id=? AND b.in_scope=1 ORDER BY a.id""",
        (group,),
    ).all()
    ids = json.dumps([i for (i,) in related])
    assets = "IN (SELECT value FROM json_each(?))"
    jobs = f"IN (SELECT id FROM pm_job WHERE asset_id {assets})"
    sites = "IN (SELECT site_id FROM pm_asset WHERE asset_group_id=?)"
    tables = {}

    def read(table, where="", params=(), columns="*"):
        result = c.exec_driver_sql(f"SELECT {columns} FROM {table} {where} ORDER BY rowid", params)
        tables[table] = (list(result.keys()), [tuple(r) for r in result])

    read("core_feed", columns="id,batch_to_at")
    for name in ("site", "fleet", "equipment_type", "asset_group", "part", "skill"):
        read(f"pm_{name}")
    read("pm_asset", f"WHERE id {assets}", (ids,))
    for name in (
        "job",
        "asset_state",
        "downtime",
        "service_window",
        "availability_record",
        "shared_stop",
        "component",
        "alert",
    ):
        read(f"pm_{name}", f"WHERE asset_id {assets}", (ids,))
    for name in ("booking", "job_part", "job_skill", "job_completion"):
        read(f"pm_{name}", f"WHERE job_id {jobs}", (ids,))
    for name in (
        "part_stock",
        "part_delivery",
        "crew_capacity",
        "part_allocation",
        "crew_allocation",
    ):
        read(f"pm_{name}", f"WHERE site_id {sites}", (group,))
    read(
        "pm_cost_line",
        f"""WHERE job_id {jobs} OR shared_stop_id IN
        (SELECT id FROM pm_shared_stop WHERE asset_id {assets})""",
        (ids, ids),
    )
    read("pm_commitment", "WHERE asset_group_id=?", (group,))
    read(
        "pm_minimum_requirement",
        """WHERE asset_group_id=? OR site_id IN
        (SELECT site_id FROM pm_asset WHERE asset_group_id=?) OR fleet_id IN
        (SELECT fleet_id FROM pm_asset WHERE asset_group_id=?) OR equipment_type_id IN
        (SELECT equipment_type_id FROM pm_asset WHERE asset_group_id=?)""",
        (group,) * 4,
    )
    read(
        "pm_forecast",
        f"""WHERE component_id IN (SELECT id FROM pm_component WHERE asset_id {assets})
        AND version_no=(SELECT max(f.version_no) FROM pm_forecast f
            WHERE f.component_id=pm_forecast.component_id)""",
        (ids,),
    )
    read(
        "pm_action_decision",
        f"WHERE id IN (SELECT action_decision_id FROM pm_job WHERE asset_id {assets})",
        (ids,),
    )
    read(
        "pm_recommendation",
        f"WHERE alert_id IN (SELECT alert_id FROM pm_job WHERE asset_id {assets})",
        (ids,),
    )
    read(
        "pm_action_option",
        f"""WHERE id IN (SELECT d.action_option_id FROM pm_action_decision d
        JOIN pm_job j ON j.action_decision_id=d.id WHERE j.asset_id {assets})""",
        (ids,),
    )
    read("pm_cost_assumption_set", "WHERE json_extract(other_json,'$.group_id')=?", (group,))
    return tables


def fingerprint(tables, data):
    values = data.model_dump(exclude={"name"})
    values["changes"].sort(key=digest)
    values["assumption_ids"].sort()
    return digest([values, tables])


@contextmanager
def overlay(tables):
    engine = create_engine("sqlite://")
    try:
        with engine.connect() as c:
            for table, (columns, rows) in tables.items():
                names = ",".join(f'"{col}"' for col in columns)
                c.exec_driver_sql(f"CREATE TABLE {table} ({names})")
                if rows:
                    markers = ",".join("?" for _ in columns)
                    c.exec_driver_sql(f"INSERT INTO {table} VALUES ({markers})", rows)
            yield c
    finally:
        engine.dispose()


def remove_holds(c, job_id):
    for kind in ("crew", "part"):
        c.exec_driver_sql(f"DELETE FROM pm_{kind}_allocation WHERE job_id=?", (job_id,))


def project(c, row, start, scope):
    """Reserve tentative resources only on the duplicate, including split local shifts."""
    remove_holds(c, row.id)
    _, kits, shifts = resources.coverage(c, [row], start, scope)
    for kit in kits:
        c.exec_driver_sql(
            """INSERT INTO pm_part_allocation(job_id,site_id,part_id,delivery_id,quantity)
            VALUES(?,?,?,?,?)""",
            (row.id, row.site_id, kit["part_id"], kit["delivery_id"], kit["quantity"]),
        )
    for shift in shifts:
        c.exec_driver_sql(
            """INSERT INTO pm_crew_allocation(job_id,site_id,skill_id,capacity_date,minutes)
            VALUES(?,?,?,?,?)""",
            (row.id, row.site_id, shift["skill_id"], shift["capacity_date"], shift["minutes"]),
        )
    times = (start, start + row.duration_min * 60_000, row.id)
    changed = c.exec_driver_sql("UPDATE pm_booking SET start_at=?,end_at=? WHERE job_id=?", times)
    if not changed.rowcount:
        # A proposed transfer may concern an unbooked job. Its temporary stop
        # must constrain the donor's replacement as well as consuming supply.
        c.exec_driver_sql("INSERT INTO pm_booking(start_at,end_at,job_id) VALUES(?,?,?)", times)


def _alter(c, data, period, scope, jobs):
    group = data.asset_group_id
    changes = data.changes
    overrides = [m for m in changes if isinstance(m, plans.MinimumChange)]
    if overrides:
        floors = capacity.minima(c, "group", group)
        c.exec_driver_sql("DELETE FROM pm_minimum_requirement WHERE asset_group_id=?", (group,))
        for day in period:
            when = day.isoformat()
            value = next(
                (m.min_available for m in overrides if m.from_date <= when <= m.to_date),
                capacity.minimum(floors, when),
            )
            if value is not None:
                c.exec_driver_sql(
                    """INSERT INTO pm_minimum_requirement(asset_group_id,min_available,from_date,to_date)
                    VALUES(?,?,?,?)""",
                    (group, value, when, when),
                )
    moves = {}
    for pos, m in enumerate(changes):
        if isinstance(m, plans.CommitmentChange):
            if m.commitment_id:
                c.exec_driver_sql("DELETE FROM pm_commitment WHERE id=?", (m.commitment_id,))
            c.exec_driver_sql(
                """INSERT INTO pm_commitment(
                id,name,asset_group_id,asset_id,required_assets,start_at,end_at)
                VALUES(?,?,?,?,?,?,?)""",
                (
                    m.commitment_id or f"option-{pos}",
                    m.name,
                    group,
                    m.asset_id,
                    m.required_assets,
                    m.start_at,
                    m.end_at,
                ),
            )
        elif isinstance(m, plans.CapacityChange):
            key = m.site_id, m.skill_id, m.capacity_date
            c.exec_driver_sql(
                "DELETE FROM pm_crew_capacity WHERE site_id=? AND skill_id=? AND capacity_date=?",
                key,
            )
            c.exec_driver_sql(
                """INSERT INTO pm_crew_capacity(site_id,skill_id,capacity_date,capacity_min)
                VALUES(?,?,?,?)""",
                (*key, m.capacity_min),
            )
        elif isinstance(m, plans.JobMove):
            remove_holds(c, m.job_id)
            moves[m.job_id] = next(
                w
                for w in scheduling.windows(c, jobs[m.job_id].asset_id)
                if w["id"] == m.candidate_id
            )
    for jid in sorted(moves, key=lambda key: (moves[key]["start_at"], key)):
        project(c, jobs[jid], moves[jid]["start_at"], scope)
    return moves


def _money(c, assets, period, assumptions):
    selected = {v.equipment_type_id: v.model_dump() for v in assumptions}
    missing = set()
    lines = []
    observed = minutes = subtotal = 0
    for kind in sorted({a["equipment_type_id"] for a in assets}):
        bounds = {
            a["id"]: (
                readiness.midnight(period[0], a["timezone"]),
                readiness.midnight(period[-1] + timedelta(days=1), a["timezone"]),
            )
            for a in assets
            if a["equipment_type_id"] == kind
        }
        jobs, charges = finance._work(c, bounds)
        # An omitted assumption means unknown rates, never free work.
        rates = selected.get(
            kind,
            dict(
                alternative="breakdown",
                downtime_min=0,
                labour_rate_minor=None,
                hourly_downtime_minor=None,
                projected=finance.Projected().model_dump(),
                **finance.Projected().model_dump(),
            ),
        )
        result = costs.compare(bounds, jobs, charges, rates, len(period))["planned"]
        if not result["job_ids"]:
            continue
        observed += result["observed_min"]
        minutes += result["downtime_min"]
        subtotal += result["total_minor"]
        missing.update(f"{kind} · {m}" for m in result["missing"])
        lines.extend(dict(equipment_type_id=kind, **row) for row in result["lines"])
    return {
        "downtime_min": minutes,
        "observed_min": observed,
        "cost_minor": None if missing else subtotal,
        "subtotal_minor": subtotal,
        "missing": sorted(missing),
        "currency": "INR",
        "cost_lines": lines,
    }


def _side(c, group, scope, period, assets, assumptions, jobs, moves):
    intervals, commitments = capacity.sources(c, assets)
    intervals.extend(capacity._observed(c, assets, period))
    floors = capacity.minima(c, "group", group)
    days = []
    for day in period:
        item = readiness.daily(
            assets, day, intervals, commitments, capacity.minimum(floors, day.isoformat())
        )
        item["commitments"] = sum(item["commitments"].values())
        days.append({key: item[key] for key in plans.PlanDay.model_fields})
    work = []
    for row in jobs.values():
        booking = c.exec_driver_sql("SELECT * FROM pm_booking WHERE job_id=?", (row.id,)).one()
        tag = next(a["tag"] for a in assets if a["id"] == row.asset_id)
        window = moves.get(row.id) or next(
            (w for w in scheduling.windows(c, row.asset_id) if w["start_at"] == booking.start_at),
            {
                "id": booking.id,
                "source": "window",
                "start_at": booking.start_at,
                "end_at": booking.end_at,
            },
        )
        result = scheduling.evaluate(
            c, [row], scope, options=[window], reviewing=row.id not in moves
        )["candidates"][0]
        timing = [k["status"] for k in result["checks"] if k["name"] in ("act_by", "finish")]
        late = True if "conflict" in timing else None if "unconfirmed" in timing else False
        work.append(
            {
                "job_id": row.id,
                "booking_id": booking.id,
                "booking_version": booking.version,
                "job_code": row.code,
                "tag": tag,
                "start_at": iso(booking.start_at),
                "end_at": iso(booking.end_at),
                "act_by": scheduling._boundary(c, row)[1],
                "late": late,
                "status": result["status"],
                "conflicts": result["conflicts"],
                "unconfirmed": result["unconfirmed"],
            }
        )
    return dict(
        days=days,
        jobs=work,
        shortfall_days=[d["date"] for d in days if d["shortfall"]],
        late_jobs=[j["job_code"] for j in work if j["late"]],
        **_money(c, assets, period, assumptions),
    )


def compare(source, tables, data, scope, assumptions):
    first, last = date.fromisoformat(data.from_date), date.fromisoformat(data.to_date)
    period = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    group = data.asset_group_id
    at = now(source)
    assets = capacity.parents(source, at, "a.asset_group_id=?", (group,))
    capacity._details(source, assets, at)
    jobs = {}
    for row in source.exec_driver_sql(
        """SELECT j.id,b.start_at,b.end_at,s.timezone FROM pm_job j
        JOIN pm_asset a ON j.asset_id=a.id JOIN pm_site s ON s.id=a.site_id
        JOIN pm_booking b ON b.job_id=j.id WHERE a.in_scope AND j.status='planned'
        AND a.asset_group_id=? ORDER BY j.code,j.id""",
        (group,),
    ):
        if (
            local(row.start_at, row.timezone).date() <= last
            and local(row.end_at - 1, row.timezone).date() >= first
        ):
            jobs[row.id] = resources.job(source, row.id, scope)
    with overlay(tables) as c:
        approved = _side(c, group, scope, period, assets, assumptions, jobs, {})
        moves = _alter(c, data, period, scope, jobs)
        proposed = _side(c, group, scope, period, assets, assumptions, jobs, moves)
    return plans.Comparison(
        approved=approved, proposed=proposed, differences=data.changes, assumptions=assumptions
    )
