import json
from collections import Counter

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scripts import quality


def test_traceability_and_fixture():
    manifest = quality.trace()
    assert manifest == json.loads((quality.ROOT / "docs/traceability.json").read_text("utf8"))
    assert len(manifest["phases"]) == 13
    assert len(manifest["screens"]) >= 22
    assert {
        "/login",
        "/account/password",
        "/admin/settings",
        "/admin/audit",
        "/admin/users",
        "/pm/models",
    } <= manifest["routes"].keys()
    assert (
        len({x["automated"] for x in manifest["cases"].values() if x["kind"] == "acceptance"}) == 26
    )
    fixture = json.loads((quality.ROOT / "fixtures/logistics.json").read_text())
    assert fixture["purpose"] == "test-only"
    assert {c["id"] for c in fixture["cases"]} == {"wear", "load", "gap", "conflict", "completion"}


def test_skipped_or_missing_cannot_pass(tmp_path):
    path = tmp_path / "report.xml"
    path.write_text('<testsuite><testcase name="test_pm_f15_a1"><skipped/></testcase></testsuite>')
    record = dict.fromkeys(quality.FIELDS, "sample")
    record.update(case="PM-F15.A1", phase="P11", status="passed", manual="passed")
    current = {"build": "sample", "results": [record], "findings": [], "phase": "P11"}
    assert quality.review_gaps(current, ["PM-F15.A1"], quality.test_results(path))
    assert quality.review_gaps(current, ["PM-F15.A1"], {})
    path.write_text('<testsuite><testcase name="test_pm_f15_a1"/></testsuite>')
    results = quality.test_results(path)
    assert not quality.review_gaps(current, ["PM-F15.A1"], results)
    current["findings"].append(
        {
            "status": "fixed",
            "regression": "test_pm_f15_a1",
            "retested": True,
            "developer": "owner",
            "retester": "owner",
        }
    )
    assert quality.review_gaps(current, ["PM-F15.A1"], results)
    current["findings"][0]["retester"] = "reviewer"
    assert not quality.review_gaps(current, ["PM-F15.A1"], results)


def test_branch_threshold_per_module(tmp_path):
    (tmp_path / "pm").mkdir()
    (tmp_path / "pm/detection.py").touch()
    sample = {"meta": {"branch_coverage": True}, "files": {}}
    assert quality.coverage_gaps(sample, tmp_path)
    counts = {"num_branches": 100, "covered_branches": 89}
    sample["files"]["backend/aimi/pm/detection.py"] = {"summary": counts}
    assert quality.coverage_gaps(sample, tmp_path)
    counts["covered_branches"] = 90
    assert not quality.coverage_gaps(sample, tmp_path)


def assert_projection_invariants(records, project, forecast):
    """Reusable properties for the P2, P4 and P8 service adapters."""
    first = project(records)
    assert first == project(list(reversed(records)))
    assert first == project(records + records)
    assert sum(first.values()) == len({r[0] for r in records})
    assert forecast(records) == forecast(list(records))


@given(
    st.dictionaries(st.integers(0, 99), st.sampled_from(["ready", "out", "unknown"]), max_size=20)
)
def test_property_oracle_detects_double_counting(assets):
    rows = list(assets.items())
    projection = lambda xs: Counter(dict(xs).values())
    forecast = lambda xs: tuple(sorted(xs))
    assert_projection_invariants(rows, projection, forecast)
    if rows:
        with pytest.raises(AssertionError):
            assert_projection_invariants(rows, lambda xs: Counter(v for k, v in xs), forecast)
