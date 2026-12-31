"""Run a single consent generation in the API process against the real ASGI app.

The feed still owns simulation and the leased worker still owns processing and
rendering. No credentials or session capabilities are persisted by this driver.
"""

import asyncio
import hashlib
import json
import threading
import time
from dataclasses import dataclass

import httpx2

from aimi.core import auth, commands, db
from aimi.core.clock import iso, now_ms, parse_instant
from aimi.core.errors import Problem

from . import fixtures, runs
from . import playback_control as control

PM = "/api/v1/pm"
ORIGIN = "http://127.0.0.1"
TIMEOUT = 30
POLL = 0.25
# Wall time reserved for explanation while the clock is held at recorded events.
# June travels about eleven synthetic days. Budget the remainder across reviews.
REVIEWS = {
    "quick": (5, 10, 15, 10, 5, 10),
    "standard": (8, 12, 18, 13, 8, 14),
    "technical": (60, 90, 95, 90, 55, 95),
}


class Held(Exception):
    pass


class Ended(Exception):
    pass


def pending_confirmation(result, warning, clock, cutoff, speed):
    """Allow one more published interval for a pending class before proposing work."""
    if not result or result["reason"] != "unconfirmed_pattern":
        return False
    state = result["explanation"].get("state") or {}
    # Only at first visibility. Repeated readings at the same usage boundary
    # cannot count towards confirmation. Leave room for two service days.
    interval = 2 * speed * fixtures.HOUR
    next_batch = clock + interval
    return bool(
        result["model_version_id"]
        and state.get("candidate")
        and state.get("streak") == 2
        and not state.get("review")
        and warning["urgency"] in {"low", "medium"}
        and not warning["first_overdue_act_by_date"]
        and warning["severity"] != "critical"
        and not warning["urgency_reasons"].get("gap")
        and clock - interval < parse_instant(warning["visible_at"]) <= clock
        and next_batch < cutoff
        and warning["act_by_date"]
        and warning["act_by_date"] > iso(next_batch + 3 * fixtures.DAY)[:10]
    )


def awaiting_corroboration(selected, warning, recommendation, next_batch, cutoff):
    """Keep a supported model warning open while collecting directional evidence."""
    evidence = recommendation["what_changed"]
    classification = evidence.get("explanation", {})
    return bool(
        selected
        and selected["status"] == "available"
        and selected["method"] == "model"
        and "model" in warning["urgency_reasons"].get("methods", [])
        and classification.get("decision") == "provisional_known"
        and classification.get("problem_class") == warning["issue_group"]
        and classification.get("reason") is None
        and not recommendation["evidence_gaps"]
        and not evidence.get("conflicts")
        and warning["urgency"] in {"low", "medium", "high"}
        and warning["severity"] != "critical"
        and not warning["first_overdue_act_by_date"]
        and not warning["urgency_reasons"].get("gap")
        and next_batch < cutoff
        and warning["act_by_date"] > iso(next_batch + 3 * fixtures.DAY)[:10]
    )


@dataclass
class Dispatch:
    generation: str
    project: object


def launch(app, run_id, generation, planner, password):
    driver = Driver(app, run_id, generation)
    threading.Thread(
        target=asyncio.run,
        args=(driver.run(planner, password),),
        daemon=True,
        name="supervised-playback",
    ).start()


def _check(response):
    if response.headers.get("X-Data-Origin") != "synthetic":
        raise Held("Missing synthetic origin. Check the service before resuming.")
    if not 200 <= response.status_code < 300:
        problem = response.json()
        raise Held(f"{problem['code']} · {problem['title']}")


def _client(app):
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app, client=("127.0.0.1", 0)),
        base_url=ORIGIN,
        headers={"Origin": ORIGIN},
        trust_env=False,
    )


def verified_basis(job):
    """Planner overrides or superseded checks are not evidence of a successful run."""
    outcome = next(iter(job["outcomes"]), {})
    completion = next(iter(job["completions"]), {})
    basis = outcome.get("basis", {})
    if (
        job["status"] != "completed"
        or job["outcome"] != "resolved"
        or outcome.get("overridden_by")
        or not completion.get("id")
        or basis.get("completion_id") != completion["id"]
        or basis.get("check_result") != "passed"
        or basis.get("healthy_samples", 0) < 5
        or not basis.get("before")
        or len(basis.get("after", [])) < 5
    ):
        raise Held("The latest completion needs a passed check and five verified readings.")
    return basis


def business_digest(p, job, basis):
    """Compare decisions, effective work and measurements, never generated IDs."""
    completion = job["completions"][0]

    def signals(rows):
        return sorted((r["code"], r["unit"], r["value"], r.get("observed_at")) for r in rows)

    return commands.digest(
        {
            "actions": list(p["trace"].items()),
            "work": {
                k: completion[k]
                for k in ("finding", "work_performed", "downtime_start_at", "downtime_end_at")
            },
            "before": signals(basis["before"]),
            "after": [(s["observed_at"], signals(s["signals"])) for s in basis["after"]],
            "facts": {
                k: p["facts"].get(k)
                for k in (
                    "method",
                    "forecast_method",
                    "detectors",
                    "first_warning",
                    "deadline",
                    "forecasts",
                    "window_start",
                    "window_end",
                    "readiness",
                    "stop_readiness",
                    "actual_minutes",
                    "assumed_minutes",
                    "estimated_minutes",
                    "outcome",
                    "verification_samples",
                )
            },
        }
    )


class Driver:
    def __init__(self, app, run_id, generation):
        self.app = app
        self.path = app.state.db_path
        self.run_id = run_id
        self.generation = generation

    async def run(self, planner, password):
        sessions = self.app.state.playback_sessions
        async with _client(self.app) as owner, _client(self.app) as technician:
            try:
                owner.cookies.set(auth.COOKIE, planner)
                owner.headers["X-CSRF-Token"] = auth.csrf(planner)
                signed = await technician.post(
                    "/api/v1/auth/login", json={"username": "pm_technician", "password": password}
                )
                del password
                _check(signed)
                technician.headers["X-CSRF-Token"] = signed.json()["csrf_token"]
                sessions[self.generation] = {
                    "planner": planner,
                    "technician": technician.cookies[auth.COOKIE],
                }
                del signed
                self.clients = {"planner": owner, "technician": technician}
                await self.perform()
            except Ended:
                pass
            except (Held, Problem) as exc:
                message = exc.title if isinstance(exc, Problem) else str(exc)
                control.interrupt(self.app, self.generation, message)
            except Exception:  # noqa: BLE001 - interrupted ASGI calls must fail closed, without leaking credentials.
                control.interrupt(
                    self.app,
                    self.generation,
                    "An action was interrupted. Renew consent to reconcile the recorded effects.",
                )
            finally:
                if sessions.pop(self.generation, None):
                    await technician.post("/api/v1/auth/logout")

    def live(self, c):
        run = runs.current(c, self.run_id)
        cp = runs.checkpoint(run)
        p = cp.get("playback", {})
        if p.get("generation") != self.generation or p["state"] != "running":
            raise Ended()
        control.authorize(c, self.app, p)
        return run, cp, p

    def refresh(self):
        with db.connect(self.path) as c:
            c.exec_driver_sql("BEGIN")
            run, cp, p = self.live(c)
            feed = runs.feed_row(c)
            self.p, self.target = p, p["target"]
            self.facts, self.marks = p["facts"], p["marks"]
            self.clock, self.version = feed["batch_to_at"], run["version"]
            self.speed, self.points = feed["speed"], feed["pause_points_on"]
            self.running = feed["state"] == "running"
            self.seq = cp.get("processed_seq", 0)
            self.pending = self.seq != feed["batch_no"] or runs.owned(c)
            self.replay = cp.get("replay", {})

    def change(self, phase, message, **facts):
        def apply(c):
            _, cp, p = self.live(c)
            p["phase"], p["message"] = phase, message
            p["facts"].update(facts)
            if phase == "Summary":
                control._state(p, "done", now_ms(), message)
                cp.pop("next_action_at", None)
            control.transition(c, cp, control.actor(c, p), phase.lower())

        db.write(self.path, apply)
        if phase != "Summary":
            self.refresh()

    async def review(self, index):
        if self.p["journey"] != "J1":
            return
        mode = self.p["mode"]
        budget = REVIEWS[mode]
        if not budget[index]:
            return
        # Use active time, excluding presenter holds. Slow processing consumes
        # review time first. Never skip a predicate or increase the feed speed.
        speed, target = control.MODES[mode]
        travel = (self.clock - fixtures.START) / fixtures.HOUR * 1.5 / speed
        due = travel + sum(budget[: index + 1]) if index < 5 else target - 4
        elapsed = control.durations(self.p, now_ms())[0] / 1000
        deadline = time.monotonic() + max(0, due - elapsed)
        while (remaining := deadline - time.monotonic()) > 0:
            await asyncio.sleep(min(remaining, 1))
            self.refresh()

    async def read(self, route, *, role="planner"):
        self.refresh()
        reply = await self.clients[role].get(PM + route)
        _check(reply)
        return reply.json()

    async def write(
        self,
        name,
        path,
        data,
        *,
        role="planner",
        version=None,
        method="POST",
        project=lambda r: True,
        run_command=False,
        boundary=None,
        each=False,
    ):
        self.refresh()
        if name and name in self.marks:
            return self.marks[name]
        if run_command:
            data = dict(data, run_id=self.run_id, expected_version=self.version)
            version = version or self.version

        def intent(c):
            run, cp, p = self.live(c)
            if run["version"] != self.version or runs.owned(c):
                raise Problem(409, "VERSION_CONFLICT")
            scheduled = self.replay.get("trace", {}).get(name)
            if scheduled is not None and self.clock != scheduled:
                raise Held("The saved synthetic action time differs. Review before proceeding.")
            if boundary is not None:
                cp["next_action_at"] = boundary
                p["hold_each"] = each
            key = commands.digest([self.run_id, len(p["steps"]) + 1, path, name])
            p["intent"] = {
                "name": name,
                "actor": p[role + "_id"],
                "path": path,
                "key": key,
                "version": self.version,
                "expected": version or self.version,
                "digest": commands.digest(data),
            }
            control.save(c, cp)
            return key

        key = db.write(self.path, intent)
        headers = {"Idempotency-Key": key}
        if version is not None:
            headers["If-Match"] = f'"{version}"'
        token = control.DISPATCH.set(Dispatch(self.generation, project))
        try:
            response = await self.clients[role].request(
                method, PM + path, json=data, headers=headers
            )
            _check(response)
        finally:
            control.DISPATCH.reset(token)
        self.refresh()
        return self.marks.get(name)

    async def wait(self):
        self.refresh()
        deadline, last = time.monotonic() + TIMEOUT, self.seq
        extended = False
        while self.running or self.pending:
            if self.seq > last:
                last, deadline = self.seq, time.monotonic() + TIMEOUT
                extended = False
            if time.monotonic() >= deadline:
                with db.connect(self.path) as c:
                    c.exec_driver_sql("BEGIN")
                    _, cp, _ = self.live(c)
                    if cp.get("processed_seq", 0) != last:
                        self.refresh()
                        continue
                    task = c.exec_driver_sql(
                        """SELECT status,lease_until_at FROM core_task
                           WHERE dedupe_key=? ORDER BY rowid DESC LIMIT 1""",
                        (json.dumps([self.run_id, "pm.batch", str(last + 1)]),),
                    ).first()
                if not extended and task and task.status == "running" and task.lease_until_at:
                    remaining = (task.lease_until_at - now_ms()) / 1000
                    if remaining > 0:
                        # Honor the current attempt once, even if it is retried.
                        deadline = time.monotonic() + remaining + 1
                        extended = True
                        continue
                detail = {
                    "queued": "The next batch is queued. Check that the worker is running.",
                    "running": "The worker did not publish the next batch within its allowed time.",
                    "failed": "The worker failed to process the next batch. Check the worker log.",
                }.get(task.status if task else None, "Check that the simulator is publishing.")
                raise Held(f"No processed interval within the playback timeout. {detail}")
            await asyncio.sleep(POLL)
            self.refresh()

    async def advance(self, boundary, *, each=False):
        self.refresh()
        if self.clock >= boundary:
            raise Held("The required evidence is absent at the intervention boundary.")
        await self.write(None, "/feed/start", {}, run_command=True, boundary=boundary, each=each)
        await self.wait()
        if self.clock > boundary:
            raise Held("The feed passed a required boundary. Review the run.")

    async def group(self):
        groups = (await self.read("/readiness"))["items"]
        for group in groups:
            asset = next(
                (
                    a
                    for a in group["assets"]
                    if a.get("id", a.get("asset_id")) == self.target["asset_id"]
                ),
                None,
            )
            if asset:
                return f"{group['available']}/{group['total']}", asset["condition"]
        raise Held("The target parent is missing from scoped readiness.")

    async def setup(self):
        self.refresh()
        if self.p["phase"] == "Healthy":
            opening, condition = await self.group()
            if condition != "healthy":
                raise Held("S01 requires a recorded healthy baseline for this parent.")
            self.change(
                "Healthy", "S01 verified against the opening parent condition.", readiness=opening
            )
            await self.review(0)
        speed = control.MODES[self.p["mode"]][0]
        if self.speed != speed:
            await self.write(None, "/feed/speed", {"speed": speed}, method="PUT", run_command=True)
        if not self.points:
            await self.write(
                None, "/feed/pause-points", {"enabled": True}, method="PUT", run_command=True
            )
        if self.p["phase"] == "Healthy":
            self.change("Monitoring", "Waiting for the first recorded anomaly and alert.")
        self.cutoff = fixtures.START + (
            9 * fixtures.DAY + 2 * fixtures.HOUR if self.p["journey"] == "J1" else 32 * fixtures.DAY
        )
        if self.p["journey"] != "J1" and "scenario_start" not in self.marks:
            scenario = await self.write(
                "scenario",
                "/runs/" + self.run_id + "/scenarios",
                {
                    "component_id": self.target["component_id"],
                    "profile_id": self.target["profile_id"],
                    "code": "S05",
                    "variant": "directional",
                    "channels": [self.p["driver"]],
                    "days": 30,
                    "severity": 1.0,
                    "start_at": iso(fixtures.START),
                },
                run_command=True,
                project=lambda r: r["id"],
            )
            await self.write(
                "scenario_start",
                f"/scenarios/{scenario}/commands",
                {"action": "start"},
                run_command=True,
                version=1,
                boundary=self.cutoff,
            )
        await self.wait()

    async def decision(self):
        cid = self.target["component_id"]
        while True:
            alert = next(
                (
                    a
                    for a in (await self.read("/alerts?limit=200"))["items"]
                    if a["component_id"] == cid
                ),
                None,
            )
            if not alert:
                if self.facts.get("alert_id"):
                    raise Held("The first warning is no longer open. Review the recorded decision.")
                await self.advance(self.cutoff)
                continue
            path = "/alerts/" + alert["id"]
            if self.facts.get("alert_id", alert["id"]) != alert["id"]:
                raise Held("The first warning changed. Review the new evidence.")
            if not self.facts.get("alert_id"):
                self.change(
                    "Warning",
                    "First alert recorded. Comparing the available evidence.",
                    alert_id=alert["id"],
                    first_warning=alert["visible_at"],
                    method=alert["method"],
                )
                await self.review(1)
            warning = await self.read(path)
            if not warning["recommendations"]:
                raise Held("A current recommendation is required. Review the evidence.")
            rec = warning["recommendations"][0]
            options = [r for r in rec["options"] if r["action_kind"] == "corrective"]
            if warning["issue_group"] in (None, "unclassified"):
                raise Held(
                    "Unclassified evidence. Open the alert for inspection and planner review."
                )
            deadline = warning["act_by_date"]
            supported = deadline and (
                self.p["journey"] != "J1" or "2026-06-11" <= deadline <= "2026-06-15"
            )
            if not supported:
                await self.advance(self.cutoff, each=True)
                continue
            forecasts = (await self.read(f"/components/{cid}/forecasts?limit=10"))["items"]
            selected = next((f for f in forecasts if f["id"] == warning["forecast_id"]), None)
            if not rec["failure_mode_id"] or not options:
                next_batch = self.clock + 2 * self.speed * fixtures.HOUR
                # A forecast can remain current across stopped intervals, even
                # when its issuing assessment has aged off the results page.
                if awaiting_corroboration(selected, warning, rec, next_batch, self.cutoff):
                    self.change(
                        "Warning",
                        "Model warning confirmed. Checking the next readings for corrective evidence.",
                    )
                    await self.advance(next_batch)
                    continue
                raise Held(
                    "No supported corrective option. Open the alert for inspection and planner review."
                )
            if not selected or selected["status"] != "available" or not rec["provisional"]:
                raise Held("This recommendation lacks a supported current forecast.")
            methods = (await self.read(f"/components/{cid}/model-results?limit=10"))["items"]
            result = next((r for r in methods if r["id"] == selected["model_result_id"]), None)
            if (
                selected["method"] == "formula"
                and sum(s["action"] == "warning" for s in self.p["steps"]) == 1
                and pending_confirmation(result, warning, self.clock, self.cutoff, self.speed)
            ):
                self.change(
                    "Warning",
                    "Pattern awaiting confirmation. Comparing one more interval before approval.",
                )
                await self.advance(self.cutoff, each=True)
                continue
            self.change(
                "Proposed",
                "Review forecast support before approval. No automatic exceptions.",
                deadline=deadline,
                fallback=result["reason"] if result else None,
                forecast_method=selected["method"],
                detectors=sorted(warning["urgency_reasons"].get("methods", [])),
                forecasts=[
                    f"{r['method']} · {r['issued_at']} · act by {r['act_by_date'] or 'unknown'}"
                    + (f" · {r['unavailable_reason']}" if r["unavailable_reason"] else "")
                    for r in forecasts[:3]
                ],
            )
            await self.review(2)
            latest = await self.read(path)
            if (
                latest["version"] != warning["version"]
                or latest["recommendations"][0]["id"] != rec["id"]
            ):
                raise Held("The latest recommendation changed. Recheck the evidence.")
            owner = self.p["planner_id"]
            option = options[0]
            if latest["state"] != "acknowledged":
                await self.write(
                    "acknowledge",
                    path,
                    {
                        "state": "acknowledged",
                        "owner_user_id": owner,
                        "review_date": deadline,
                        "next_action": option["name"],
                    },
                    method="PATCH",
                    version=latest["version"],
                )
            return await self.write(
                "decision",
                f"/recommendations/{rec['id']}/decisions",
                {
                    "owner_user_id": owner,
                    "action_option_id": option["id"],
                },
                project=lambda r: r["job_id"],
            )

    async def book(self, path):
        job = await self.read(path)
        if (
            job["component_id"] != self.target["component_id"]
            or job["alert_id"] != self.facts["alert_id"]
        ):
            raise Held("The job is no longer linked to the selected alert.")
        if job["technician_user_id"] not in (None, self.p["technician_id"]):
            raise Held("The job was reassigned. Recheck technician authority.")
        if "assign" not in self.marks:
            await self.write(
                "assign",
                path,
                {"technician_user_id": self.p["technician_id"]},
                method="PATCH",
                version=job["version"],
            )
            job = await self.read(path)
        if "booking" not in self.marks:

            def project(r):
                selected = next((w for w in r["candidates"] if w["id"] == r["selected_id"]), None)
                return {
                    "id": r["id"],
                    "result": r["result"],
                    "selected": selected,
                    "windows": [
                        f"{w['start_at']} · {w['status']} · {w['source']}"
                        for w in r["candidates"][:10]
                    ],
                    "checks": sorted(
                        {
                            f"{check['name']} · {check['status']}"
                            for w in r["candidates"]
                            for check in w["checks"]
                        }
                    ),
                }

            evaluation = await self.write(
                "evaluate", path + "/schedule-evaluations", {}, project=project
            )
            selected = evaluation["selected"]
            self.change(
                "Proposed",
                "Comparing windows, crew, stock and readiness constraints.",
                windows=evaluation["windows"],
                checks=evaluation["checks"],
            )
            await self.review(3)
            if evaluation["result"] != "recommended" or not selected or not selected["can_book"]:
                raise Held("No fully supported booking window. Resolve the resource conflicts.")
            await self.write(
                "allocate",
                path + "/allocations",
                {"start_at": selected["start_at"]},
                version=job["version"],
            )
            job = await self.read(path)
            await self.write(
                "booking",
                path + "/booking",
                {
                    "evaluation_id": evaluation["id"],
                    "candidate_id": selected["id"],
                },
                version=job["version"],
                project=lambda r: {k: r[k] for k in ("id", "start_at", "end_at")},
            )
        receipt = self.marks["booking"]
        if (await self.read(path))["booking_id"] != receipt["id"]:
            raise Held("The booking changed. Recheck the assigned window.")
        # A manual reschedule retains the booking ID. Never resume the old dates.
        current = (await self.read("/bookings?limit=200"))["items"]
        booking = next((b for b in current if b["id"] == receipt["id"]), None)
        if (
            not booking
            or booking["job_id"] != job["id"]
            or booking["confirmed_by"] != self.p["planner_id"]
            or booking["exception_reason"]
            or not booking["allocations"]
        ):
            raise Held("Review the approved booking and active reservations before proceeding.")
        if "begin" not in self.marks:
            self.change(
                "Booked",
                "Reservation confirmed. Waiting for the booked interval.",
                window_start=booking["start_at"],
                window_end=booking["end_at"],
            )
            await self.reach(booking["start_at"])
            job = await self.read(path, role="technician")
            await self.write(
                "begin",
                path + "/start",
                {"started_at": booking["start_at"]},
                version=job["version"],
                role="technician",
            )
        return booking

    async def reach(self, at):
        target = parse_instant(at)
        while self.clock < target:
            await self.advance(target)
        if self.clock != target:
            raise Held("The actual interval differs from the reserved window. Review the job.")

    async def complete(self, path, booking):
        self.change(
            "Working", "Assigned technician started. Waiting for the actual service interval."
        )
        await self.reach(booking["end_at"])
        during, _ = await self.group()
        self.change(
            "Working", "Checking parent readiness and recorded work.", stop_readiness=during
        )
        await self.review(4)
        job = await self.read(path, role="technician")
        end = booking["end_at"]
        if job["started_at"] != booking["start_at"] or job["status"] != "in_progress":
            raise Held("The assigned job is not in progress in the booked interval.")
        if job["profile"] == "A04":
            event = await self.write(
                "subsystem",
                f"/components/{job['component_id']}/subsystem-status",
                {
                    "check_id": job["code"],
                    "status": "available",
                    "observed_at": end,
                    "reason": "Independent synthetic self-test.",
                },
                project=lambda r: r["event_id"],
            )
            check = {
                "profile": "A04",
                "observed_at": end,
                "subsystem_event_id": event,
                "self_test_reference": job["code"],
            }
        else:
            check = {
                "profile": "general",
                "observed_at": end,
                "reference": job["code"],
                "result": "passed",
            }
        await self.write(
            "complete",
            path + "/complete",
            {
                "finding": "suspected_confirmed",
                "work_performed": job["action_name"],
                "action_kind": job["action_kind"],
                "downtime_start_at": job["started_at"],
                "downtime_end_at": end,
                "check_evidence": check,
            },
            version=job["version"],
            role="technician",
        )

    async def verify(self, path, booking):
        self.change("Evidence", "Waiting for recorded post-service observations.")
        end = parse_instant(booking["end_at"])
        while True:
            job = await self.read(path)
            if job["outcome"] == "follow_up_required":
                self.change(
                    "Review",
                    "Persistent abnormality. Review the follow-up recommendation.",
                    outcome=job["outcome"],
                )
                alert = await self.read("/alerts/" + job["alert_id"])
                if alert["recommendations"] and not alert["recommendations"][0]["decision_id"]:
                    self.change(
                        "Proposed", "A new recommendation is available for supervised review."
                    )
                raise Held("Follow-up required. Review the new proposal before taking any action.")
            if job["outcome"] == "resolved":
                verified_basis(job)
                break
            if job["outcome"] != "awaiting_evidence":
                raise Held("Missing verification evidence. Review the work record.")
            boundary = (
                min(end + 3 * fixtures.DAY, self.clock + 2 * fixtures.HOUR)
                if job["profile"] == "A04"
                else end + 3 * fixtures.DAY
            )
            await self.advance(boundary, each=True)
        readiness, condition = await self.group()
        if condition != "healthy":
            raise Held("The verified condition is not healthy. Review the parent before closure.")
        await self.write(
            "close",
            "/alerts/" + job["alert_id"] + "/close",
            {"reason": "confirmed_resolution"},
            version=job["alert"]["version"],
        )
        self.change(
            "Evidence",
            "The planner closed the verified alert.",
            outcome=job["outcome"],
            readiness=readiness,
        )

    async def summary(self, path):
        job = await self.read(path)
        if job["alert"]["state"] != "closed" or job["outcome"] != "resolved":
            raise Held("Recheck the verified outcome and closure before creating the summary.")
        basis = verified_basis(job)
        readiness, condition = await self.group()
        if condition != "healthy" or not self.facts.get("stop_readiness"):
            raise Held("Check the parent readiness before creating the summary.")
        history = (await self.read("/history?job=" + job["id"] + "&limit=200"))["items"]
        if not {"action.approve", "booking.confirm", "job.completed", "outcome.assessed"} <= {
            e["action"] for e in history
        }:
            raise Held("The approval, booking, completion or outcome audit is incomplete.")
        asset = next(
            a
            for a in (await self.read("/cost-assumptions"))["assets"]
            if a["id"] == job["asset_id"]
        )
        version = await self.write(
            "assumption",
            "/cost-assumptions",
            {
                "name": "Supervised breakdown comparison",
                "group_id": asset["group_id"],
                "equipment_type_id": asset["equipment_type_id"],
                "alternative": "breakdown",
                "downtime_min": 600,
                "currency": "INR",
                "reason": "Compare observed work and an assumed outage.",
            },
            project=lambda r: r["id"],
        )
        comparison = await self.write(
            "compare",
            "/cost-comparisons",
            {
                "asset_ids": [job["asset_id"]],
                "assumption_set_id": version,
                "from_date": "2026-06-01",
                "to_date": iso(self.clock + fixtures.DAY)[:10],
                "save": True,
            },
            project=lambda r: r["result"],
        )
        completed = job["completions"][0]
        actual = parse_instant(completed["downtime_end_at"]) - parse_instant(
            completed["downtime_start_at"]
        )
        if (
            comparison["planned"]["observed_min"] != actual / 60_000
            or comparison["difference"]["minutes"] is None
        ):
            raise Held("Reconcile observed service and estimated savings before reporting.")
        self.change(
            "Evidence",
            "Reviewing recorded downtime and the assumed 600-minute breakdown.",
            readiness=readiness,
            outcome=job["outcome"],
            verification_samples=basis["healthy_samples"],
            actual_minutes=comparison["planned"]["observed_min"],
            assumed_minutes=comparison["alternative"]["downtime_min"],
            estimated_minutes=comparison["difference"]["minutes"],
        )
        await self.review(5)
        report = await self.write(
            "summary",
            "/reports",
            {
                "kind": "summary",
                "format": "pdf",
                "scope_ids": [self.target["asset_group_id"]],
                "from_at": iso(fixtures.START),
                "to_at": iso(self.clock),
                "as_of": iso(self.clock),
            },
            project=lambda r: r["report_id"],
        )
        deadline = time.monotonic() + TIMEOUT
        while True:
            info = await self.read(f"/reports/{report}")
            if info["state"] == "ready":
                break
            if info["state"] == "failed" or time.monotonic() >= deadline:
                raise Held("The scoped summary did not render. Check the worker and report status.")
            await asyncio.sleep(POLL)
        file = await self.clients["planner"].get(PM + f"/reports/{report}/file")
        _check(file)
        if (
            info["run_id"] != self.run_id
            or info["report_id"] != report
            or info["kind"] != "summary"
            or info["format"] != "pdf"
            or file.headers.get("Content-Type") != "application/pdf"
            or not file.content.startswith(b"%PDF")
            or len(file.content) != info["size"]
            or hashlib.sha256(file.content).hexdigest() != info["digest"]
            or info["digest"] != file.headers.get("X-Content-SHA256")
        ):
            raise Held("The summary failed PDF integrity checks.")
        digest = business_digest(self.p, job, basis)
        previous = self.replay.get("result_digest")
        self.change(
            "Summary",
            "Verified closure and scoped PDF are ready.",
            report_id=report,
            result_digest=digest,
            matches_previous=previous == digest if previous else None,
        )

    async def perform(self):
        await self.setup()
        job_id = self.marks.get("decision") or await self.decision()
        path = "/jobs/" + job_id
        booking = await self.book(path)
        if "complete" not in self.marks:
            await self.complete(path, booking)
        if "close" not in self.marks:
            await self.verify(path, booking)
        await self.summary(path)
