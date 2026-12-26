"""Reconcile exports against independently exercised domain commands and source rows."""

import json

import pytest
import test_alerts as alerts
import test_insights as insights
import test_jobs as jobs
import test_scheduling as scheduling
from aimi.core import db
from aimi.core.clock import iso
from aimi.pm import fixtures, report_data, report_render, reports
from test_alerts import ALERTS, AT, HOUR, PM, driver, get, send, setup, tick
from test_identity import PLANNER, signed
from test_reports import csv_rows, pdf_text

env, seeded, pump, planner = alerts.env, alerts.seeded, alerts.pump, scheduling.planner


def capture(path, kind, asset, at, *, start=fixtures.START):
    with db.connect(path) as c:
        scope = c.exec_driver_sql(
            "SELECT asset_group_id FROM pm_asset WHERE id=?", (asset,)
        ).scalar_one()
        request = reports.ReportRequest(
            kind=kind,
            format="pdf",
            from_at=iso(start),
            to_at=iso(at),
            as_of=iso(at),
            scope_ids=[scope],
        )
        run = c.exec_driver_sql("SELECT id FROM demo_run").scalar() or "fixture"
        result = report_data.snapshot(c, run, request)
    assert result["rows"], kind
    assert all(row.get("group_id", scope) == scope for row in result["rows"])
    return result


def check_rendered(source):
    csv = csv_rows(report_render.render_file(source, "csv"))
    pdf = pdf_text(report_render.render_file(source, "pdf"))
    ids = [row["row_id"] for row in source["rows"]]
    assert [row["row_id"] for row in csv] == ids
    assert all(key in pdf for key in ids)
    assert all(row["total_count"] == str(len(ids)) for row in csv)


@pytest.mark.parametrize(
    "fixture,code", [("air", "A04"), ("marine", "N05"), ("factory", "M03"), ("factory", "M04")]
)
def test_observed_work_and_subsystem_evidence(env, monkeypatch, fixture, code):
    path = env[1]
    item = setup(env, monkeypatch, fixture, code, None)
    signal = item["signals"][0]
    high = signal["high"] + (signal["high"] - signal["low"]) / 2
    driver(path, item, [3.5 if code.startswith("M") else high] * 5)
    user = signed(env, PLANNER)
    alert = get(user, ALERTS)["items"][0]
    url, tech, job = jobs.start(env, (item, user, get(user, ALERTS + "/" + alert["id"])))
    check = {"profile": code, "observed_at": iso(jobs.END)}
    if code == "M03":
        check.update(
            reference="R-7", pre_deviation=8.0, post_deviation=2.0, inspector="I-9", unit="index"
        )
    elif code == "M04":
        check.update(sample_id="Q-4", measured_Q=2.0, disposition="accepted", unit="index")
    else:
        route = PM + "/components/" + item["component_id"] + "/subsystem-status"
        event = send(
            user,
            "POST",
            route,
            {
                "observed_at": iso(jobs.END),
                "check_id": "ST-2",
                "status": "available",
                "reason": "Service self-test passed",
            },
            status=201,
        )
        check.update(subsystem_event_id=event["event_id"], self_test_reference="ST-2")
    send(tech, "POST", url + "/complete", {**jobs.DONE, "check_evidence": check}, job["version"])
    done = capture(path, "completion", item["asset_id"], jobs.END)
    ready = capture(path, "readiness", item["asset_id"], jobs.END)
    row = done["rows"][0]
    group = ready["rows"][0]
    assert row["downtime_minutes"] == 180
    assert row["verification"]["basis"]["check_evidence"]["profile"] == code
    assert group["checks"][0]["evidence"] == row["verification"]["basis"]["check_evidence"]
    if code in ("A04", "N05"):
        assert (
            row["subsystem"]["event_id"] == event["event_id"] == group["subsystems"][0]["event_id"]
        )
        assert group["subsystems"][0]["status"] == "available"
    check_rendered(done)
    check_rendered(ready)


def test_forecast_decisions_and_delayed_prediction_correction(env, pump):
    item, user, alert = pump
    url, tech, job = jobs.start(env, pump)
    path = env[1]
    send(tech, "POST", url + "/complete", jobs.DONE, job["version"])
    view = get(user, insights.REVIEW + "warnings")
    original = next(i for i in view["items"] if i["alert_id"] == alert["id"])
    tick(path, jobs.END + HOUR)
    insights.create(
        user,
        insights.REVIEW + original["review_id"] + "/corrections",
        {"warning_result": "different_or_absent", "reason": "Inspection record reviewed"},
    )
    for cutoff, status in [(jobs.END, "confirmed"), (jobs.END + HOUR, "different_or_absent")]:
        row = capture(path, "completion", item["asset_id"], cutoff)["rows"][0]
        assert status in {r["warning_result"] for r in row["prediction_reviews"]}
    tick(path, jobs.END + 2 * HOUR)
    correction = {
        **jobs.DONE,
        "finding": "different_condition",
        "finding_detail": "Fault isolated to sensor",
        "supersedes_id": row["row_id"],
        "correction_reason": "Reviewed inspection",
    }
    send(tech, "POST", url + "/completion-corrections", correction, get(tech, url)["version"])
    early = capture(path, "completion", item["asset_id"], jobs.END)["rows"][0]
    late = capture(path, "completion", item["asset_id"], jobs.END + 2 * HOUR)["rows"][0]
    assert early["finding"] == jobs.DONE["finding"] and late["finding"] == correction["finding"]
    assert late["supersedes_id"] == early["row_id"]
    for kind in ("anomalies", "rul", "recommendations", "history", "summary"):
        source = capture(path, kind, item["asset_id"], jobs.END)
        check_rendered(source)
        row = source["rows"][0]
        if kind == "rul":
            assert row["forecast_method"] and row["unit"]
        elif kind == "anomalies":
            assert row["onset"] <= row["detected_at"] and row["detection_origin"]
        elif kind == "recommendations":
            assert any(r["decisions"] for r in source["rows"])
        elif kind == "history":
            assert row["real_time"] and row["event_time"]
        else:
            assert row["observed_minutes"] == 180
            assert row["available"] + row["unavailable"] + row["unknown"] == row["total"]


def test_original_and_corrected_site_readings(env, monkeypatch):
    path = env[1]
    item = setup(env, monkeypatch, "factory", "M01", None)
    user = signed(env, PLANNER)
    for moment, name in [(AT, "DPSU-A.json"), (AT + HOUR, "DPSU-A-correction.json")]:
        tick(path, moment)
        document = (insights.EXCHANGE / name).read_bytes()
        response = insights.upload(user, document)
        assert response["accepted_count"] > 0
    for moment, name in [(AT, "DPSU-A.json"), (AT + HOUR, "DPSU-A-correction.json")]:
        source = capture(path, "sensors", item["asset_id"], moment, start=fixtures.START - HOUR)
        batch = json.loads((insights.EXCHANGE / name).read_text())
        reading = next(r for r in batch["records"] if r["kind"] == "reading")
        row = next(
            r
            for r in source["rows"]
            if r["parent_tag"] == reading["asset_tag"] and r["signal"] == reading["channel"]
        )
        assert row["value"] == reading["value"]
        assert row["received_at"] == iso(moment)
        assert row["observed_at"] < row["received_at"]
        check_rendered(source)


def test_reserved_resources_clipped_union_and_shared_charge(planner, env):
    path = env[1]
    scheduling.add(env, "inspection", duration=60, kit=False)
    choice = scheduling.read(planner, "/assets/a/shared-stop-options")["items"][0]
    scheduling.success(scheduling.write(planner, "/shared-stops", choice))
    schedule = capture(path, "schedule", "a", scheduling.NOW, start=scheduling.NOW - HOUR)
    assert len(schedule["rows"]) == 2
    assert all(
        r["window_id"] == "w2" and r["resources"] and r["shared_stop_id"] for r in schedule["rows"]
    )
    check_rendered(schedule)

    def post(c):
        uid = c.exec_driver_sql("SELECT owner_user_id FROM pm_job WHERE id='j'").scalar_one()
        stop = c.exec_driver_sql("SELECT id FROM pm_shared_stop WHERE asset_id='a'").scalar_one()
        for n, jid in enumerate(("inspection", "j")):
            c.exec_driver_sql(
                """INSERT INTO pm_job_completion VALUES(?,?,'suspected_confirmed',NULL,
                'Repaired',?,?,?,?,NULL,NULL)""",
                (str(n), jid, AT + n * HOUR, AT + 2 * HOUR + n * HOUR, uid, jobs.END),
            )
        c.exec_driver_sql(
            """INSERT INTO pm_cost_line VALUES('kit',NULL,?,'parts',NULL,1050,'INR',?,?)""",
            (stop, uid, jobs.END),
        )

    db.write(path, post)
    summary = capture(path, "summary", "a", jobs.END)["rows"][0]
    assert summary["observed_minutes"] == 180 and summary["observed_minor"] == 1050
    clipped = capture(path, "downtime", "a", jobs.END, start=AT + HOUR // 2)
    assert clipped["totals"]["observed_minutes"] == 150
    assert len(clipped["rows"][0]["intervals"]) == 1
    check_rendered(clipped)


def test_missing_slot_and_first_warning_stay_distinct_from_confirmation(env, pump):
    from aimi.core import history
    from aimi.pm import anomalies

    m, _, _ = pump
    path = env[1]
    later = AT + HOUR
    tick(path, later)

    def confirm(c):
        n = c.exec_driver_sql(
            """SELECT n.*,m.asset_id FROM pm_anomaly n JOIN pm_component m
                               ON n.component_id=m.id WHERE n.component_id=?""",
            (m["component_id"],),
        ).first()
        event = anomalies.view(c, n)["history"][0]
        group = c.exec_driver_sql(
            "SELECT asset_group_id FROM pm_asset WHERE id=?", (m["asset_id"],)
        ).scalar_one()
        history.record(
            c,
            history.system(),
            "anomaly.confirmed",
            "anomaly",
            n.id,
            group=group,
            after={
                "event": {
                    **{k: v for k, v in event.items() if k != "id"},
                    "method": "model",
                    "change": "confirmed",
                    "occurred_at": iso(later),
                }
            },
        )
        payload = {
            "gaps": [
                {
                    "component_signal_id": m["signals"][0]["component_signal_id"],
                    "observed_at": iso(AT + 1),
                }
            ]
        }
        c.exec_driver_sql(
            """INSERT INTO demo_batch SELECT id,1,(SELECT id FROM core_import_batch LIMIT 1),
                 'token',?,?,?,1,0,1,?,'committed' FROM demo_run""",
            ("0" * 64, AT, later, json.dumps(payload)),
        )
        return event

    first = db.write(path, confirm)
    initial = capture(path, "anomalies", m["asset_id"], AT)
    after = capture(path, "anomalies", m["asset_id"], later)
    assert initial["rows"] == after["rows"][:-1]
    assert after["rows"][-1]["first_origin"] == first["method"]
    assert (
        after["rows"][-1]["change"] == "confirmed"
        and after["rows"][-1]["detection_origin"] == "model"
    )
    readings = capture(path, "sensors", m["asset_id"], later, start=AT + 1)
    assert readings["totals"]["gaps"] == 1 and readings["totals"]["observations"] == 0
    assert readings["rows"][0]["received_at"] is None and readings["rows"][0]["value"] is None
    check_rendered(after)
    # Long gap IDs can wrap in the PDF. The logical identifier remains intact in CSV.
    assert (
        csv_rows(report_render.render_file(readings, "csv"))[0]["row_id"]
        == readings["rows"][0]["row_id"]
    )
    assert "Missing observation" in pdf_text(report_render.render_file(readings, "pdf")).replace(
        "\n", ""
    )
