"""Isolated V3.2 domain replays for #59–62, using the HTTP clients and real worker.

Run with the project Python and backend on PYTHONPATH. Examples:
    python backend/tests/domain_journey.py .artifacts/domain-replay --cases M01 A04 N03
    python backend/tests/domain_journey.py .artifacts/all-domains --repeat 2 --untreated

A fresh directory is mandatory. Keep local accounts, archives and databases private.
Only the business evidence JSON files are intended for review.
"""

import argparse
import json
import shutil
import traceback
from pathlib import Path
from time import perf_counter

from aimi.api import create_app
from aimi.cli import demo
from aimi.core import backup, db
from aimi.core.clock import iso, parse_instant
from aimi.feed.simulation import DAY, HOUR, script_digest
from aimi.ml import artifacts
from aimi.pm import fixtures
from june_journey import Journey
from test_simulator_api import Session

START = fixtures.START
CASES = {
    "M01": ("factory", "M-01", "M01", "corrective"),
    "A04": ("air", "A-04", "A04", "corrective"),
    "N03": ("marine", "N-01", "N03", "corrective"),
    "A04-inspect": ("air", "A-04", "A04", "inspection"),
    "L03": ("land-extra", "LT-02", "L03", "corrective"),
    "L04": ("land-extra", "LB-01", "L04", "inspection"),
    "L05": ("land-extra", "LG-01", "L05", "corrective"),
    "M03": ("factory", "M-03", "M03", "corrective"),
    "M04": ("factory", "M-04", "M04", "corrective"),
    "A03": ("air", "A-03", "A03", "corrective"),
    "A05": ("air", "A-05", "A05", "inspection"),
    "N04": ("marine", "N-03", "N04", "corrective"),
}
PRIMARY = {"M01", "A04", "N03"}


class Held(Exception):
    """The actual evidence did not allow a requested action."""


def reset(site, fixture):
    admin = Session(site, "platform_admin")
    admin.send("/feed/reset", admin.command(confirm=True, fixture=fixture))


def account(session):
    response = session.client.get("/api/v1/auth/me")
    assert response.status_code == 200
    return response.json()["user"]["id"]


def warning_intervals(crossing, alert_visible_at, batch_visible_at):
    """Credit only the warning lead a planner could use after the batch finished."""
    recorded = parse_instant(alert_visible_at)
    available = parse_instant(batch_visible_at)
    assert recorded <= available
    return {
        "recorded_alert_interval_hours": (crossing - recorded) / HOUR,
        "warning_lead_hours": (crossing - available) / HOUR if crossing > available else None,
    }


def paired_trial(trial, control, replicate):
    """Check that the branches match up to the first warning and preserve both clocks."""
    assert trial["run_id"] != control["run_id"]
    keys = (
        "case",
        "fixture",
        "digest",
        "profile_digest",
        "script_digest",
        "seed",
        "version",
        "method",
        "first_identified_at",
        "visible_at",
        "batch_visible_at",
    )
    assert all(trial[k] == control[k] for k in keys)
    intervals = warning_intervals(
        parse_instant(control["observed_crossing"]), trial["visible_at"], trial["batch_visible_at"]
    )
    assert intervals["warning_lead_hours"] is not None
    return {
        **{k: trial[k] for k in keys},
        "replicate": replicate,
        "intervention": trial["run_id"],
        "control": control["run_id"],
        "start_at": trial["start_at"],
        "end_at": trial["end_at"],
        "during": trial["during"],
        "outcome": trial["outcome"],
        "observed_crossing": control["observed_crossing"],
        **intervals,
        "estimated_lead_hours": intervals["warning_lead_hours"],
    }


def copy_releases(template, folder, source):
    """Copy only active, pinned releases from a stopped, disposable test template."""
    bundles = set()
    for version in source.exec_driver_sql("SELECT * FROM pm_model_version WHERE status='active'"):
        artifacts.inspect_version(template, version)
        digest = json.loads(version.training_json)["candidate_digest"]
        if digest in bundles:
            continue
        original = artifacts.folder(template, digest)
        target = artifacts.folder(folder, digest)
        target.mkdir(parents=True)
        for filename in ("manifest.json", "report.json", artifacts.FILE):
            shutil.copyfile(original / filename, target / filename)
        artifacts.inspect_version(folder, version)
        bundles.add(digest)
    return sorted(bundles)


class Domain(Journey):
    def __init__(self, folder, template, case):
        fixture, tag, profile, kind = CASES[case]
        folder.mkdir(parents=True)
        accounts = template / "demo-accounts.txt"
        path = folder / "aimi.db"
        with db.connect(template / "aimi.db") as source:
            bundles = copy_releases(template, folder, source)
            backup._sqlite_copy(source.connection.driver_connection, path)
        reset((create_app(path), accounts), fixture)
        super().__init__(folder, accounts)
        self.case = case
        self.profile = profile
        self.fixture = fixture
        self.kind = kind
        with db.connect(self.path) as c:
            m = fixtures.load_manifest(c)
        assert m["fixture"] == fixture and m["planning_recipe"] == "odd-even-v1"
        assert m["script_digest"] == script_digest(fixture)
        assert m["history"]["accepted"] == m["slots_per_hour"] * 60 * 24
        assert m["slots_per_hour"] == (8 if fixture == "land-extra" else 10)
        self.manifest = m
        self.target = next(p for p in m["components"] if p["tag"] == tag and p["code"] == profile)
        self.cid = self.target["component_id"]
        self.aid = self.target["asset_id"]
        self.driver = next(s for s in self.target["signals"] if s["slot"] == "primary")
        checkpoint = self.checkpoint()
        assert checkpoint["clock"] == iso(START)
        groups = self.groups()
        assert (
            sum(g["total"] for g in groups)
            == {"factory": 5, "air": 5, "marine": 3, "land-extra": 4}[fixture]
        )
        assert all(g["available"] == g["total"] for g in groups)
        self.summary = {
            "case": case,
            "fixture": fixture,
            "run_id": checkpoint["run_id"],
            "active_bundles": bundles,
            "digest": m["digest"],
            "profile_digest": self.target["digest"],
            "script_digest": m["script_digest"],
            "seed": m["seed"],
            "version": "3.2.0",
            "reviewer": None,
            "independent_retest": "not run",
            "evidence": str(folder.name + "/evidence.jsonl"),
        }
        self.record(
            "opening",
            **{k: v for k, v in self.summary.items() if k != "run_id"},
            history=m["history"],
            groups=groups,
            profiles=[
                {
                    "code": p["code"],
                    "tag": p["tag"],
                    "component_id": p["component_id"],
                    "environment": p["environment"],
                }
                for p in m["components"]
            ],
        )

    def groups(self):
        return [g for g in self.leader.send("/readiness")["items"] if g["total"]]

    def component(self, profile):
        return next(p for p in self.manifest["components"] if p["code"] == profile)

    def overview(self):
        if self.fixture == "air":
            sizes = {g["total"] for g in self.groups()}
            assert sizes == {2, 3}
        if self.fixture == "marine":
            five = self.component("N05")
            path = "/components/" + five["component_id"] + "/subsystem-status"
            missing = self.planner.send(path)
            assert missing["status"] == "unknown" and missing["freshness"] == "missing"
            status = self.planner.send(
                path,
                {
                    "observed_at": iso(START),
                    "check_id": "demo-startup-N05",
                    "status": "available",
                    "reason": "Separate fictional subsystem status.",
                },
                201,
            )
            assert status["status"] == "available" and status["parent_status"] == "known_available"
            self.drain()
            self.record("separate vessel subsystem status", missing=missing, recorded=status)
        if self.case == "L03":
            standard, altitude = self.manifest["components"][:2]
            assert (
                standard["profile_id"] == altitude["profile_id"]
                and standard["component_id"] != self.cid
            )
            for signal, other in zip(standard["signals"], altitude["signals"], strict=True):
                assert all(other[k] - signal[k] == 2 for k in ("low", "high", "threshold"))
            # Probe a half-hour timestamp between warm-up and first live observation.
            for offset, environment, expected in [
                (40, "standard", "healthy"),
                (30, "high_altitude", "healthy"),
                (20, "unsupported", "unassessed"),
                (10, "high_altitude", "healthy"),
            ]:
                values = [
                    {
                        "component_signal_id": s["component_signal_id"],
                        "observed_at": iso(START - offset * 60_000),
                        "value": s["low"]
                        + 0.25 * (s["high"] - s["low"])
                        - (2 if environment == "standard" else 0),
                        "unit": s["unit"],
                        "context": {
                            "environment": environment,
                            "state": "steady",
                            "load": "low",
                            "epoch": 1,
                        },
                    }
                    for s in altitude["signals"]
                ]
                received = self.planner.send("/readings", {"rows": values})
                assert received["accepted_count"] == 2
                self.drain()
                item = self.planner.send("/assets/" + self.aid)["components"][0]
                self.record(
                    "altitude context",
                    environment=environment,
                    observed=item["condition"],
                    expected=expected,
                    reasons=[q["reason"] for q in item["signals"]],
                )
                assert item["condition"] == expected
                if expected == "unassessed":
                    assert all(
                        q["reason"] == "No matching operating profile" for q in item["signals"]
                    )
                assert self.alert() is None

    def group(self):
        return next(g for g in self.groups() if g["id"] == self.target["asset_group_id"])

    def companion_evidence(self):
        """Keep the healthy neighbours' source records with each decision."""
        channels = []
        for profile in self.manifest["components"]:
            cid = profile["component_id"]
            history = self.planner.send("/components/" + cid + "/history")
            assert history["component_id"] == cid and len(history["series"]) == 2
            for series in history["series"]:
                steady = [
                    p
                    for p in series["points"]
                    if p["value"] is not None and p["context"].get("state") == "steady"
                ]
                assert steady
                channels.append(
                    {
                        "component_id": cid,
                        "profile": profile["code"],
                        "tag": profile["tag"],
                        "signal": series["code"],
                        "latest_steady": steady[-1],
                    }
                )
        self.record("companion histories", channels=channels)

    def start(self):
        planner = self.planner
        self.overview()
        path = "/runs/" + self.summary["run_id"] + "/scenarios"
        options = {
            "component_id": self.cid,
            "profile_id": self.target["profile_id"],
            "code": "S05",
            "variant": "directional",
            "channels": [self.driver["code"]],
            "days": 30,
            "severity": 1.0,
            "start_at": iso(START),
        }
        scenario = planner.send(path, planner.command(**options), 201)
        action = planner.send(
            "/scenarios/" + scenario["id"] + "/commands", planner.command(action="start"), version=1
        )
        assert action["state"] == "running" and action["effective_at"] == iso(START)
        planner.send("/feed/speed", planner.command(speed=4), method="PUT")
        self.record("scenario", scenario=scenario["id"], **options)
        # The first owner of a live interval excludes later writer commands,
        # including any command at the right hand boundary of the reservation.
        if self.checkpoint()["state"] == "paused":
            planner.send("/feed/start", planner.command())
        first = self.feed.session.send("/feed/next", planner.command())
        assert first["start_at"] == iso(START)
        refused = planner.send(
            path, planner.command(**dict(options, start_at=first["end_at"])), 409
        )
        assert refused["code"] == "VERSION_CONFLICT"
        self.feed.submit(first)
        self.drain()
        at = self.checkpoint()["clock"]
        planner.send(path, planner.command(**dict(options, start_at=at)), 422)
        self.record("first batch", current_boundary_rejected=True, owned_boundary_rejected=True)

    def alert(self):
        alerts = [a for a in self.planner.send("/alerts")["items"] if a["component_id"] == self.cid]
        assert len(alerts) <= 1
        return alerts[0] if alerts else None

    def until_warning(self, untreated=False):
        first = None
        while parse_instant(self.checkpoint()["clock"]) <= START + 32 * DAY:
            alert = self.alert()
            if alert:
                if first is None:
                    first = alert
                    self.summary.update(
                        alert_id=alert["id"],
                        method=alert["method"],
                        first_identified_at=alert["first_identified_at"],
                        visible_at=alert["visible_at"],
                        batch_visible_at=self.checkpoint()["clock"],
                    )
                    self.record("first warning", alert=alert)
                    self.companion_evidence()
                    if self.case == "L03":
                        # This branch checks context and ownership only.
                        # Unknown inputs can withhold the timing recommendation.
                        return
                    if not untreated and not alert["act_by_date"]:
                        # Six-hour shifts can finish before an eight-hour
                        # checkpoint. Inspect the next live forecast instead
                        # of repeatedly polling a stopped asset.
                        self.planner.send(
                            "/feed/speed", self.planner.command(speed=2), method="PUT"
                        )
                assert alert["id"] == first["id"]
                if untreated:
                    crossing = self.crossing()
                    if crossing is not None:
                        intervals = warning_intervals(
                            crossing, first["visible_at"], self.summary["batch_visible_at"]
                        )
                        self.record("untreated crossing", observed=iso(crossing), **intervals)
                        self.summary.update(observed_crossing=iso(crossing), **intervals)
                        assert intervals["warning_lead_hours"] is not None
                        return
                elif alert["act_by_date"]:
                    rec = self.planner.send("/alerts/" + alert["id"] + "/recommendations?limit=1")[
                        "items"
                    ][0]
                    if rec["provisional"] and any(
                        o["action_kind"] == self.kind for o in rec["options"]
                    ):
                        self.record(
                            "decision point", recommendation=rec, deadline=alert["act_by_date"]
                        )
                        return rec
            self.tick()
        raise Held("No supported recommendation or observed crossing through day 32.")

    def crossing(self):
        op = ">=" if self.driver["direction"] == "above" else "<="
        with db.connect(self.path) as c:
            return c.exec_driver_sql(
                f"""SELECT min(observed_at) FROM pm_observation
                WHERE component_signal_id=? AND observed_at>=? AND value {op} ?""",
                (self.driver["component_signal_id"], START, self.driver["threshold"]),
            ).scalar()

    def schedule(self, rec):
        option = next(o for o in rec["options"] if o["action_kind"] == self.kind)
        planner = self.planner
        if self.checkpoint()["state"] != "paused":
            planner.send("/feed/pause", planner.command())
        if self.checkpoint()["speed"] != 4:
            planner.send("/feed/speed", planner.command(speed=4), method="PUT")
        decision = planner.send(
            "/recommendations/" + rec["id"] + "/decisions",
            {
                "owner_user_id": account(planner),
                "action_option_id": option["id"],
                "reason": "Inspect the persistent deviation before replacement."
                if self.kind == "inspection"
                else None,
            },
            201,
        )
        path = "/jobs/" + decision["job_id"]
        job = planner.send(path)
        assert job["component_id"] == self.cid and job["asset_id"] == self.aid
        job = planner.send(
            path, {"technician_user_id": account(self.tech)}, method="PATCH", version=job["version"]
        )
        started = perf_counter()
        evaluated = planner.send(path + "/schedule-evaluations", {}, 201)
        elapsed = perf_counter() - started
        earliest = parse_instant(rec["created_at"]) + DAY
        pair = {}
        for item in evaluated["candidates"]:
            start = parse_instant(item["start_at"])
            day = 1 + (start - START) // DAY
            if start >= earliest:
                pair.setdefault("odd" if day % 2 else "even", item)
        self.record(
            "comparison",
            evaluation_id=evaluated["id"],
            result=evaluated["result"],
            elapsed_seconds=elapsed,
            decision=decision,
            options=pair,
        )
        if self.profile in PRIMARY:
            assert set(pair) == {"odd", "even"}
            odd = pair["odd"]
            if self.profile == "N03":
                assert odd["source"] == "downtime" and odd["added_min"] == 0
            else:
                conflict = "asset_commitment" if self.profile == "M01" else "crew"
                assert any(
                    q["name"] == conflict and q["status"] == "conflict" for q in odd["checks"]
                )
                if self.profile == "A04":
                    rejected = planner.send(
                        path + "/booking",
                        {
                            "candidate_id": odd["id"],
                            "evaluation_id": evaluated["id"],
                            "exception_reason": "Test a physically unavailable shift.",
                        },
                        409,
                        version=job["version"],
                    )
                    assert rejected["code"] == "INSUFFICIENT_STOCK"
        selected = next(
            (r for r in evaluated["candidates"] if r["id"] == evaluated["selected_id"]), None
        )
        if not selected or not selected["can_book"] or selected not in pair.values():
            raise Held("No fully confirmed candidate among the first odd and even days.")
        if self.profile in PRIMARY:
            assert selected == pair["odd" if self.profile == "N03" else "even"]
        allocations = planner.send(
            path + "/allocations", {"start_at": selected["start_at"]}, 201, version=job["version"]
        )
        site = planner.send("/assets/" + self.aid)["site"]["id"]
        assert all(a["site_id"] == site for a in allocations["allocations"])
        if self.kind == "corrective" and self.profile in PRIMARY:
            skill, kit, minutes = {
                "M01": ("Fitter", "bearing", 240),
                "A04": ("Electrician", "avionics", 180),
                "N03": ("Mechanic", "propulsion", 240),
            }[self.profile]
            assert option["skills"] == {skill: minutes} and option["parts"] == {kit: 1}
        assert (
            sum(a.get("minutes", 0) for a in allocations["allocations"]) == option["duration_min"]
        )
        assert sum(a.get("quantity", 0) for a in allocations["allocations"]) == sum(
            option["parts"].values()
        )
        booked = planner.send(
            path + "/booking",
            {"candidate_id": selected["id"], "evaluation_id": evaluated["id"]},
            201,
            version=job["version"],
        )
        self.summary.update(
            booking_id=booked["id"],
            job_id=job["id"],
            start_at=booked["start_at"],
            end_at=booked["end_at"],
            action=option["name"],
            evaluation_seconds=elapsed,
        )
        self.record("booking", choice=selected, booking=booked)
        return path, booked

    def reach(self, boundary):
        while self.checkpoint()["clock"] < boundary:
            self.tick()
        assert self.checkpoint()["clock"] == boundary

    def check(self, job, at):
        if self.profile in {"A04", "N05"}:
            route = "/components/" + self.cid + "/subsystem-status"
            before = self.planner.send(route)
            assert before["status"] == "unknown"
            current = self.planner.send(
                route,
                {
                    "check_id": job["code"],
                    "status": "available",
                    "observed_at": at,
                    "reason": "Independent synthetic self-test.",
                },
                201,
            )
            assert current["parent_status"] == "known_unavailable"
            self.record("independent subsystem check", previous=before, current=current)
            self.drain()
            return {
                "profile": self.profile,
                "observed_at": at,
                "subsystem_event_id": current["event_id"],
                "self_test_reference": job["code"],
            }
        if self.profile in {"M03", "M04"}:
            return None
        return {
            "profile": "general",
            "observed_at": at,
            "reference": job["code"],
            "result": "passed",
        }

    def work(self, path, booking):
        start, end = booking["start_at"], booking["end_at"]
        before = self.group()
        self.reach(start)
        actor = self.tech
        job = actor.send(path)
        working = actor.send(path + "/start", {"started_at": start}, version=job["version"])
        self.drain()
        self.reach(end)
        during = self.group()
        assert during["available"] == before["total"] - 1
        self.summary["during"] = [during["available"], during["total"]]
        self.record("recorded outage", during=during, job_id=working["id"])
        body = {
            "finding": "suspected_confirmed",
            "work_performed": job["action_name"],
            "action_kind": self.kind,
            "downtime_start_at": start,
            "downtime_end_at": end,
            "check_evidence": self.check(job, end),
        }
        completed = actor.send(path + "/complete", body, version=actor.send(path)["version"])
        assert completed["outcome"] == "awaiting_evidence"
        self.record(
            "completion", completion=completed["completions"][0], status=completed["outcome"]
        )
        self.drain()
        self.tick()
        after = self.group()
        assert after["available"] == after["total"]
        self.record("recorded return", group=after)
        if self.profile == "A04" and self.kind == "corrective":
            # The final two samples arrive during the next shift. Check resolution
            # before the 24-hour expiry, then continue to the explicit stale case.
            self.planner.send("/feed/speed", self.planner.command(speed=1), method="PUT")
        if self.profile in {"M03", "M04"}:
            self.correction(path, body)
        expected = "follow_up_required" if self.kind == "inspection" else "resolved"
        for _ in range(18):
            saved = actor.send(path)
            if saved["outcome"] == expected:
                break
            self.tick()
        outcome = saved["outcomes"][0]
        self.record("verification", outcome=outcome, expected=expected)
        assert saved["outcome"] == expected
        assert outcome["basis"]["epoch"] == (1 if self.kind == "inspection" else 2)
        if self.kind == "corrective":
            assert outcome["basis"]["healthy_samples"] == 5
            assert all(
                not s["unhealthy"]
                for sample in outcome["basis"]["after"]
                for s in sample["signals"]
            )
        else:
            assert saved["alert"]["state"] == "acknowledged"
        self.summary.update(
            outcome=saved["outcome"],
            samples=outcome["basis"]["healthy_samples"],
            epoch=outcome["basis"]["epoch"],
        )
        if self.case in PRIMARY:
            self.observed_duration(job, start, end)
        if self.profile == "A04" and self.kind == "corrective":
            route = "/components/" + self.cid + "/subsystem-status"
            fresh = self.planner.send(route)
            assert fresh["status"] == "available"
            while parse_instant(self.checkpoint()["clock"]) <= parse_instant(end) + DAY:
                self.tick()
            stale = self.planner.send(route)
            assert stale["freshness"] == "stale" and stale["status"] == "unknown"
            assert stale["parent_status"] == "known_available"
            self.record("self-test expiry", fresh=fresh, stale=stale)
        if self.fixture == "marine":
            n05 = self.component("N05")
            stale = self.planner.send("/components/" + n05["component_id"] + "/subsystem-status")
            assert stale["freshness"] == "stale" and stale["status"] == "unknown"
            assert stale["parent_status"] == "known_available"
            aux = self.component("N01" if self.profile == "N03" else "N02")
            history = self.planner.send("/components/" + aux["component_id"] + "/history")
            assert all(s["points"] for s in history["series"])
            with db.connect(self.path) as c:
                epochs = (
                    c.exec_driver_sql(
                        """SELECT DISTINCT json_extract(o.context_json,'$.epoch')
                    FROM pm_observation o JOIN pm_component_signal s ON s.id=o.component_signal_id
                    WHERE s.component_id=?""",
                        (aux["component_id"],),
                    )
                    .scalars()
                    .all()
                )
            assert epochs == [1]
            self.record(
                "retained auxiliary evidence",
                subsystem=stale,
                component_id=aux["component_id"],
                channels=[s["code"] for s in history["series"]],
                epochs=epochs,
            )

    def observed_duration(self, job, start, end):
        """The planned stop and completed job must count as one observed outage."""
        members = self.planner.send("/cost-assumptions")["assets"]
        member = next(r for r in members if r["id"] == self.aid)
        version = self.planner.send(
            "/cost-assumptions",
            {
                "name": f"{self.profile} synthetic breakdown comparison",
                "group_id": member["group_id"],
                "equipment_type_id": member["equipment_type_id"],
                "alternative": "breakdown",
                "downtime_min": 600,
                "currency": "INR",
                "reason": "Check distinct downtime against a ten-hour example.",
            },
            201,
        )
        report = self.leader.send(
            "/cost-comparisons",
            {
                "asset_ids": [self.aid],
                "assumption_set_id": version["id"],
                "from_date": start[:10],
                "to_date": end[:10],
            },
        )
        self.record("distinct outage", report=report)
        planned = report["result"]["planned"]
        minutes = (parse_instant(end) - parse_instant(start)) // 60_000
        assert planned["job_ids"] == [job["id"]]
        assert planned["observed_min"] == planned["downtime_min"] == minutes
        assert not planned["projected_min"] and planned["status"] == "Partial"
        self.summary["observed_min"] = planned["observed_min"]

    def correction(self, path, body):
        actor = self.tech
        job = actor.send(path)
        assert job["outcome"] == "awaiting_evidence"
        with db.connect(self.path) as c:
            sample = c.exec_driver_sql(
                """SELECT observed_at,value FROM pm_observation WHERE component_signal_id=?
              AND observed_at>=? AND json_extract(context_json,'$.state')='steady' ORDER BY observed_at DESC LIMIT 1""",
                (self.driver["component_signal_id"], parse_instant(body["downtime_end_at"])),
            ).first()
        if sample is None:
            raise Held("No comparable post-work measurement for the quality check.")
        value = sample.value
        check = {"profile": self.profile, "unit": "index", "observed_at": iso(sample.observed_at)}
        if self.profile == "M03":
            pre = next(
                r["value"] for r in job["outcomes"][-1]["basis"]["before"] if r["code"] == "D"
            )
            check.update(
                reference=job["code"],
                pre_deviation=pre,
                post_deviation=value,
                inspector=job["technician_name"],
            )
        else:
            check.update(sample_id=job["code"], measured_Q=value, disposition="accepted")
        corrected = actor.send(
            path + "/completion-corrections",
            dict(
                body,
                check_evidence=check,
                supersedes_id=job["completions"][0]["id"],
                correction_reason="Comparable post-work reading now available.",
            ),
            version=job["version"],
        )
        self.drain()
        latest, old = corrected["completions"]
        assert old["check_evidence"] is None and latest["supersedes_id"] == old["id"]
        self.record("quality correction", versions=corrected["completions"])

    def land_check(self):
        if self.profile == "L03":
            standard = next(p for p in self.manifest["components"] if p["tag"] == "LT-01")
            assert self.planner.send("/assets/" + standard["asset_id"])["condition"] == "healthy"
            assert {r["component_id"] for r in self.planner.send("/alerts")["items"]} == {self.cid}
            self.record(
                "single altitude warning", standard=standard["component_id"], changed=self.cid
            )
        if self.profile == "L04":
            previous = dict(self.summary)
            self.kind = "corrective"
            recommendation = self.until_warning()
            assert self.summary["alert_id"] == previous["alert_id"]
            self.work(*self.schedule(recommendation))
            assert self.summary["job_id"] != previous["job_id"]
            self.summary["inspection"] = previous
        if self.profile == "L05":
            with db.connect(self.path) as c:
                rows = c.exec_driver_sql("""SELECT m.id,max(json_extract(o.context_json,'$.epoch')) FROM pm_component m
                    JOIN pm_component_signal s ON s.component_id=m.id JOIN pm_observation o ON o.component_signal_id=s.id
                    GROUP BY m.id""").all()
            assert len(rows) == 4 and all(
                epoch == (2 if key == self.cid else 1) for key, epoch in rows
            )
            self.record("independent replacement", epochs=dict(rows))
            reset(self.site, "june")
            planner = Session(self.site, "pm_planner")
            assert planner.send("/assets")["total"] == 12
            self.summary["after_reset"] = {
                "fixture": "june",
                "parents": 12,
                "run_id": planner.command()["run_id"],
            }


def run(folder, template, case, *, untreated=False):
    trial = Domain(folder, template, case)
    trial.summary["branch"] = "untreated" if untreated else "intervention"
    try:
        trial.start()
        recommendation = trial.until_warning(untreated)
        if not untreated and case != "L03":
            trial.work(*trial.schedule(recommendation))
        if not untreated and trial.fixture == "land-extra":
            trial.land_check()
        trial.summary["result"] = "passed"
    except Held as exc:
        trial.summary.update(result="blocked", reason=str(exc))
    except Exception as exc:
        trial.summary.update(result="failed", error=type(exc).__name__)
        raise
    finally:
        (folder / "result.json").write_text(json.dumps(trial.summary, indent=2), encoding="utf8")
    return trial.summary


def attempt(folder, template, case, control=False):
    """One failed journey must not prevent collection of independent results."""
    try:
        return run(folder, template, case, untreated=control)
    except Exception as exc:  # noqa: BLE001 - retain a failing case and proceed with independent fixtures
        traceback.print_exc()
        receipt = folder / "result.json"
        if receipt.is_file():
            return json.loads(receipt.read_text(encoding="utf8"))
        return {"case": case, "result": "failed", "error": type(exc).__name__}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--template", type=Path, help="An existing disposable, prepared demo home to copy."
    )
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    parser.add_argument("--repeat", type=int, choices=[1, 2], default=1)
    controls = parser.add_mutually_exclusive_group()
    controls.add_argument("--untreated", action="store_true")
    controls.add_argument("--controls-only", action="store_true")
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True)
    template = args.template.resolve() if args.template else root / "template"
    if not args.template:
        demo.prepare(template)
    records = []
    pairs = []
    for index in range(args.repeat):
        for case in args.cases:
            if args.controls_only and case not in PRIMARY:
                continue
            label = f"{case}-{index + 1}"
            result = None
            if not args.controls_only:
                result = attempt(root / label, template, case)
                records.append(result)
            if (args.untreated or args.controls_only) and case in PRIMARY:
                control = attempt(root / (label + "-untreated"), template, case, True)
                records.append(control)
                if result and result["result"] == control["result"] == "passed":
                    pair = paired_trial(result, control, index + 1)
                    result["estimated_lead_hours"] = pair["estimated_lead_hours"]
                    pairs.append(pair)
                    (root / "paired-results.json").write_text(
                        json.dumps(pairs, indent=2), encoding="utf8"
                    )
            (root / "results.json").write_text(json.dumps(records, indent=2), encoding="utf8")
    return int(any(r["result"] != "passed" for r in records))


if __name__ == "__main__":
    raise SystemExit(main())
