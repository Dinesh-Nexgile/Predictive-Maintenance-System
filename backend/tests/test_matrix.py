"""P9 cardinality, batch visibility and incomplete-evidence guards."""

from collections import Counter

import pytest
from aimi.core.clock import iso
from aimi.feed.simulation import HOUR
from aimi.pm.catalogue import reference

from scripts.matrix_report import audit
from scripts.verify_matrix import START, cases, verify, visibility


def test_case_plan_is_complete_and_partitioned(tmp_path):
    plan = cases()
    assert Counter(r["category"] for r in plan) == {
        "functional": 100,
        "directional": 40,
        "duration": 300,
    }
    domains = reference()["fixtures"]
    assert len(domains) == 5
    profiles = reference()["profiles"]
    assert sum(len(p["modes"]) for p in profiles) == 40
    for p in profiles:
        code = p["code"]
        subset = [r for r in plan if r["profile"] == code]
        assert len(subset) == 22
        assert {r["slot"] for r in subset if r["category"] == "directional"} == {
            "primary",
            "alternate",
        }
        assert {(r["days"], r["speed"]) for r in subset if r["category"] == "duration"} == {
            (d, s) for d in [7, 14, 30, 60, 90] for s in (1, 2, 4)
        }
    with pytest.raises(ValueError, match="Unknown profile"):
        verify(tmp_path / "empty", "test", ["not-a-profile"])
    with pytest.raises(ValueError, match="incomplete matrix"):
        audit([])


def test_visibility_at_cutoff_is_not_pre_crossing():
    row = {"first_warning": iso(START + 3 * HOUR), "crossing": iso(START + 8 * HOUR), "speed": 4}
    assert visibility(row) == {
        "visible_warning": iso(START + 8 * HOUR),
        "visible_lead_hours": None,
        "visible_missed": True,
    }
    assert visibility({**row, "speed": 1})["visible_lead_hours"] == 4
    assert visibility({**row, "first_warning": None})["visible_missed"]
    assert not visibility({**row, "crossing": None})["visible_missed"]
    assert (
        visibility({**row, "first_warning": iso(START + 4 * HOUR), "speed": 2})[
            "visible_lead_hours"
        ]
        == 4
    )


@pytest.fixture(scope="module")
def june_matrix(tmp_path_factory):
    from scripts.verify_matrix import install

    return install(tmp_path_factory.mktemp("scenario-matrix"), "june")


@pytest.mark.parametrize("code", ["S01", "S02", "S03", "S04", "S07", "S08", "S09", "S14"])
def test_simulated_evidence_reaches_decision_boundary(june_matrix, code):
    from aimi.core import db
    from aimi.feed.simulation import generate_slice
    from aimi.pm import alerts, anomalies, condition, evidence, forecast_history, ingest, runtime

    path, fixture = june_matrix
    primary = next(m for m in fixture["components"] if m["key"] == "LV-07:L01")
    targets = [primary]
    if code == "S09":
        targets.append(
            next(
                m
                for m in fixture["components"]
                if m["code"] == "L01" and m["asset_id"] != primary["asset_id"]
            )
        )
    writer = {
        "code": code,
        "component_id": primary["component_id"],
        "profile_id": primary["profile_id"],
        "days": 7,
        "start_at": START,
    }
    end = START + (50 if code == "S14" else 175) * HOUR
    data = generate_slice({**fixture, "components": targets}, START, end, [writer], defaults=False)
    with db.connect(path) as c:
        c.exec_driver_sql("BEGIN")
        uid = c.exec_driver_sql(
            "SELECT id FROM core_user WHERE username='ingest_service'"
        ).scalar_one()
        receipt = ingest.import_rows(
            c, uid, data["readings"], now=end, interval=(START, end), queue=False
        )
        assert receipt["rejected_count"] == 0
        for m in targets:
            cid = m["component_id"]
            target = next(
                item for item in evidence.components(c, [m["asset_id"]]) if item.component_id == cid
            )
            source = evidence.Source(
                c, target, condition.configuration(c), evidence.limits(c), START, end
            )
            frames = [(at, [source.packet(at, at)]) for at in range(START + HOUR, end + HOUR, HOUR)]
            evidence.fill_formulas(frames)
            plans = forecast_history.plans(c, m["asset_id"])
            prior = None
            for at, (packet,) in frames:
                f = packet["formula"]
                state = (
                    tuple((w["issue_group"], w["severity"]) for w in packet["statistical"]),
                    f["observed_limit"],
                )
                if state == prior and at != end:
                    continue
                prior = state
                c.exec_driver_sql("UPDATE core_feed SET batch_to_at=?", (at,))
                decision = runtime.decide(c, packet)
                anomalies.publish(c, packet, decision, set(packet["clear_groups"]))
                key, changed = forecast_history.publish(c, packet, decision, plans, target.timezone)
                alerts.publish(c, packet, decision, key, changed)
            count = c.exec_driver_sql(
                "SELECT count(*) FROM pm_alert WHERE component_id=?", (cid,)
            ).scalar_one()
            if code in ("S01", "S07", "S14"):
                assert not count
            elif code == "S08":
                assert not c.exec_driver_sql("SELECT 1 FROM pm_action_decision LIMIT 1").first()
                assert not decision.get("failure_mode_id")
            else:
                assert count == 1 and any(p[0]["formula"]["observed_limit"] for _, p in frames)
                if code == "S04" or m != primary:
                    assert any(
                        p[0]["formula"]["hours"]
                        and 0
                        < p[0]["formula"]["hours"][0]
                        <= p[0]["formula"]["hours"][1]
                        <= p[0]["formula"]["hours"][2]
                        for _, p in frames
                    )
            if code == "S14":
                assert packet["epoch"] == 2 and not decision["hours"]
                last = c.exec_driver_sql(
                    """SELECT unavailable_reason,next_review_action FROM pm_forecast
                        WHERE component_id=? ORDER BY version_no DESC LIMIT 1""",
                    (cid,),
                ).one()
                assert "20" in last.unavailable_reason and last.next_review_action
        c.rollback()
