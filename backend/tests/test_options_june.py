"""Freeze the real land calendar and supply, with an explicit approved pump and deadline."""

import test_scheduling as f
import test_simulator_api as simulator
from aimi.core import db
from aimi.pm.fixtures import START

site = simulator.site
seeded = simulator.seeded


def test_pm_f10_a1_june_planning_snapshot(site):
    session = simulator.Session(site, "pm_planner")

    def bind(c):
        asset, group, site_id, cid = (
            c.exec_driver_sql("""SELECT a.id,a.asset_group_id,a.site_id,m.id FROM pm_asset a
            JOIN pm_component m ON m.asset_id=a.id JOIN pm_component_type t ON t.id=m.component_type_id
            WHERE a.tag='LV-07' AND t.code='L01'""").one()
        )
        uid = c.exec_driver_sql("SELECT id FROM core_user WHERE username='pm_planner'").scalar_one()
        c.exec_driver_sql("INSERT OR IGNORE INTO pm_skill VALUES('test-tech','Tech','Technician')")
        c.exec_driver_sql(
            """INSERT OR IGNORE INTO pm_crew_capacity
             SELECT ?,id,?,480,1 FROM pm_skill WHERE code='Tech'""",
            [(site_id, f"2026-06-{d:02}") for d in (9, 11, 16)],
        )
        c.exec_driver_sql(
            "INSERT OR IGNORE INTO pm_operating_condition VALUES('steady','OPTION-STEADY','Steady','{}',9999)"
        )
        c.exec_driver_sql(
            """INSERT INTO pm_model_result(id,component_id,assessed_at,method,
             backup_reason,inputs_json,formula_json) VALUES(?,?,?,'formula','fixture','{}','{}')""",
            ("model-" + cid, cid, START),
        )
        f.approved(c, uid, "option-june", asset, cid, kit=False)
        version = c.exec_driver_sql(
            "SELECT coalesce(max(version_no),0)+1 FROM pm_forecast WHERE component_id=?", (cid,)
        ).scalar_one()
        f.forecast(c, cid, version, "2026-06-13", START + 16 * f.DAY)
        return group

    group = db.write(session.path, bind)
    result = session.send("/jobs/option-june/schedule-evaluations", {}, 201)
    windows = {
        int(w["start_at"][8:10]): w["id"]
        for w in result["candidates"]
        if w["start_at"].startswith("2026-06-")
    }
    booked = session.send(
        "/jobs/option-june/booking",
        {"evaluation_id": result["id"], "candidate_id": windows[11]},
        201,
        version=1,
    )
    for day in (9, 16):
        body = {
            "asset_group_id": group,
            "from_date": "2026-06-09",
            "to_date": "2026-06-16",
            "name": f"June {day}",
            "changes": [
                {"kind": "job_date", "job_id": "option-june", "candidate_id": windows[day]}
            ],
        }
        saved = session.send("/plan-options", body, 201)
        comparison = session.send("/plan-options/" + saved["id"] + "/evaluate", {}, version=1)[
            "result"
        ]
        assert comparison["approved"]["days"][2]["available"] == 8
        proposed = comparison["proposed"]
        if day == 9:
            assert proposed["days"][0]["available"] == 7 and proposed["days"][0]["minimum"] == 8
            assert proposed["shortfall_days"] == ["2026-06-09"]
        else:
            assert proposed["late_jobs"] == ["option-june"]
        assert session.send("/bookings")["items"] == [booked]
