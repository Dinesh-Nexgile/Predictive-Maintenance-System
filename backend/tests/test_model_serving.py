"""DR-04.T5,T7,T8,T10,T12,T13,T14. Disposable operator releases, real SQLite, auth and worker."""

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace
from uuid import uuid4

import joblib
import numpy as np
import pytest
from aimi.api import create_app
from aimi.cli import demo
from aimi.core import backup, db
from aimi.ml import artifacts, explanations, features, hybrid
from aimi.pm import condition, evidence, fixtures, forecast_history, registry, runtime
from aimi.pm.catalogue import canonical, digest
from fastapi.testclient import TestClient
from model_fixture import install
from test_simulator_api import PM, Session


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    root = tmp_path_factory.mktemp("trained")
    demo.prepare(root)
    return root, install(root, 401), install(root, 402)


@pytest.fixture
def site(trained, tmp_path):
    root, *_ = trained
    path = tmp_path / "aimi.db"
    with db.connect(root / "aimi.db") as c:
        backup._sqlite_copy(c.connection.driver_connection, path)
    shutil.copytree(root / "models", tmp_path / "models")
    return create_app(path), root / "demo-accounts.txt"


def select(admin, bundle, code="L01"):
    result = admin.send("/models")
    row = next(r for r in result["items"] if r["bundle"] == bundle and r["code"] == code)
    return "/models/" + row["id"] + "/activate", {
        "version_ids": [row["id"]],
        "reason": "Controlled test",
        "expected_digest": result["active_digest"],
    }


def test_registry_refresh_reuses_only_unchanged_smoke_checks(site, trained):
    _, first, _ = trained
    admin = Session(site, "platform_admin")
    artifacts.verified.cache_clear()
    artifacts._probe_receipt.cache_clear()
    page = admin.send("/models")
    assert admin.send("/models") == page
    assert artifacts.verified.cache_info().misses == 2
    row = next(r for r in page["items"] if r["bundle"] == first and r["qualified"])
    assert "by_duration" not in row["training"]
    assert "by_duration" in admin.send("/models/" + row["id"])["training"]
    root = admin.path.parent
    (root / "models" / first / artifacts.FILE).write_bytes(b"corrupt")
    current = admin.send("/models")["items"]
    assert all(
        r["health"] == ("invalid" if r["bundle"] == first else "verified")
        for r in current
        if r["qualified"]
    )


def test_roles_gate_replay_and_rollback(site, trained):
    _, first, second = trained
    app, _ = site
    assert TestClient(app).get(PM + "/models").status_code == 401
    admin = Session(site, "platform_admin")
    reader = Session(site, "pm_reviewer")
    Session(site, "security_auditor").send("/models", status=403)
    reader.send("/models/missing", status=404)
    admin.send("/components/missing/model-results", status=403)
    reader.send("/components/missing/model-results", status=404)
    path, body = select(admin, first)
    page = reader.send("/models?limit=2")
    assert page["total"] == 40 and len(page["items"]) == 2
    assert (
        reader.send("/models?cursor=" + page["next_cursor"])["items"]
        == reader.send("/models")["items"][2:]
    )
    detail = reader.send("/models/" + body["version_ids"][0])
    assert detail["qualified"] and detail["health"] == "verified"
    for field in (
        "activated_by",
        "file_name",
        "asset_id",
        "evidence_ids",
        "points",
        "component_id",
    ):
        assert field not in json.dumps(detail)
    reader.send(path, body, 403)
    admin.send(path, {**body, "reason": " "}, 422)
    admin.send(path, {**body, "version_ids": []}, 422)
    bad, blocked = select(admin, first, "L03")
    assert admin.send(bad, blocked, 409)["code"] == "MODEL_TARGETS_MISSED"
    other, rollback = select(admin, second, "L02")
    mixed = [*body["version_ids"], *rollback["version_ids"]]
    assert admin.send(path, {**body, "version_ids": mixed}, 409)["code"] == "MODEL_TARGETS_MISSED"
    key = str(uuid4())
    first_page = admin.send(path, body, key=key)
    assert admin.send(path, body, key=key) == first_page
    assert (
        admin.send(path, {**body, "reason": "different"}, 409, key=key)["code"]
        == "IDEMPOTENCY_MISMATCH"
    )
    assert admin.send(other, rollback, 409)["code"] == "VERSION_CONFLICT"
    rollback["expected_digest"] = first_page["active_digest"]
    newer = admin.send(other, rollback)
    assert [r["id"] for r in newer["items"] if r["status"] == "active"] == rollback["version_ids"]
    assert reader.send("/models/" + detail["id"])["status"] == "retired"
    restored = admin.send(path, {**body, "expected_digest": newer["active_digest"]})
    assert [r["id"] for r in restored["items"] if r["status"] == "active"] == body["version_ids"]
    assert admin.client.get("/health").json()["model_status"] == "verified"
    with db.connect(admin.path) as c:
        assert (
            c.exec_driver_sql(
                "SELECT count(*) FROM core_audit_event WHERE action='model.activate' AND actor_user_id IS NOT NULL AND reason='Controlled test'"
            ).scalar()
            == 3
        )


def test_racing_promotions(site, trained):
    _, one, two = trained
    admin = Session(site, "platform_admin")
    attempts = [select(admin, b) for b in (one, two)]

    def send(args):
        path, body = args
        return admin.client.post(
            PM + path, json=body, headers={"Idempotency-Key": str(uuid4())}
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(send, attempts)) == [200, 409]


def test_integrity_and_lost_file(site, trained, monkeypatch):
    _, one, two = trained
    admin = Session(site, "platform_admin")
    path, body = select(admin, one)
    admin.send(path, body)
    other, second = select(admin, two)
    root = admin.path.parent
    f = root / "models" / one / artifacts.FILE
    f.unlink()
    assert admin.client.get("/health").json()["model_status"] == "degraded"
    assert admin.send("/models/" + body["version_ids"][0])["health"] == "missing"
    with db.connect(admin.path) as c:
        d = runtime.decide(c, packet(c, 72))
        assert d["reason"] == "missing_artifact" and d["method"] == "formula"
    broken = root / "models" / two
    monkeypatch.setattr(joblib, "load", lambda *_: pytest.fail("untrusted bytes reached joblib"))
    artifacts.verified.cache_clear()
    (broken / artifacts.FILE).write_bytes(b"corrupt")
    assert admin.send(other, second, 409)["code"] == "MODEL_TARGETS_MISSED"
    manifest = json.loads((broken / "manifest.json").read_bytes())
    manifest["metadata"]["schema"]["version"] = "v1"
    (broken / "manifest.json").write_text(json.dumps(manifest))
    assert admin.send(other, second, 409)["code"] == "MODEL_TARGETS_MISSED"
    with pytest.raises(ValueError):
        artifacts.folder(root, "../escape")
    assert admin.send("/models")["active_digest"] == second["expected_digest"]


def packet(c, usage, *, epoch=1, profile="L01"):
    m = next(row for row in evidence.components(c, None) if row.profile == profile)
    at = fixtures.START + usage * evidence.HOUR
    source = evidence.Source(
        c, m, condition.configuration(c), evidence.limits(c), fixtures.START, at
    )
    p = source.packet(at, at)
    evidence.fill_formulas([(at, [p])])
    profile = next(
        comp
        for comp in fixtures.load_manifest(c)["components"]
        if comp["component_id"] == m.component_id
    )
    for i, (ch, s) in enumerate(zip(p["channels"], profile["signals"], strict=True)):
        ch["samples"] = [
            {
                "id": i * 10000 + j,
                "observed_at": fixtures.START + j * evidence.HOUR,
                "received_at": fixtures.START + j * evidence.HOUR,
                "usage": j,
                "value": s["low"] + (s["high"] - s["low"]) * (0.65 if i == 0 else 0.25),
                "low": s["low"],
                "high": (s["low"] + s["high"]) / 2,
                "direction": s["direction"],
                "threshold": s["threshold"],
                "unit": s["unit"],
                "context": {
                    "state": "steady",
                    "load": "low",
                    "usage_increment": 1,
                    "environment": "standard",
                    "epoch": epoch,
                    "ambient": 26.0,
                },
            }
            for j in range(usage - 71, usage + 1)
        ]
        ch["operating_condition_id"] = "test-condition"
    p["formula"].update(hours=[70, 90, 100], observed_limit=False, is_incomplete=False, reason=None)
    p.update(usage=usage, epoch=epoch, observed_at=at, fresh=True, gap=False, statistical=[])
    return p


def test_demo_mode_switch_uses_the_selected_source_and_fences_old_work(site, trained):
    _, one, _ = trained
    planner = Session(site, "pm_planner")
    admin = Session(site, "platform_admin")
    reader = Session(site, "pm_reviewer")
    active = admin.send(*select(admin, one))
    model_id = next(item["id"] for item in active["items"] if item["status"] == "active")

    path = "/feed/demo-mode"
    command = planner.command(mode="synthetic_fallback")
    reader.send(path, command, 403, method="PUT")
    synthetic = planner.send(path, command, method="PUT")
    assert synthetic["demo_mode"] == "synthetic_fallback"

    def statistical(c):
        p = packet(c, 72)
        result = runtime.decide(c, p)
        assert result["origin"] == "formula" and result["hours"] == [70, 90, 100]
        assert result["demo_mode"] == "synthetic_fallback"
        return p["component_id"]

    cid = db.write(planner.path, statistical)
    row = reader.send(f"/components/{cid}/model-results")["items"][0]
    assert row["model_version_id"] is None
    assert row["demo_mode_version"] == synthetic["demo_mode_version"]

    changed = planner.send(path, planner.command(mode="trained_models"), method="PUT")
    assert changed["demo_mode_version"] == synthetic["demo_mode_version"] + 1
    assert planner.send(path, command, 409, method="PUT")["code"] == "VERSION_CONFLICT"

    def trained_results(c):
        results = [runtime.decide(c, packet(c, h)) for h in (80, 88, 96)]
        assert all(r["origin"] == "model" for r in results)
        assert results[0]["hours"] is None
        assert results[-1]["method"] == "model" and results[-1]["hours"] == [40, 60, 80]
        missing = packet(c, 96, profile="L02")
        unavailable = runtime.decide(c, missing)
        assert unavailable["origin"] == "unavailable"
        assert unavailable["reason"] == "no_active_model" and unavailable["hours"] is None
        forecast_history.publish(c, missing, unavailable, [], "Asia/Kolkata")
        return missing["component_id"]

    missing = db.write(planner.path, trained_results)
    row = reader.send(f"/components/{cid}/model-results")["items"][0]
    assert row["demo_mode"] == "trained_models" and row["model_version_id"] == model_id
    forecast = reader.send(f"/components/{missing}/forecasts")["items"][0]
    assert forecast["demo_mode"] == "trained_models"
    assert forecast["status"] == "unavailable" and forecast["remaining_expected"] is None


def test_decision_and_evidence(site, trained):
    _, one, _ = trained
    admin = Session(site, "platform_admin")
    admin.send(*select(admin, one))
    with db.connect(admin.path) as c:
        p = packet(c, 72)
        cid = p["component_id"]
        a, b, d = [packet(c, h) for h in (72, 80, 88)]
        runtime.prime(c, [(0, [a]), (1, [b]), (2, [d])])
        decisions = [runtime.decide(c, source) for source in [a, b, d]]
        assert all(r["origin"] == "model" for r in decisions), decisions[0]
        current = decisions[-1]
        assert (
            current["state"]["confirmed_at"] == d["cutoff"]
            and current["state"]["onset"] == a["cutoff"]
        )
        assert current["method"] == "model" and current["hours"] == [40, 60, 80]
        assert current["q"] == 20 and current["warnings"][0]["issue_group"] == "primary_drift"
        assert current["problem_class"] == "primary_drift" and current["failure_mode_id"]
        plans = forecast_history.plans(c, d["asset_id"])
        forecast_history.publish(c, d, current, plans, "Asia/Kolkata")
        retained = runtime.decide(c, packet(c, 89))
        assert retained["issued_at"] == current["issued_at"] and retained["consumed"] == 1
        assert retained["state"]["streak"] == 3 and retained["method"] == "model"
        tighter = packet(c, 90)
        tighter["formula"]["hours"] = [12, 22, 32]
        r = runtime.decide(c, tighter)
        assert (
            r["reason"] == "earlier_statistical_deadline"
            and r["method"] == "formula"
            and "q" not in r
        )
        forecast_history.publish(c, tighter, r, plans, "Asia/Kolkata")
        c.commit()
    reader = Session(site, "pm_reviewer")
    latest, original = reader.send(f"/components/{cid}/forecasts?limit=2")["items"]
    assert latest["method"] == "formula" and latest["q"] is None and latest["timing_review"]
    assert (
        original["method"] == "model"
        and original["q"] == 20
        and original["remaining_expected"] == 60
    )
    page = reader.send(f"/components/{cid}/model-results?limit=3")
    # Initial statistical assessment at seeding, followed by five scored or retained decisions.
    assert page["total"] == 6 and page["next_cursor"]
    record = page["items"][-1]
    assert len(record["evidence_ids"]) == len(d["channels"]) * 72
    assert len(record["inputs"]["x"]) == 42 and record["hours"] == current["hours"]
    assert len(record["impacts"]) == len(d["channels"]) and record["scores"] == current["scores"]
    assert (
        len(reader.send(f"/components/{cid}/model-results?cursor=" + page["next_cursor"])["items"])
        == 3
    )
    assert admin.send(f"/components/{cid}/model-results", status=403)["code"] == "PERMISSION_DENIED"


def test_out_of_support_and_failures(site, trained, monkeypatch):
    _, one, _ = trained
    admin = Session(site, "platform_admin")
    admin.send(*select(admin, one))
    with db.connect(admin.path) as c:
        for h in (72, 80):
            runtime.decide(c, packet(c, h))
        p = packet(c, 88)
        for ch in p["channels"]:
            ch["samples"][-1]["context"]["ambient"] = 10001.0
        d = runtime.decide(c, p)
        assert d["origin"] == "model" and d["reason"] == "outside_support: ambient"

        def fail(*args):
            raise TimeoutError

        monkeypatch.setattr(explanations, "predict", fail)
        d = runtime.decide(c, packet(c, 96))
        assert d["reason"] == "regressor_failure" and d["warnings"] and d["origin"] == "model"
        p = packet(c, 97)
        p["gap"] = True
        assert runtime.decide(c, p)["reason"] == "missing_input"
        assert runtime.decide(c, packet(c, 98))["state"]["streak"] == 1
        assert runtime.decide(c, packet(c, 106, epoch=2))["state"]["streak"] == 1
        p = packet(c, 114, epoch=2)
        p["channels"][0]["samples"][-1]["context"]["load"] = "unsupported"
        assert runtime.decide(c, p)["reason"] == "unsupported context"
        monkeypatch.setattr(explanations, "detector", fail)
        p = packet(c, 122)
        p["formula"].update(hours=None, reason="insufficient trend")
        d = runtime.decide(c, p)
        assert d["reason"] == "detector_failure" and d["origin"] == "formula" and d["hours"] is None
        p["formula"]["observed_limit"] = True
        d = runtime.decide(c, p)
        assert d["reason"] == "observed_limit" and d["hours"] == [0, 0, 0]


def test_boundary_persistence_and_novelty():
    def step(old, boundary, kind, joint=False, novelty=0.7, agreement=True):
        return hybrid.advance(
            old,
            boundary=boundary,
            at=boundary,
            scores={k: float(k == kind) for k in ("normal", "primary_drift", "alternate_drift")},
            novelty=novelty,
            known_cutoff=0.65,
            novelty_cutoff=0.5,
            joint=joint,
            persistent=False,
            agreement=agreement,
        )

    with pytest.raises(ValueError, match="invalid detector output"):
        step(None, 72, "normal", novelty=float("nan"))
    a = step(None, 72, "primary_drift", True)
    b = step(a, 80, "primary_drift")
    assert not b["unknown"] and step(b, 80, "primary_drift") == b
    known = step(b, 88, "primary_drift")
    assert known["known_onset"] == 72 and known["confirmed_at"] == 88
    changed = step(b, 88, "alternate_drift", True)
    assert changed["streak"] == 1 and changed["unknown"] and changed["unknown_onset"] == 72
    assert step(b, 88, "primary_drift", agreement=False)["review"]
    for h in (96, 104, 112):
        known = step(known, h, "normal", novelty=0.2)
        changed = step(changed, h, "normal", novelty=0.2)
        assert bool(known["known"]) == (h != 112)
        assert changed["unknown"] == (h != 112)


def test_signed_effects_replay_and_unavailability(monkeypatch):
    signals = [{"code": k, "unit": "mm"} for k in ("V", "A", "B")]
    original = np.column_stack((np.full(72, 0.6), np.full(72, 0.2), np.full(72, 0.2)))
    inputs = {
        "progress": original.tolist(),
        "usage": list(range(72)),
        "loads": ["low"] * 72,
        "ambient": 25,
    }
    reference = {"low": [0, 0, 0]}
    policy = {"minimum": [-100] * 42, "maximum": [100] * 42}

    class Detector:
        def score_samples(self, x):
            return -(x[:, 1] + x[:, 13] + x[:, 25] + x[:, 36])

    class Fault:
        classes_ = ("other", "winner")

        def predict_proba(self, x):
            return np.column_stack((1 - x[:, 1], x[:, 1]))

    class Life:
        def predict(self, x):
            return 100 * (1 - x[:, 13])

    models = {"forest": Detector(), "fault": Fault(), "life": Life()}

    def run(point=80):
        return explanations.explain(
            inputs,
            signals,
            reference,
            models,
            policy,
            novelty=1.12,
            winner="winner",
            score=0.6,
            point=point,
        )

    effects, ranks = run()
    assert ranks["novelty"] == ["V", "A", "B"] and ranks["hours"] == ["A", "B", "V"]
    for slot, signal in enumerate(signals):
        x = original.copy()
        x[:, slot] = 0
        perturbed = features.vector(x, inputs["usage"], "low", 25.0)
        row = next(e for e in effects if e["signal"] == signal["code"])
        assert row["novelty"] == pytest.approx(1.12 - (sum(perturbed[[1, 13, 25]]) + perturbed[36]))
        assert row["score"] == pytest.approx(0.6 - perturbed[1])
        assert row["hours"] == pytest.approx(80 - 100 * (1 - perturbed[13]))
    assert all(e["hours"] is None for e in run(None)[0])
    policy["minimum"][1] = 0.1
    assert run()[0][0]["reason"].startswith("outside support")
    monkeypatch.setattr(Life, "predict", lambda self, x: np.array([-1]))
    assert run()[0][1]["reason"] == "lifetime prediction unavailable"
    monkeypatch.setattr(
        Detector,
        "score_samples",
        lambda self, x: np.array([float("nan")]) if x[0, 1] == 0 else x[:, 1],
    )
    assert run()[0][-1]["reason"] == "invalid perturbation"
    assert run()[0][0]["novelty"] is not None


def test_schema_policy_calibration_and_provenance_checked_before_deserialization(
    trained, monkeypatch
):
    home, one, _ = trained
    with db.connect(home / "aimi.db") as c:
        row = (
            c.exec_driver_sql(
                """SELECT * FROM pm_model_version WHERE targets_met=1
            AND json_extract(training_json,'$.candidate_digest')=? LIMIT 1""",
                (one,),
            )
            .mappings()
            .one()
        )
    attrs = dict(row)
    assert artifacts.load(home, SimpleNamespace(**attrs))[1]["candidate_digest"] == one
    artifacts.verified.cache_clear()
    monkeypatch.setattr(
        joblib, "load", lambda *_: pytest.fail("rejected metadata reached deserialization")
    )
    for key, value in [
        ("input_version", "obsolete"),
        ("file_name", "../outside.joblib"),
        ("targets_met", 0),
        ("data_sha256", "unknown"),
        ("warning_level", 0.2),
    ]:
        with pytest.raises(ValueError):
            artifacts.load(home, SimpleNamespace(**{**attrs, key: value}))
    for key in (
        "classes",
        "checksums",
        "calibration",
        "versions",
        "schema",
        "policy",
        "revisions",
        "seed",
        "training",
    ):
        info = json.loads(attrs["training_json"])
        info[key] = {}
        with pytest.raises(ValueError):
            artifacts.load(home, SimpleNamespace(**{**attrs, "training_json": json.dumps(info)}))
    for key in ("shared", "outcome"):
        info = json.loads(attrs["training_json"])
        next(iter(info[key]["gates"].values()))["passed"] = False
        with pytest.raises(ValueError):
            artifacts.load(home, SimpleNamespace(**{**attrs, "training_json": json.dumps(info)}))
    for key in ("model_accuracy_json", "formula_accuracy_json"):
        with pytest.raises(ValueError):
            artifacts.load(home, SimpleNamespace(**{**attrs, key: "{}"}))


def test_resealed_gate_claims_rejected_before_registration_and_reload(
    trained, tmp_path, monkeypatch
):
    """Consistent file checksums cannot grant approval to inconsistent observations."""
    home, bundle, _ = trained
    root = tmp_path / "models" / bundle
    shutil.copytree(home / "models" / bundle, root)
    release = json.loads((root / "manifest.json").read_bytes())
    original = json.loads((root / "report.json").read_bytes())
    with db.connect(home / "aimi.db") as c:
        attrs = dict(
            c.exec_driver_sql(
                """SELECT * FROM pm_model_version WHERE targets_met=1
            AND json_extract(training_json,'$.code')='L01'
            AND json_extract(training_json,'$.candidate_digest')=?""",
                (bundle,),
            )
            .mappings()
            .one()
        )
    demo.prepare(tmp_path)
    db_path = tmp_path / "aimi.db"
    monkeypatch.setattr(joblib, "load", lambda *_: pytest.fail("unverified model deserialized"))
    for location, change in [
        ("shared.gates.integrity", {"value": 0}),
        ("shared.gates.calibration", {"passed": 1}),
        ("shared.gates.novelty", {"target": 0}),
        ("shared.challenge", {"confirmed_unknown": 0}),
        ("profiles.L01.gates.recall", {"operator": "<="}),
        ("profiles.L01.gates.precision", {"value": None}),
        ("profiles.L01.gates.false_per_1000h", {"target": 0.2}),
        ("profiles.L01.gates", {"coverage_low": {"passed": True}}),
        ("profiles.L01.gates.coverage_high", {"passed": False}),
        ("profiles.L01.gates.error", {"target": 99}),
        ("profiles.L01.model", {"recall": True}),
        ("profiles.L01.model", {"paired": 9}),
        ("profiles.L01.formula", {"median_lead": 30}),
        ("profiles.L01", {"paired_drivers": ["primary_drift"]}),
        ("profiles.L01", {"paired_durations": [7, 14, 30, 60]}),
        ("profiles.L01", {"targets_met": 1}),
        ("profiles.L03.gates.paired", {"passed": True}),
    ]:
        report = deepcopy(original)
        target = report
        for field in location.split("."):
            target = target[field]
        target.update(change)
        report.pop("digest")
        report["digest"] = digest(report)
        manifest = dict(release, report_sha256=digest(report))
        with pytest.raises(ValueError, match="qualification"):
            db.write(db_path, lambda c, m=manifest, r=report: registry.register(c, m, r))
        with db.connect(db_path) as c:
            assert c.exec_driver_sql("SELECT count(*) FROM pm_model_version").scalar_one() == 0
        (root / "report.json").write_text(canonical(report), "utf8")
        (root / "manifest.json").write_text(canonical(manifest), "utf8")
        info = json.loads(attrs["training_json"])
        info.update(manifest_sha256=digest(manifest), report_sha256=digest(report))
        row = SimpleNamespace(**{**attrs, "training_json": canonical(info)})
        with pytest.raises(ValueError, match="qualification"):
            artifacts.load(tmp_path, row)
    db.write(db_path, lambda c: registry.register(c, release, original))
    with db.connect(db_path) as c:
        assert tuple(
            c.exec_driver_sql("SELECT count(*),sum(targets_met) FROM pm_model_version").one()
        ) == (20, 2)


def test_estimator_and_smoke_contract(trained):
    home, _, _ = trained
    candidate, models = artifacts.candidate(home, 401)
    meta = candidate["metadata"]
    for invalid in ({**models, "extra": models["forest"]}, {**models, "life": models["fault"]}):
        with pytest.raises(ValueError, match="unexpected estimator"):
            artifacts._probe(invalid, meta, candidate["points"])
    with pytest.raises(ValueError, match="invalid probe"):
        artifacts._probe(models, meta, [[1.0, 2.0]])
    raw = (home / "models" / meta["candidate_digest"] / artifacts.FILE).read_bytes()
    candidate["probe"]["values"][0][0] += 1e-6
    with pytest.raises(ValueError, match="reload parity"):
        artifacts._load(raw, candidate)


def test_bound_mode_and_transactional_rollback(site, trained):
    _, one, _ = trained
    admin = Session(site, "platform_admin")
    admin.send(*select(admin, one))
    with db.connect(admin.path) as c:
        p = packet(c, 72)
        c.exec_driver_sql(
            """UPDATE pm_failure_mode SET pattern_json='{"driver":"P","slot":"primary"}'
            WHERE issue_group='primary_drift' AND component_type_id=?""",
            (p["component_type_id"],),
        )
        result = runtime.decide(c, p)
        assert result["reason"] == "incompatible profile" and "problem_class" not in result
        key = result["model_result_id"]
        c.rollback()
        assert not c.exec_driver_sql("SELECT 1 FROM pm_model_result WHERE id=?", (key,)).first()


def test_delayed_sample_does_not_discard_confirmed_checkpoint(site, trained):
    """A newly visible earlier sample must not replace the causal checkpoint for the present."""
    admin = Session(site, "platform_admin")
    admin.send(*select(admin, trained[1]))
    with db.connect(admin.path) as c:
        for hour in (72, 80, 88):
            current = runtime.decide(c, packet(c, hour))
        assert current["method"] == "model"
        late = packet(c, 79)
        now = packet(c, 89)
        late["cutoff"] = now["cutoff"]
        runtime.prime(c, [(now["cutoff"], [late, now])])
        previous = runtime.decide(c, late)
        assert previous["method"] == "formula" and previous["reason"] == "earlier_observation"
        retained = runtime.decide(c, now)
        assert retained["method"] == "model"
        assert retained["issued_at"] == current["issued_at"]
        assert retained["consumed"] == 1 and retained["state"] == current["state"]
        assert "state" not in previous and "score" not in previous
        assert runtime.decide(c, packet(c, 96))["state"]["streak"] == 4


def test_live_channels_filter_before_selecting_72_and_before_validating_context(site):
    from aimi.ml import data, inputs

    with db.connect(site[0].state.db_path) as c:
        p = packet(c, 80)
    profile = data.PROFILES["L01"]
    _, initial = inputs.from_channels(profile, p)
    for ch in p["channels"]:
        rows = ch["samples"]
        last = rows[-1]
        rows.reverse()
        rows.extend(
            [
                last,
                {**last, "received_at": p["cutoff"] + 1, "value": -100},
                {**last, "observed_at": p["cutoff"] + 1, "direction": "invalid"},
                {**last, "context": {**last["context"], "epoch": 2}, "threshold": None},
            ]
        )
    _, replay = inputs.from_channels(profile, p)
    assert initial["evidence_ids"] == replay["evidence_ids"]
    np.testing.assert_array_equal(initial["x"], replay["x"])
    for ch in p["channels"]:
        first = min(ch["samples"], key=lambda s: s["observed_at"])
        ch["samples"].append({**first, "observed_at": first["observed_at"] - 1, "threshold": -1})
    _, extra = inputs.from_channels(profile, p)
    np.testing.assert_array_equal(initial["x"], extra["x"])
    p["channels"][0]["samples"] = []
    with pytest.raises(ValueError, match="insufficient comparable"):
        inputs.from_channels(profile, p)
