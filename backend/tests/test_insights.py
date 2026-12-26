"""Integration checks for comparison, lifetime review and offline continuity."""

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
import test_alerts as cases
from aimi.core import db
from aimi.core.clock import iso
from aimi.feed.simulation import HOUR
from aimi.pm import continuity, fixtures, reviews
from test_alerts import AT, PM, driver, get, send, setup, tick
from test_identity import ADMIN, PLANNER, REVIEWER, issue, scalar, signed
from test_jobs import DONE, start

env, seeded, pump = cases.env, cases.seeded, cases.pump
EXCHANGE = Path(__file__).resolve().parents[2] / "fixtures/exchange"
SITE = PM + "/site-imports"
COMPARE = PM + "/comparison-groups"
FIND = PM + "/shared-findings"
FAULT = PM + "/independent-faults"
REVIEW = PM + "/reviews/"


def create(client, url, body, **opts):
    return send(client, "POST", url, body, status=201, **opts)


def upload(client, body, *, key=None, digest=None, status=201):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    result = client.post(
        SITE,
        content=data,
        headers={
            "Content-Type": "application/json",
            "Idempotency-Key": key or str(uuid4()),
            "X-File-Name": "site.json",
            "X-File-SHA256": digest or hashlib.sha256(data).hexdigest(),
        },
    )
    assert result.status_code == status, result.text
    return result.json()


def test_exchange_all_five_assets_offline_and_revision_history(env, monkeypatch, request):
    setup(env, monkeypatch, "factory", "M01", None)
    p = signed(env, PLANNER)
    r = signed(env, REVIEWER)
    tick(env[1], AT)
    seen = set()
    hashes = json.loads((EXCHANGE / "checksums.json").read_text())
    exchange = {
        "run_id": scalar(env[1], "SELECT id FROM demo_run"),
        "fixture_digest": scalar(
            env[1], "SELECT json_extract(manifest_json,'$.digest') FROM demo_run"
        ),
        "method": "formula",
        "reviewer": "automated",
        "files": {},
    }

    def record(name, result):
        assert result["sha256"] == hashes[name]
        exchange["files"][name] = {
            key: result[key]
            for key in (
                "site",
                "sha256",
                "accepted_count",
                "rejected_count",
                "received_at",
                "changed_alerts",
                "bookings",
            )
        }
        exchange["files"][name]["records"] = [
            {key: item[key] for key in ("tag", "occurred_at", "visible_at", "supersedes")}
            for item in result["records"]
        ]

    for site in ("DPSU-A", "DPSU-B", "DPSU-C"):
        file = site + ".json"
        data = (EXCHANGE / file).read_bytes()
        result = upload(p, data, key=site, digest=hashes[file])
        assert result["accepted_count"] == len(json.loads(data)["records"]), result
        record(file, result)
        assert result == upload(p, data, key=site) == upload(p, data)
        assert get(p, SITE + "/" + result["id"]) == result
        assert r.get(SITE + "/" + result["id"]).status_code == 403
        for item in result["records"]:
            seen.add(item["tag"])
            assert item["occurred_at"] < item["visible_at"] == iso(AT)
        upload(r, data, status=403)
        upload(p, data, digest="0" * 64, status=422)
        copied = json.loads(data)
        copied["records"][0]["unit"] = "wrong"
        copied["records"][0]["external_ref"] += "-B"
        assert upload(p, copied)["problems"][0]["field"] == "unit"
        copied["site"] = "DPSU-X"
        upload(p, copied, status=404)
    assert seen == {f"M-0{i}" for i in range(1, 6)}
    original = json.loads((EXCHANGE / "DPSU-B.json").read_bytes())
    other = {**original["records"][0], "external_ref": "DPSU-B-WRONG", "asset_tag": "M-01"}
    assert upload(p, {**original, "records": [other]})["problems"][0]["field"] == "asset_tag"
    unrelated = {
        **original["records"][0],
        "external_ref": "DPSU-B-LINK",
        "supersedes": "DPSU-A-M-01-R1",
    }
    assert upload(p, {**original, "records": [unrelated]})["problems"][0]["field"] == "supersedes"
    tick(env[1], AT + HOUR)
    for site in ("DPSU-A", "DPSU-B", "DPSU-C"):
        name = site + "-correction.json"
        response = upload(p, (EXCHANGE / name).read_bytes(), digest=hashes[name])
        record(name, response)
        assert upload(p, (EXCHANGE / name).read_bytes()) == response
        assert response["accepted_count"] == len(
            json.loads((EXCHANGE / name).read_bytes())["records"]
        ), response
        for item in response["records"]:

            def read(c, oid=item["id"]):
                row = (
                    c.exec_driver_sql("SELECT * FROM pm_observation WHERE id=?", (oid,))
                    .mappings()
                    .one()
                )
                old = continuity.as_of_reading(c, row, AT)
                new = continuity.as_of_reading(c, row, AT + HOUR)
                assert new["value"] == row["value"] != old["value"]
                assert new["received_at"] == AT + HOUR and old["received_at"] == AT

            db.write(env[1], read)
    assert scalar(env[1], "SELECT count(*) FROM pm_observation") == 5
    assert len(get(r, PM + "/reporting-groups")["items"]) == 3
    copy = json.loads((EXCHANGE / "DPSU-A-correction.json").read_bytes())
    copy["records"][0]["external_ref"] += "A"
    assert upload(p, copy)["problems"][0]["field"] == "supersedes"
    request.node.user_properties.append(("exchange", json.dumps(exchange)))


def test_pm_f14_a1_late_site_warning_stale_reverse_order_and_finding(env, monkeypatch):
    setup(env, monkeypatch)
    p = signed(env, PLANNER)
    tick(env[1], AT)

    def south():
        return next(
            x for x in get(p, PM + "/reporting-groups")["items"] if x["name"] == "FLEET-SOUTH"
        )

    group = south()

    def site(*rows):
        return {
            "version": 1,
            "site": group["site"],
            "reporting_group": group["code"],
            "records": list(rows),
        }

    def event(ref, kind, **attrs):
        return {
            "external_ref": group["site"] + "-" + ref,
            "kind": kind,
            "asset_tag": "LV-11",
            "component_code": "L01",
            **attrs,
        }

    def reading(ref, when):
        return event(
            ref,
            "reading",
            observed_at=iso(when),
            channel="V",
            unit="mm/s",
            value=2.0,
            context={"state": "steady", "load": "low", "environment": "standard"},
        )

    first = site(reading("r1", AT - HOUR))
    assert upload(p, first)["accepted_count"] == 1
    tick(env[1], AT + 24 * HOUR)
    stale = south()
    assert stale["stale"] > 0 and stale["latest_observation"] == iso(AT - HOUR)
    body = site(
        reading("r2", AT - 2 * HOUR),
        event("w", "warning", body="Local inspection", occurred_at=iso(AT - HOUR)),
        event("f", "finding", body="Loose fitting", occurred_at=iso(AT)),
        reading("future", AT + 25 * HOUR),
    )
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(lambda _: upload(p, body), range(2))
    assert a == b and a["accepted_count"] == 3 and a["rejected_count"] == 1, a
    assert len(a["changed_alerts"]) == 1
    assert south()["latest_observation"] == stale["latest_observation"] and south()[
        "last_contact_at"
    ] == iso(AT + 24 * HOUR)
    alert = scalar(
        env[1],
        "SELECT count(*) FROM pm_alert WHERE visible_at=? AND first_identified_at=?",
        (AT + 24 * HOUR),
        AT - HOUR,
    )
    assert alert == 1
    resent = upload(p, site(*body["records"][:-1]))
    assert resent["duplicates"] == 3 and not resent["changed_alerts"]
    assert upload(p, site(reading("r2", AT)))["problems"][0]["field"] == "external_ref"
    assert upload(p, site(reading("r3", AT - 2 * HOUR)))["problems"][0]["field"] == "observed_at"
    assert upload(p, site({**reading("xxx", AT), "asset_tag": "LV-07"}))["rejected_count"] == 1


def test_pm_f11_a1_comparison_five_distinct_observations_per_parent_and_snapshot(env, monkeypatch):
    setup(env, monkeypatch)
    p = signed(env, PLANNER)
    r = signed(env, REVIEWER)
    members = [
        m
        for m in json.loads(scalar(env[1], "SELECT manifest_json FROM demo_run"))["components"]
        if m["code"] == "L01" and m["group"] == "FLEET-NORTH"
    ]
    assert len(members) == 10
    for i, m in enumerate(members[:9]):
        driver(
            env[1], m, [1.5, 2.3, 2.3, 2.3, 2.3] if i in (0, 1, 6) else [1.5] * (4 if i == 8 else 5)
        )
    body = {
        "name": "Pump comparison",
        "component_type_id": members[0]["type_id"],
        "group_ids": [members[0]["asset_group_id"]],
        "from_date": "2026-06-01",
        "to_date": "2026-06-01",
    }
    assert issue(r, "POST", COMPARE, body).status_code == 403
    assert issue(p, "POST", COMPARE, {**body, "group_ids": ["unknown"]}).status_code == 404
    assert issue(p, "POST", COMPARE, {**body, "from_date": "2026-06-02"}).status_code == 422
    created = create(p, COMPARE, body, key="group")
    assert create(p, COMPARE, body, key="group") == created
    key = created["items"][0]["id"]
    assert get(r, COMPARE)["items"][0]["id"] == key
    analysis = get(r, f"{COMPARE}/{key}/patterns")
    assert (analysis["total"], analysis["assessed"], analysis["unassessed"]) == (10, 8, 2)
    assert len(analysis["patterns"]) == 1, analysis["patterns"]
    pattern = analysis["patterns"][0]
    assert pattern["affected"] == 3
    matched = {row["asset_id"] for row in pattern["matches"]}
    assert {row["tag"] for row in analysis["assets"] if row["asset_id"] in matched} == {
        "LV-01",
        "LV-02",
        "LV-07",
    }
    for match in pattern["matches"]:
        assert match["signals"] and all(
            s["direction"] == "above" and s["observations"] for s in match["signals"]
        )
    save = {
        "comparison_group_id": key,
        "signature": pattern["signature"],
        "evidence_digest": analysis["evidence_digest"],
    }
    assert issue(p, "POST", FIND, {**save, "evidence_digest": "changed"}).status_code == 409
    result = create(p, FIND, save)
    assert result["status"] == "To be checked" and len(result["assets"]) == 10
    url = FIND + "/" + result["id"]
    assert get(r, FIND)["items"][0]["affected"] == 3
    follow = {
        "action": "Inspect matched components",
        "owner_user_id": result["owners"][0]["id"],
        "due_date": "2026-06-10",
    }
    current = issue(p, "POST", url + "/follow-ups", follow, 1)
    assert current.status_code == 201, current.text
    assert issue(p, "POST", url + "/follow-ups", follow, 1).status_code in (409, 412)
    driver(env[1], members[-1], [1.5] * 5)
    later = get(r, url)
    assert (
        later["outdated"]
        and later["pattern"] == result["pattern"]
        and len(later["follow_ups"]) == 1
    )
    assert scalar(env[1], "SELECT count(*) FROM pm_job") == 0


def test_pm_f13_a1_review_confirmed_warning_unverified_lifetime(env, pump):
    _m, p, alert = pump
    r = signed(env, REVIEWER)
    assert get(r, REVIEW + "warnings")["percentage"] is None
    url, tech, job = start(env, pump)
    send(tech, "POST", url + "/complete", DONE, job["version"])
    cases = get(r, REVIEW + "warnings")
    assert cases["percentage"] == 100 and cases["eligible"] == 1
    reviewed = next(i for i in cases["items"] if i["alert_id"] == alert["id"])
    assert reviewed["warning_result"] == "confirmed"
    life = get(r, REVIEW + "forecasts")
    assert life["percentage"] is None and life["eligible"] == 0 and life["excluded"] > 0
    path = REVIEW + reviewed["review_id"] + "/corrections"
    body = {"warning_result": "different_or_absent", "reason": "Inspection record reviewed"}
    assert issue(r, "POST", path, body).status_code == 403
    assert issue(p, "POST", path, {**body, "reason": " "}).status_code == 422
    assert create(p, path, body, key="corr") == create(p, path, body, key="corr")
    assert issue(p, "POST", path, body).status_code == 409
    corrected = get(p, REVIEW + "warnings?origin=statistical")
    assert (
        corrected["percentage"] == 0
        and corrected["eligible"] == 1
        and len(corrected["items"][0]["history"]) == 2
    )


def test_pm_f13_a2_missed_and_no_eligible_cases(env, pump):
    m, p, alert = pump
    for kind in ("forecasts", "warnings"):
        result = get(p, REVIEW + kind)
        assert result["eligible"] == 0 and result["percentage"] is None
    fault = {
        "description": "Breakdown",
        "component_id": m["component_id"],
        "occurred_at": iso(fixtures.START),
    }
    assert not create(p, FAULT, fault)["prior_alert_id"]
    future = {**fault, "occurred_at": iso(AT + HOUR)}
    assert issue(p, "POST", FAULT, future).status_code == 422
    tick(env[1], AT + HOUR)
    assert create(p, FAULT, future)["prior_alert_id"] == alert["id"]
    assert get(p, REVIEW + "missed")["counts"] == {"missed": 1, "prior_warning": 1}
    assert issue(p, "POST", FAULT, {**fault, "component_id": "hidden"}).status_code == 404
    assert signed(env, ADMIN).get(REVIEW + "forecasts").status_code == 403


@pytest.mark.parametrize(
    "usage,expected",
    [(None, "unverified"), (3, "before"), (4, "within"), (7, "within"), (8, "after")],
)
def test_inclusive_usage(usage, expected):
    assert reviews.classify(usage, 4, 7) == expected


def test_unattended_crossing_uses_latest_earlier_issue(env, monkeypatch):
    m = setup(env, monkeypatch)
    path = env[1]
    p = signed(env, PLANNER)
    driver(path, m, [1.5 + i * 0.1 for i in range(25)], at=AT + 20 * HOUR)
    previous = scalar(
        path,
        "SELECT id FROM pm_forecast WHERE component_id=? AND status='available' ORDER BY version_no DESC LIMIT 1",
        m["component_id"],
    )
    assert previous
    threshold = m["signals"][0]["threshold"]
    driver(path, m, [threshold], at=AT + 21 * HOUR)
    result = get(p, REVIEW + "forecasts")
    assert result["eligible"] == 1, result
    row = next(i for i in result["items"] if i["usage"] is not None)
    assert row["forecast_id"] == previous and row["usage"] == 1
    assert row["forecast_result"] == reviews.classify(1, row["early"], row["late"])
    assert get(p, REVIEW + "warnings")["eligible"] == 0
    driver(path, m, [threshold + 0.5], at=AT + 22 * HOUR)
    assert get(p, REVIEW + "forecasts")["eligible"] == 1
    assert scalar(path, "SELECT count(*) FROM pm_prediction_review") == 1


def test_pm_f14_a1_delayed_conflicting_evidence_retains_approval_and_schedule(env, pump):
    m, p, a = pump
    path = env[1]
    decision = cases.decide(p, path, a["recommendations"][0])
    job = decision["job_id"]
    planned = AT + 48 * HOUR

    def install(c):
        c.exec_driver_sql(
            """INSERT INTO pm_booking(id,job_id,start_at,end_at,confirmed_by,confirmed_at)
           SELECT 'approved',id,?,?,owner_user_id,? FROM pm_job WHERE id=?""",
            (planned, planned + 3 * HOUR, AT, job),
        )

    db.write(path, install)
    before = scalar(path, "SELECT snapshot_json FROM pm_action_decision")
    north = next(i for i in get(p, PM + "/reporting-groups")["items"] if i["name"] == "FLEET-NORTH")
    tick(path, AT + HOUR)
    row = {
        "kind": "warning",
        "external_ref": north["site"] + "-late-approval",
        "body": "Independent site inspection",
        "asset_tag": m["tag"],
        "component_code": "L01",
        "issue_group": "primary_drift",
        "occurred_at": iso(AT - 1),
    }
    data = {"version": 1, "site": north["site"], "reporting_group": north["code"], "records": [row]}
    outcome = upload(p, data)
    assert outcome["changed_alerts"] == [a["id"]], outcome
    assert outcome["bookings"][0]["approved_start"] == iso(planned)
    assert outcome["bookings"][0]["causes"]
    assert scalar(path, "SELECT start_at FROM pm_booking") == planned
    assert scalar(path, "SELECT snapshot_json FROM pm_action_decision") == before
    assert scalar(path, "SELECT count(*) FROM pm_alert") == 1
    assert get(p, PM + "/alerts/" + a["id"])["local_record_id"]
    assert upload(p, data) == outcome


def test_pre_service_reading_keeps_epoch_and_review_denominator(env, pump):
    m, p, _a = pump
    path = env[1]
    url, tech, job = start(env, pump)
    send(tech, "POST", url + "/complete", DONE, job["version"])
    north = next(i for i in get(p, PM + "/reporting-groups")["items"] if i["name"] == "FLEET-NORTH")
    tick(path, AT + 5 * HOUR)

    def sample(ref, at):
        return {
            "kind": "reading",
            "external_ref": north["site"] + ref,
            "asset_tag": m["tag"],
            "component_code": "L01",
            "channel": "V",
            "unit": "mm/s",
            "value": 1.6,
            "observed_at": iso(at),
            "context": {"state": "steady", "load": "low", "environment": "standard"},
        }

    data = {
        "version": 1,
        "site": north["site"],
        "reporting_group": north["code"],
        "records": [sample("-new", AT + 4 * HOUR), sample("-old", AT - 20)],
    }
    receipt = upload(p, data, key="era")
    assert receipt["accepted_count"] == 2
    for item, epoch in zip(receipt["records"], [2, 1], strict=True):
        assert (
            scalar(
                path,
                "SELECT json_extract(context_json,'$.epoch') FROM pm_observation WHERE id=?",
                item["id"],
            )
            == epoch
        )
    assert get(p, REVIEW + "forecasts")["eligible"] == 0
    assert get(p, REVIEW + "warnings")["counts"]["confirmed"] == 1
    assert (
        scalar(path, "SELECT trend_start_at FROM pm_component WHERE id=?", m["component_id"])
        == AT + 3 * HOUR
    )
