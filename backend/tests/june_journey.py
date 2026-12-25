"""Run #58 against a new disposable local API, worker and API-only feed.

Execute with the project Python and backend on PYTHONPATH, passing a new output
directory. The branch snapshots and generated local accounts stay in that private
directory. The JSON record contains business evidence only.
"""

import json
import sys
from pathlib import Path

from aimi.api import create_app
from aimi.cli import demo
from aimi.core import backup, db
from aimi.core.clock import iso, parse_instant
from aimi.feed.simulation import DAY, HOUR
from aimi.pm import fixtures, ledger, pipeline
from aimi.worker.queue import Worker
from test_simulator_api import Bridge, Session

START = fixtures.START
CUTOFF = START + 9 * DAY + 2 * HOUR
STOP = START + 10 * DAY + 2 * HOUR


class Journey:
    def __init__(self, home, accounts):
        self.path = home / "aimi.db"
        self.site = (create_app(self.path), accounts)
        self.planner = Session(self.site, "pm_planner")
        self.leader = Session(self.site, "pm_leader")
        self.tech = Session(self.site, "pm_technician")
        self.feed = Bridge(self.site)
        self.worker = Worker(self.path)
        self.worker.register("pm.batch", ledger.batch_handler(self.path))
        self.worker.register("pm.reassess_component", pipeline.handler(self.path))
        self.log = home / "evidence.jsonl"

    def checkpoint(self):
        result = self.planner.send("/feed")
        assert result["committed_seq"] == result["processed_seq"], result
        return result

    def record(self, step, **details):
        feed = self.checkpoint()
        item = dict(
            step=step,
            **{
                key: feed.get(key)
                for key in ("run_id", "processed_seq", "clock", "last_update_at", "state")
            },
            **details,
        )
        with self.log.open("a", encoding="utf8") as out:
            print(json.dumps(item, ensure_ascii=False), file=out)
        print(step, feed["clock"], feed["processed_seq"], flush=True)

    def drain(self):
        while self.worker.once():
            pass
        with db.connect(self.path) as c:
            assert not c.exec_driver_sql("SELECT 1 FROM core_task WHERE status='failed'").first()

    def tick(self):
        if self.checkpoint()["state"] == "paused":
            self.planner.send("/feed/start", self.planner.command())
        assert self.feed.tick()
        self.drain()
        return self.checkpoint()

    def north(self, projection=False):
        path = "/readiness" + ("/projection?from=2026-06-09&to=2026-06-16" if projection else "")
        return next(
            r
            for r in self.leader.send(path)["items"]
            if any(a["tag"] == "LV-07" for a in r["assets"])
        )

    def warning(self):
        alerts = [r for r in self.planner.send("/alerts")["items"] if r["tag"] == "LV-07"]
        assert len(alerts) <= 1
        return self.planner.send("/alerts/" + alerts[0]["id"]) if alerts else None

    def decision_point(self):
        assert self.checkpoint()["clock"] == iso(START)
        before = self.north()
        assert (before["available"], before["total"]) == (9, 10)
        with db.connect(self.path) as c:
            manifest = fixtures.load_manifest(c)
            active = c.exec_driver_sql(
                "SELECT count(*) FROM pm_model_version WHERE status='active'"
            ).scalar()
        self.record(
            "opening",
            digest=manifest["digest"],
            script=manifest["script_digest"],
            active_models=active,
            available=before["available"],
            total=before["total"],
        )
        first = self.tick()
        assert first["clock"] == iso(START + 2 * HOUR)
        with db.connect(self.path) as c:
            slots = c.exec_driver_sql(
                "SELECT expected,received,missing FROM demo_batch WHERE seq=1"
            ).one()
            assert tuple(slots) == (120, 118, 2)
        fleet = {a["tag"]: a["condition"] for a in self.north()["assets"]}
        self.record("first batch", slots=list(slots), conditions=fleet)
        assert (
            fleet["LV-07"] == "healthy"
            and fleet["LV-03"] == "healthy"
            and fleet["LV-05"] == "unassessed"
        )
        self.planner.send("/feed/speed", self.planner.command(speed=4), method="PUT")
        first_id = None
        while parse_instant(self.checkpoint()["clock"]) < CUTOFF:
            checkpoint = self.tick()
            warning = self.warning()
            if not warning:
                continue
            r = warning["recommendations"][0]
            if first_id is None:
                first_id = warning["id"]
                self.record(
                    "first warning",
                    alert_id=first_id,
                    first=warning["first_identified_at"],
                    origin=warning["method"],
                    visible=warning["visible_at"],
                    severity=warning["severity"],
                    evidence=warning["history"][-1],
                    recommendation=r,
                )
                assert checkpoint["state"] == "paused"
            assert warning["id"] == first_id
            day = warning["act_by_date"]
            self.record(
                "observed",
                deadline=day,
                recommendation_id=r["id"],
                recommendation=r["suspected_condition"],
                action=r["options"][0]["name"],
                hours=r["what_changed"]["remaining_hours"],
            )
            if (
                r["provisional"]
                and r["options"][0]["action_kind"] == "corrective"
                and day
                and "2026-06-11" <= day <= "2026-06-15"
                and parse_instant(checkpoint["clock"]) <= CUTOFF
            ):
                if checkpoint["state"] != "paused":
                    self.planner.send("/feed/pause", self.planner.command())
                self.record("decision point", alert_id=first_id, deadline=day, recommendation=r)
                return warning
        raise AssertionError(
            "No supported decision before preparation cutoff. See observed evidence."
        )

    def schedule(self, inspection=False):
        warning = self.warning()
        alert_path = "/alerts/" + warning["id"]
        recommendation = warning["recommendations"][0]
        owner = self.planner.client.get("/api/v1/auth/me").json()["user"]["id"]
        choice = next(
            o
            for o in recommendation["options"]
            if o["action_kind"] == ("inspection" if inspection else "corrective")
        )
        self.planner.send(
            alert_path,
            {
                "state": "acknowledged",
                "owner_user_id": owner,
                "review_date": "2026-06-11",
                "next_action": choice["name"],
            },
            version=warning["version"],
            method="PATCH",
        )
        body = {"owner_user_id": owner, "action_option_id": choice["id"]}
        if inspection:
            body["reason"] = "Check condition without replacing the component."
        decision = self.planner.send(
            "/recommendations/" + recommendation["id"] + "/decisions", body, 201
        )
        job = "/jobs/" + decision["job_id"]
        evaluation = self.planner.send(job + "/schedule-evaluations", {}, 201)
        self.record("window evaluation", decision=decision, evaluation=evaluation)
        assert evaluation["result"] == "recommended"
        slots = {parse_instant(r["start_at"]): r for r in evaluation["candidates"]}
        assert slots[STOP - 2 * DAY]["status"] == "conflict"
        assert slots[STOP + 5 * DAY]["status"] == "conflict"
        stop = slots[STOP]
        assert stop["id"] == evaluation["selected_id"] and stop["can_book"]
        assert any(
            r["name"] == "minimum" and (r["observed"], r["required"]) == (8, 8)
            for r in stop["checks"]
        )
        assert any(r["name"] == "preparation" and r["status"] == "pass" for r in stop["checks"])
        plan = self.planner.send(job)
        tech = self.tech.client.get("/api/v1/auth/me").json()["user"]["id"]
        self.planner.send(
            job, {"technician_user_id": tech}, version=plan["version"], method="PATCH"
        )
        assigned = self.planner.send(job)
        booking = self.planner.send(
            job + "/booking",
            {"evaluation_id": evaluation["id"], "candidate_id": stop["id"]},
            201,
            version=assigned["version"],
        )
        assert sum(r["quantity"] for r in booking["allocations"] if r["kind"] == "part") == int(
            not inspection
        )
        day = next(row for row in self.north(True)["days"] if row["date"] == "2026-06-11")
        self.record("confirmed", booking=booking, projection=day)
        assert day["available"] == 8 and day["shortfall"] == 0
        while parse_instant(self.checkpoint()["clock"]) < STOP:
            self.tick()
        assert self.checkpoint()["clock"] == iso(STOP) and self.checkpoint()["state"] == "paused"
        assert self.warning()["id"] == warning["id"]
        self.planner.send("/feed/speed", self.planner.command(speed=1), method="PUT")
        assigned = self.tech.send("/jobs?assigned=me")["items"]
        assert len(assigned) == 1 and assigned[0]["id"] == decision["job_id"]
        work = self.tech.send(job + "/start", {}, version=assigned[0]["version"])
        self.drain()
        assert work["status"] == "in_progress" and work["started_at"] == iso(STOP)
        end = parse_instant(booking["end_at"])
        while parse_instant(self.checkpoint()["clock"]) < end:
            self.tick()
        assert self.checkpoint()["clock"] == iso(end)
        self.record("work in progress", job=job, available=self.north()["available"])
        assert self.north()["available"] == 8
        return job

    def finish(self, job, *, delay=False, inspection=False):
        if delay:
            self.tick()
            assert self.checkpoint()["clock"] == iso(STOP + 4 * HOUR)
        work = self.tech.send(job)
        end = STOP + (1 if inspection else 3) * HOUR
        body = {
            "finding": "suspected_confirmed",
            "work_performed": "Inspection only" if inspection else "Replaced pump",
            "action_kind": "inspection" if inspection else "corrective",
            "downtime_start_at": work["started_at"],
            "downtime_end_at": iso(end),
            "check_evidence": {
                "profile": "general",
                "observed_at": iso(end),
                "result": "passed",
                "reference": "Bearing checked",
            },
        }
        if not inspection:
            body["costs"] = [{"kind": "parts", "currency": "INR", "amount_minor": 125000}]
        result = self.tech.send(job + "/complete", body, version=work["version"])
        self.drain()
        assert result["outcome"] == "awaiting_evidence"
        self.record("recorded", completion=result["completions"][0])
        for _ in range(18):
            self.tick()
            current = self.planner.send(job)
            self.record(
                "verification", status=current["outcome"], basis=current["outcomes"][0]["basis"]
            )
            if current["outcome"] != "awaiting_evidence":
                break
        with db.connect(self.path) as c:
            statuses = c.exec_driver_sql(
                """SELECT observed_at,status FROM pm_availability_record
                WHERE asset_id=? AND observed_at>=? ORDER BY observed_at""",
                (work["asset_id"], STOP),
            ).all()
            assert [tuple(s) for s in statuses] == [
                (STOP, "known_unavailable"),
                (end, "known_available"),
            ]
        assert self.north()["available"] == 9
        assert current["alert"]["id"] == work["alert_id"]
        if inspection:
            assert current["outcome"] == "follow_up_required"
            assert current["alert"]["state"] == "acknowledged"
            return
        assert current["outcome"] == "resolved"
        assert current["outcomes"][0]["basis"]["healthy_samples"] == 5
        assert (
            next(a for a in self.north()["assets"] if a["tag"] == "LV-07")["condition"] == "healthy"
        )
        closed = self.planner.send(
            "/alerts/" + work["alert_id"] + "/close",
            {"reason": "confirmed_resolution"},
            version=current["alert"]["version"],
        )
        assert closed["state"] == "closed" and not self.warning()
        events = self.planner.send("/history?job=" + work["id"] + "&limit=200")
        actions = {item["action"] for item in events["items"]}
        self.record("closed", alert_id=closed["id"], actions=sorted(actions))
        assert {
            "action.approve",
            "booking.confirm",
            "job.completed",
            "outcome.assessed",
        } <= actions, actions
        self.costs(work)

    def costs(self, work):
        asset = next(
            a
            for a in self.planner.send("/cost-assumptions")["assets"]
            if a["id"] == work["asset_id"]
        )
        version = self.planner.send(
            "/cost-assumptions",
            {
                "name": "June breakdown comparison",
                "group_id": asset["group_id"],
                "equipment_type_id": asset["equipment_type_id"],
                "alternative": "breakdown",
                "downtime_min": 600,
                "currency": "INR",
                "reason": "Compare observed and assumed outages.",
            },
            201,
        )
        report = self.leader.send(
            "/cost-comparisons",
            {
                "asset_ids": [work["asset_id"]],
                "assumption_set_id": version["id"],
                "from_date": "2026-06-01",
                "to_date": "2026-06-30",
            },
        )
        self.record("comparison", report=report)
        values = report["result"]
        assert values["planned"]["observed_min"] == 180
        assert values["alternative"]["downtime_min"] == 600
        assert (
            values["difference"]["minutes"] == 420 and values["difference"]["basis"] == "estimated"
        )

    def reset(self):
        before = self.checkpoint()
        result = self.planner.send("/feed/reset", self.planner.command(confirm=True))
        assert result["signed_out"]
        self.planner = Session(self.site, "pm_planner")
        assert self.checkpoint()["clock"] == iso(START)
        with db.connect(self.path) as c:
            name = c.exec_driver_sql(
                "SELECT json_extract(new_json,'$.archive') FROM core_audit_event ORDER BY seq LIMIT 1"
            ).scalar()
            assert (
                backup.verify_archive(self.path.parent / "archive" / name)["run_id"]
                == before["run_id"]
            )
            original = fixtures.load_manifest(c)["digest"]
        self.record("reset", archive=name, digest=original)

    def unattended(self):
        original = self.warning()["id"]
        while parse_instant(self.checkpoint()["clock"]) < START + 17 * DAY:
            self.tick()
            warning = self.warning()
            assert warning["id"] == original
            if (
                warning["urgency_reasons"]["T"] == 4
                and "threshold" in warning["urgency_reasons"]["time"]
            ):
                self.record(
                    "unattended threshold", alert_id=original, urgency=warning["urgency_reasons"]
                )
                return
        raise AssertionError("Unattended branch did not reach the maintenance threshold.")


def fork(source, folder):
    folder.mkdir()
    with db.connect(source.path) as c:
        backup._sqlite_copy(c.connection.driver_connection, folder / "aimi.db")
    return Journey(folder, source.site[1])


def main(folder):
    folder.mkdir(parents=True)
    demo.prepare(folder)
    trial = Journey(folder, folder / "demo-accounts.txt")
    trial.decision_point()
    repair = fork(trial, folder / "replacement")
    job = repair.schedule()
    delayed = fork(repair, folder / "delayed")
    repair.finish(job)
    delayed.finish(job, delay=True)
    inspect = fork(trial, folder / "inspection")
    inspect.finish(inspect.schedule(True), inspection=True)
    fork(trial, folder / "unattended").unattended()
    repair.reset()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
