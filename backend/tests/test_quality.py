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
    path.write_text("<testsuite/>")
    assert quality.suite_gaps(path)
    path.write_text('<testsuite><testcase name="test_pm_f15_a1"><skipped/></testcase></testsuite>')
    assert quality.suite_gaps(path)
    record = dict.fromkeys(quality.FIELDS, "sample")
    record.update(case="PM-F15.A1", phase="P11", status="passed", manual="passed")
    current = {"build": "sample", "results": [record], "findings": [], "phase": "P11"}
    assert quality.review_gaps(current, ["PM-F15.A1"], quality.test_results(path))
    assert quality.review_gaps(current, ["PM-F15.A1"], {})
    path.write_text('<testsuite><testcase name="test_pm_f15_a1"/></testsuite>')
    assert not quality.suite_gaps(path)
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


def test_package_coverage_requires_every_source_file(tmp_path):
    package = tmp_path / "pm/assessment"
    package.mkdir(parents=True)
    for name in ("first.py", "second.py"):
        (package / name).touch()
    counts = {"summary": {"num_branches": 10, "covered_branches": 10}}
    sample = {
        "meta": {"branch_coverage": True},
        "files": {"backend/aimi/pm/assessment/first.py": counts},
    }
    assert quality.coverage_gaps(sample, tmp_path)
    sample["files"]["other/pm/assessment/second.py"] = counts
    assert quality.coverage_gaps(sample, tmp_path)
    sample["files"]["backend/aimi/pm/assessment/second.py"] = counts
    assert not quality.coverage_gaps(sample, tmp_path)


def test_review_gate_checks_descriptive_test_names_and_all_variants():
    code = "PM-F12.A1"
    record = dict.fromkeys(quality.FIELDS, "sample")
    record.update(case=code, phase="P11", status="passed", manual="passed")
    review = {"phase": "P11", "build": "sample", "results": [record], "findings": []}
    tests = {"test_pm_f12_a1_last_spare": "passed"}
    assert not quality.review_gaps(review, [code], tests)
    tests["test_pm_f12_a1_disabled"] = "blocked"
    assert quality.review_gaps(review, [code], tests)


@pytest.mark.parametrize(
    "fault", ["failed", "empty", "duplicate", "unreviewed", "blank", "false", "same", "missing"]
)
def test_review_cannot_pass_incomplete_evidence(fault):
    code = "DR-01"
    record = dict.fromkeys(quality.FIELDS, "sample")
    record.update(case=code, phase="P1", status="passed")
    finding = {
        "status": "fixed",
        "regression": "test_case",
        "retested": True,
        "developer": "Sam",
        "retester": "Lee",
    }
    review = {"phase": "P1", "build": "sample", "results": [record], "findings": [finding]}
    tests = {"test_case": "passed"}
    required = [code]
    if fault == "failed":
        tests["test_related"] = "failed"
    elif fault == "empty":
        review["findings"] = []
        tests.clear()
    elif fault == "duplicate":
        required.append(code)
    elif fault == "unreviewed":
        review["results"].append({**record, "case": "additional", "status": "failed"})
    elif fault == "blank":
        record["observed"] = "   "
    elif fault == "false":
        finding["retested"] = "false"
    elif fault == "same":
        finding["retester"] = " sam "
    elif fault == "missing":
        finding["developer"] = ""
    assert quality.review_gaps(review, required, tests)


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
