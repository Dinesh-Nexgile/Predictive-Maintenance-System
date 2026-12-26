"""Independent PM-F08 and F09 examples and scoped HTTP regressions."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from uuid import uuid4

import pytest
import test_simulator_api as simulator
from aimi.core import db
from aimi.core.clock import iso
from aimi.pm import capacity, condition, costs, readiness
from aimi.pm.fixtures import START
from aimi.worker.queue import Worker
from fastapi.testclient import TestClient
from hypothesis import example, given
from hypothesis import strategies as st
from test_simulator_api import PM, Session

site = simulator.site
seeded = simulator.seeded

DAY = date(2026, 6, 9)
ZONE = "Asia/Kolkata"
START_DAY, END = readiness.limits(DAY, ZONE)
HOUR = 3600000


def parent(number, status="known_available", **extra):
    return {
        "id": str(number),
        "availability": status,
        "condition": "unassessed",
        "assessed_at": None,
        "availability_observed_at": START,
        "timezone": ZONE,
        "asset_group_id": "g",
        **extra,
    }


def test_daily_cutoff_return_commitment_exposure_and_distinct_losses():
    assert readiness.current([])["percentage"] is None
    rows = [
        parent(i, early_date="2026-06-09" if i < 3 else None, has_work=i == 2) for i in range(7)
    ]
    rows.extend(
        [
            parent(7, "known_unavailable", return_at=START_DAY),
            parent(8, "known_unavailable"),
            parent(9, "unknown"),
        ]
    )
    actual = readiness.current(rows * 2)
    assert actual["percentage"] == 70 and actual["unavailable"] == 2 and actual["unknown"] == 1
    assert actual["condition"]["unassessed"] == 10
    window = {"asset_id": "8", "start_at": START_DAY, "end_at": END, "job_id": "j"}
    commitment = {
        **window,
        "id": "a",
        "asset_group_id": "g",
        "asset_id": None,
        "required_assets": 1,
    }
    outages = [
        window,
        window,
        {**window, "asset_id": "hidden"},
        {**window, "asset_id": "1", "start_at": END},
    ]
    data = readiness.daily(rows, DAY, outages, [commitment], 8, evaluated="8")
    assert (
        data["available"] == 8 and data["loss_effect"] == data["margin"] == data["shortfall"] == 0
    )
    assert data["exposed_shortfall"] == 2 and data["exposure"] == ["0", "1"]
    # A vessel's other component still needs a plan even when its auxiliary has work.
    two = parent(
        2,
        early_date="2026-06-09",
        has_work=True,
        forecasts=[{"date": "2026-06-08", "booked": True}, {"date": "2026-06-09", "booked": False}],
    )
    mixed = readiness.daily([two], DAY, [], [], 1)
    assert mixed["exposure"] == mixed["outstanding"] == mixed["confirmed_work"] == ["2"]
    assert data["commitments"] == {"a": 1} and data["outages"] == ["8"]
    second = readiness.daily(rows, DAY, [], [], 8, proposed=["0", "1", "hidden"], evaluated="0")
    assert second["available"] == 6 and second["loss_effect"] == 3
    assert readiness.ranked([data, second])[0]["contributors"][0]["days"] == 2
    assert next(r for r in data["contributors"] if r["asset_id"] == "8")["jobs"] == ["j"]
    assert readiness.daily(rows, DAY, [], [], None, evaluated="1")["shortfall"] is None
    assert readiness.loss_effect(True, 9, 8) == 2 and readiness.loss_effect(True, 11, 8) == 1
    assert (
        readiness.limits(date(2026, 3, 8), "America/New_York")[1]
        - readiness.limits(date(2026, 3, 8), "America/New_York")[0]
        == 23 * HOUR
    )


@given(st.lists(st.integers(0, 15), max_size=22))
def test_scoped_overlays_are_sets(excluded):
    rows = [parent(i) for i in range(10)]
    ids = list(map(str, excluded))
    expected = 10 - len(set(excluded) & set(range(10)))
    proposed = readiness.daily(rows * 2, DAY, [], [], 7, proposed=ids)
    assert proposed["available"] == expected
    assert proposed == readiness.daily(rows[::-1], DAY, [], [], 7, proposed=ids[::-1])
    assert readiness.current(rows)["available"] == 10


@given(st.lists(st.tuples(st.integers(-20, 20), st.integers(1, 12)), max_size=20))
@example([(-1, 1), (-2, 1), (-3, 3)])
def test_outage_union_matches_independent_minute_set(spans):
    expected = {minute for x, n in spans for minute in range(x, x + n)}
    periods = [(x * 60000, (x + n) * 60000) for x, n in spans]
    assert costs.union(periods * 2) == len(expected)


INPUT = {
    "name": "Baseline",
    "currency": "INR",
    "alternative": "breakdown",
    "interval_days": None,
    "downtime_min": 480,
    "labour_min": 60,
    "labour_rate_minor": 120,
    "hourly_downtime_minor": 1000,
    "parts_minor": 55,
    "other_minor": 0,
    "projected": {"parts_minor": 20, "labour_min": 30, "other_minor": 0},
    "reason": "June baseline",
}


def test_pm_f09_a1_observed_vs_projected_coverage_and_costs():
    with pytest.raises(ValueError):
        costs.union([(0, 0)])
    job = {
        "asset_id": "A",
        "start_at": 0,
        "end_at": 2 * HOUR,
        "id": "J",
        "basis": "recorded",
        "shared_stop_id": "S",
    }
    other = {**job, "id": "K"}
    no_stop = {**job, "shared_stop_id": None}
    assert costs.compare({"A": (0, HOUR)}, [no_stop], [], INPUT, 1)["planned"]["shared_stops"] == []
    outside = {**job, "id": "L", "start_at": 9 * HOUR, "end_at": 10 * HOUR}
    line = {
        "id": "1",
        "job_id": None,
        "shared_stop_id": "S",
        "kind": "parts",
        "amount_minor": 10,
        "labour_min": None,
        "currency": "INR",
    }
    labour = {
        **line,
        "id": "2",
        "job_id": "J",
        "shared_stop_id": None,
        "kind": "labour",
        "labour_min": 90,
        "amount_minor": None,
    }
    bounds = {"A": (0, 6 * HOUR)}
    result = costs.compare(
        bounds,
        [job, other, outside],
        [line, line, labour, {**line, "shared_stop_id": "hidden"}],
        INPUT,
        1,
    )
    assert result["planned"]["observed_min"] == 120 and result["difference"]["minutes"] == 360
    assert result["alternative"]["downtime_min"] == 480
    assert result["planned"]["basis"] == "recorded"
    assert result["alternative"]["basis"] == "assumed"
    assert result["difference"]["basis"] == "estimated"
    assert result["planned"]["total_minor"] == 2000 + 10 + 180 + 60
    assert result["difference"]["amount_minor"] == 8175 - 2250
    assert result["planned"]["shared_stops"] == ["S"]
    with pytest.raises(ValueError):
        costs.compare(bounds, [job], [{**line, "currency": "USD"}], INPUT, 1)
    alt = {**INPUT, "downtime_min": 120, "labour_rate_minor": None}
    neg = costs.compare(
        bounds,
        [job, {**other, "start_at": 90 * 60000, "end_at": 3 * HOUR, "basis": "projected"}],
        [],
        alt,
        1,
    )
    assert neg["planned"]["projected_min"] == 60 and neg["difference"]["minutes"] == -60
    assert neg["difference"]["message"] == "The alternative is estimated to be better"
    assert neg["difference"]["amount_minor"] is None and neg["planned"]["status"] == "Partial"
    both = costs.compare(
        {**bounds, "B": (HOUR, 5 * HOUR)},
        [job, {**other, "asset_id": "B"}],
        [],
        {**INPUT, "alternative": "fixed_interval", "interval_days": 3},
        7,
    )
    assert both["planned"]["downtime_min"] == 180 and both["alternative"]["events"] == 6


def test_pm_f09_a2_repricing_a_shared_two_hour_stop_changes_only_costs():
    jobs = [
        {
            "id": key,
            "asset_id": "A",
            "start_at": 0,
            "end_at": 2 * HOUR,
            "basis": "recorded",
            "shared_stop_id": "S",
        }
        for key in ("first", "second")
    ]
    totals = []
    for rate in (1000, 1200):
        assumption = dict(INPUT, hourly_downtime_minor=rate)
        result = costs.compare({"A": (0, 24 * HOUR)}, jobs, [], assumption, 1)
        assert result["planned"]["shared_stops"] == ["S"]
        assert result["planned"]["job_ids"] == ["first", "second"]
        assert result["planned"]["downtime_min"] == result["planned"]["observed_min"] == 120
        assert result["difference"]["minutes"] == 360
        totals.append(result["difference"]["amount_minor"])
    assert totals[1] - totals[0] == 6 * 200


def test_pm_f08_a1_readiness_reconciles_with_scoped_asset_search(site):
    planner = Session(site, "pm_planner")
    leader = Session(site, "pm_leader")
    north = "/assets?group=FLEET-NORTH"
    initial = leader.send(north)
    assert initial["total"] == 10
    for asset, status in zip(initial["items"][:2], ("unknown", "known_unavailable"), strict=True):
        assert asset["availability"] == "known_available"
        planner.send(
            f"/assets/{asset['id']}/availability",
            {"observed_at": iso(START), "status": status},
        )
    worker = Worker(planner.path)
    worker.register("pm.reassess_component", condition.handler(planner.path))
    assert worker.once() and worker.once()
    assert simulator.scalar(site, "SELECT count(*) FROM core_task WHERE status!='succeeded'") == 0
    listing = leader.send(north)
    group = listing["items"][0]["group"]["id"]
    summary = leader.send("/readiness?filter_id=" + group)["items"][0]
    assert summary["percentage"] == 70
    assert summary["total"] == listing["total"] == 10
    for key, state, expected in [
        ("available", "known_available", 7),
        ("unavailable", "known_unavailable", 2),
        ("unknown", "unknown", 1),
    ]:
        listed = {a["id"] for a in listing["items"] if a["availability"] == state}
        assert listed == {a["id"] for a in summary["assets"] if a["availability"] == state}
        assert len(listed) == expected == summary[key]


def test_readiness_scope_and_proposals(site):
    reader = Session(site, "pm_leader")
    admin = Session(site, "platform_admin")
    for path in (
        "/readiness",
        "/readiness/projection?from=2026-06-01&to=2026-06-30",
        "/cost-assumptions",
        "/cost-comparisons",
    ):
        assert TestClient(site[0]).get(PM + path).status_code == 401
        admin.send(path, status=403)
    for by in ("type", "group", "fleet", "site"):
        view = reader.send("/readiness?by=" + by)
        assert sum(g["total"] for g in view["items"]) == 12
    north = next(g for g in reader.send("/readiness")["items"] if g["total"] == 10)
    assert north["available"] == 9 and north["percentage"] == 90
    aid = next(a["id"] for a in north["assets"] if a["tag"] == "LV-07")
    days = reader.send(
        "/readiness/projection?from=2026-06-09&to=2026-06-11&filter_id=" + north["id"]
    )["items"][0]["days"]
    assert [d["available"] for d in days] == [8, 9, 9]
    with db.connect(reader.path) as c:
        for day, expected in [(9, 7), (11, 8)]:
            facts = capacity.constraints(c, aid, date(2026, 6, day), proposed=[aid])[0]
            assert facts["available"] == expected and facts["minimum"] == 8
        assert capacity.impact(c, aid, START)[0] == 2
    assert north in reader.send("/readiness")["items"]
    reader.send("/readiness?filter_id=unavailable", status=404)
    for path in (
        "?by=system",
        "/projection?from=bad&to=2026-06-30",
        "/projection?from=2026-07-01&to=2026-06-01",
    ):
        reader.send("/readiness" + path, status=422)


def test_cost_versions_replay_scope_and_concurrent_revision(site):
    planner = Session(site, "pm_planner")
    reader = Session(site, "pm_reviewer")
    assets = reader.send("/cost-assumptions")["assets"]
    first = assets[0]
    proposed = {
        **INPUT,
        "group_id": first["group_id"],
        "equipment_type_id": first["equipment_type_id"],
    }
    path = "/cost-assumptions"
    reader.send(path, proposed, 403)
    planner.send(path, {**proposed, "group_id": "unknown"}, 404)
    for edit in (
        {"currency": "EUR"},
        {"reason": " "},
        {"interval_days": 0},
        {"alternative": "fixed_interval"},
        {"parts_minor": -1},
        {"downtime_min": True},
    ):
        planner.send(path, {**proposed, **edit}, 422)
    key = str(uuid4())
    version = planner.send(path, proposed, 201, key=key)
    assert planner.send(path, proposed, 201, key=key) == version
    planner.send(path, {**proposed, "name": "Different"}, 409, key=key)
    request = {
        "from_date": "2026-06-01",
        "to_date": "2026-06-30",
        "asset_ids": [first["id"]],
        "assumption_set_id": version["id"],
    }
    compare = "/cost-comparisons"
    outside_group = next(a["id"] for a in assets if a["group_id"] != first["group_id"])
    reader.send(compare, {**request, "asset_ids": [first["id"], outside_group]}, 422)
    assert reader.send(compare, request)["id"] is None
    save = {**request, "save": True}
    reader.send(compare, save, 403)
    for patch, status in [
        ({"asset_ids": ["hidden"]}, 404),
        ({"assumption_set_id": "hidden"}, 404),
        ({"asset_ids": [first["id"]] * 2}, 422),
        ({"to_date": "2026-01-01"}, 422),
    ]:
        planner.send(compare, {**save, **patch}, status)
    saved = planner.send(compare, save, key="save")
    assert saved == planner.send(compare, save, key="save")
    planner.send(compare, {**save, "to_date": "2026-06-20"}, 409, key="save")

    def race(rate):
        response = planner.client.post(
            PM + path,
            json={**proposed, "prior_id": version["id"], "hourly_downtime_minor": rate},
            headers={"Idempotency-Key": str(uuid4())},
        )
        return response.status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(race, [1200, 1300])) == [201, 409]
    new = planner.send(path)["items"][0]
    assert new["version_no"] == 2
    revised = planner.send(compare, {**request, "assumption_set_id": new["id"]})
    assert revised["result"]["difference"]["minutes"] == saved["result"]["difference"]["minutes"]
    assert (
        revised["result"]["difference"]["amount_minor"]
        != saved["result"]["difference"]["amount_minor"]
    )
    assert reader.send(compare)["items"] == [saved]
    assert reader.send("/history?action=cost.comparison")["total"] == 1


def test_revoked_group_disappears_from_finance_history_and_drilldowns(site):
    from aimi.core import history

    planner = Session(site, "pm_planner")
    groups = planner.send("/readiness")["items"]
    north = next(g for g in groups if g["total"] == 10)
    south = next(g for g in groups if g["total"] == 2)
    hidden = south["assets"][0]
    selected = north["assets"][0]
    assumption = planner.send(
        "/cost-assumptions",
        {
            **INPUT,
            "group_id": south["id"],
            "equipment_type_id": hidden["equipment_type_id"],
        },
        201,
    )
    query = {
        "from_date": "2026-06-01",
        "to_date": "2026-06-30",
        "asset_ids": [hidden["id"]],
        "assumption_set_id": assumption["id"],
        "save": True,
    }
    report = planner.send("/cost-comparisons", query, key="before-revoke")

    def restrict(c):
        for a in (selected, hidden, selected):
            history.record(
                c,
                history.system(),
                "scope.test",
                "asset",
                a["id"],
                after={"tag": a["tag"]},
                group=a["asset_group_id"],
            )
        c.exec_driver_sql(
            """UPDATE core_role_assignment SET revoked_at=1,revoke_reason='test'
            WHERE role_code='PM_PLANNER' AND asset_group_id=?""",
            (south["id"],),
        )

    db.write(planner.path, restrict)
    planner.send("/readiness?filter_id=" + south["id"], status=404)
    planner.send("/cost-comparisons", query, 404, key="before-revoke")
    for path in ["/readiness?by=site", "/cost-comparisons", "/cost-assumptions", "/history"]:
        visible = str(planner.send(path))
        for value in (hidden["id"], hidden["tag"], report["id"], assumption["id"], south["id"]):
            assert value not in visible
    path = "/history?action=scope.test&limit=1&asset="
    assert planner.send(path + hidden["tag"])["total"] == 0
    page = planner.send(path + selected["tag"])
    assert page["total"] == 2 and page["next_cursor"]
    second = planner.send(path + selected["id"] + "&cursor=" + page["next_cursor"])
    assert second["total"] == 2 and not second["next_cursor"]
    assert page["items"][0]["seq"] > second["items"][0]["seq"]
    assert second["items"][0]["new"]["tag"] == selected["tag"]
    assert "occurred_at" in page["items"][0] and "synthetic_at" in page["items"][0]
    planner.send("/history?cursor=invalid", status=422)
