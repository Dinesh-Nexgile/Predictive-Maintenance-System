"""P12 evidence controls. Fake approvals and data stay inside isolated unit cases."""

import ast
import json
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from scripts import quality, release, release_register


def test_delivery_sequence_includes_every_issue_once_and_all_acceptance_tests():
    document = (quality.ROOT / "docs/delivery.md").read_text("utf8")
    seen = set()
    for line in document.splitlines():
        if not line.startswith("| [#"):
            continue
        row = line.split("|")
        number = int(row[1].split("#")[1].split()[0])
        assert number not in seen
        assert set(map(int, re.findall(r"#(\d+)", row[4]))) <= seen
        assert int(row[5]) > 0
        seen.add(number)
    assert seen == set(range(1, 87))
    criteria = json.loads((quality.ROOT / "docs/acceptance.json").read_bytes())
    assert len(criteria) == 440
    assert {int(k[1:].split(".")[0]) for k in criteria} == seen
    assert set(criteria) <= set(release.review_sheet("hash", "full")["required"])
    assert (quality.ROOT / "docs/demo-limits.md").read_text("utf8") == release_register.limits()
    registered = quality.trace()["cases"]
    selectors = {
        node.name
        for file in Path(__file__).parent.glob("test_*.py")
        for node in ast.parse(file.read_bytes()).body
        if isinstance(node, ast.FunctionDef)
    }
    for case in registered.values():
        if case["kind"] == "acceptance":
            test = case["automated"]
            assert any(t == test or t.startswith(test + "_") for t in selectors), test


def test_documented_examples_reference_installed_schema_and_file_bytes():
    fixtures = quality.ROOT / "fixtures/exchange"
    hashes = json.loads((fixtures / "checksums.json").read_text())
    guide = (quality.ROOT / "docs/site-exchange.md").read_text("utf8")
    assert sorted(hashes) == sorted(p.name for p in fixtures.glob("DPSU-*.json"))
    for name, expected in hashes.items():
        assert name in guide and release.digest(fixtures / name) == expected
        envelope = json.loads((fixtures / name).read_bytes())
        assert envelope["reporting_group"] in guide
    schema = json.loads((quality.ROOT / "backend/openapi.json").read_bytes())
    for path in ("site-imports", "site-imports/{id}", "reporting-groups", "runs/{id}/playback"):
        assert "/api/v1/pm/" + path in schema["paths"]
    assert not re.search(
        r"demo start[^\n]*--fixture", (quality.ROOT / "docs/june-rehearsal.md").read_text("utf8")
    )


def test_review_scope_is_derived_and_has_no_default_pass():
    register = quality.trace()
    sheet = release.review_sheet("hash", "formula")
    assert set(register["cases"]) <= set(sheet["required"])
    assert set(register["phases"]) <= set(sheet["required"])
    assert (
        sum(k.startswith("Screen/") for k in sheet["required"])
        == (len(register["screens"]) + 2) * 7
    )
    assert all(("Route" + r) in sheet["required"] for r in register["routes"])
    assert not [r for r in sheet["results"] if r["status"] != "not run"]
    full = release.review_sheet("hash", "full")
    assert {f"DR-04.T{n}" for n in range(1, 16)} <= set(full["required"])
    assert len(sheet["required"]) == len(set(sheet["required"]))


def test_frozen_candidate_ignores_delivery_order_but_rejects_modified_bytes(tmp_path, monkeypatch):
    files = {"api": "first", "browser": "second"}
    assert release.build_id(files) == release.build_id(dict(reversed(list(files.items()))))
    monkeypatch.setattr(release, "inputs", lambda **kwargs: files)
    folder = tmp_path / "review"
    release.freeze(folder, "formula", None)
    assert release.assess(folder)["decision"] == "hold"
    with pytest.raises(FileExistsError):
        release.freeze(folder, "formula", None)
    with pytest.raises(ValueError):
        release.freeze(tmp_path / "bad", "full", None)
    files["api"] = "third"
    result = release.assess(folder)
    assert result["decision"] == "hold" and any("Frozen sources" in r for r in result["blockers"])
    assert json.loads((folder / "decision.json").read_bytes()) == result
    secret = tmp_path / "private.json"
    secret.write_text("outside")
    with pytest.raises(ValueError):
        release.evidence_file(folder, "../private.json")


def test_phase_order_and_real_machine_attestation():
    start = datetime.now(UTC)
    times = [(start + timedelta(seconds=i)).isoformat() for i in range(7)]
    freeze = {"frozen_at": times[0]}
    timing = {"issue": 82, "reviewer": "A", "timestamp": times[1], "updated_at": times[2]}
    recovery = {
        "issue": 83,
        "reviewer": "B",
        "started_at": times[3],
        "updated_at": times[4],
        "checks": {
            k: {"status": "passed"} for k in ("services", "journey", "physical_disconnection")
        },
    }
    suite = {"started": times[5], "finished": times[6]}
    assert not release.sequence_gaps(freeze, timing, recovery, suite)
    recovery["checks"]["physical_disconnection"]["status"] = "blocked"
    assert release.sequence_gaps(freeze, timing, recovery, suite)
    recovery["started_at"] = times[1]
    assert "serially" in release.sequence_gaps(freeze, timing, recovery, suite)[0]


def journeys():
    return [
        {
            "case": f"J{n}-{method}-{trial}",
            "build": "build",
            "result": "passed",
            "actual_method": method,
            "fixture": fixture,
            "run_id": f"{n}-{method}-{trial}",
            "digest": "business",
            "manifest_digest": "fixture",
            "report_id": "summary",
            "first_warning": "instant",
            "script_digest": "script",
            "revision": 1,
            "samples": 5,
            "outcome": "resolved",
            "independent_review": "passed",
            "during": ("8/10", "4/5", "2/3", "2/3")[n - 1],
            "after": ("9/10", "5/5", "3/3", "3/3")[n - 1],
        }
        for n, fixture in enumerate(release.FIXTURES, 1)
        for method in ("formula", "model")
        for trial in (1, 2)
    ]


@pytest.mark.parametrize(
    "key",
    [
        "build",
        "actual_method",
        "report_id",
        "during",
        "digest",
        "independent_review",
        "first_warning",
        "samples",
        "run_id",
    ],
)
def test_journey_evidence_cannot_mix_runs_methods_or_claim_blocked_model(key):
    rows = journeys()
    assert not release.journey_gaps(rows, "full", "build")
    rows[0][key] = rows[1]["run_id"] if key == "run_id" else None
    assert release.journey_gaps(rows, "full", "build")
    rows = journeys()
    for row in rows:
        if row["actual_method"] == "model":
            row["result"] = "blocked"
    assert Counter(r["result"] for r in rows) == {"passed": 8, "blocked": 8}
    assert release.journey_gaps(rows, "full", "build")
    assert not release.journey_gaps(rows, "formula", "build")
    assert release.journey_gaps(rows[:-1], "formula", "build")
    rows[-1]["case"] = "unrelated"
    assert release.journey_gaps(rows, "formula", "build")


def test_diagnostic_cannot_replace_a_release_or_hide_changed_browser_details(tmp_path, monkeypatch):
    monkeypatch.setattr(release, "inputs", lambda **kwargs: {"api": "verified"})
    folder = tmp_path / "review"
    build = release.freeze(folder, "formula", None)
    details = folder / "browser-details.json"
    release.save(details, {"suites": []})
    record = {
        "build": build,
        "status": "passed",
        "purpose": "diagnostic",
        "artifacts": {details.name: release.digest(details)},
    }
    release.save(folder / "verification.json", record)
    release.save(details, {"suites": ["changed"]})
    result = release.assess(folder)
    assert result["decision"] == "hold"
    assert "A development diagnostic cannot approve a release" in result["blockers"]
    assert "Browser detail record changed" in result["blockers"]


def test_browser_results_preserve_project_and_case(tmp_path):
    xml = tmp_path / "browser.xml"
    xml.write_text(
        '<testsuite><testcase name="[chrome] test"/><testcase name="[edge] test">'
        "<failure/></testcase></testsuite>"
    )
    assert quality.test_results(xml) == {"[chrome] test": "passed", "[edge] test": "failed"}
