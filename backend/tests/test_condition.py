"""PM-F01.A2 precedence, freshness and deterministic calculation properties."""

from aimi.pm.assessment import (
    Component,
    Signal,
    WarningEvidence,
    asset_condition,
    classify,
    component_condition,
    freshness,
    limit_minutes,
)
from hypothesis import given
from hypothesis import strategies as st


def test_specificity_and_cutoff():
    rules = {("v", "land"): 120, ("v", None): 60, (None, "land"): 30}
    assert limit_minutes(rules, "v", "land") == 120
    assert limit_minutes(rules, "v", "air") == 60
    assert limit_minutes(rules, "p", "land") == 30
    assert limit_minutes(rules, "p", "air") == 120
    assert freshness(7200000, 0, 120, True) == "current"
    assert freshness(7200001, 0, 120, True) == "stale"
    assert freshness(0, None, 120, True) == "missing"
    assert freshness(0, 0, 120, False) == "unsupported"
    assert classify(10, None) == (None, 0)
    assert classify(10, (9, 11, None, None)) == ("healthy", 0)
    assert classify(7, (1, 3, 7, "above")) == ("critical", 2)
    assert classify(120, (180, 220, 120, "below")) == ("critical", 1.5)


def test_pm_f01_a2():
    gap = Signal(True, "missing", None)
    healthy = Signal(True, "current", "healthy")
    critical = Signal(True, "current", "critical")
    watch = Signal(True, "current", "watch")
    assert component_condition([critical, gap], None) == ("critical", "current", True)
    assert component_condition([healthy, gap], "healthy") == ("unassessed", "current", True)
    assert component_condition([], None) == ("unassessed", "current", True)
    assert component_condition([healthy], "watch") == ("healthy", "current", False)
    assert component_condition([watch, gap], "critical") == ("critical", "last_known", True)
    assert component_condition([critical, gap], "watch") == ("critical", "current", True)
    assert component_condition(
        [healthy], None, [WarningEvidence("a", 1, 0, "model", "watch", 0.1)]
    ) == ("watch", "current", False)
    missing = Component("x", True, "unassessed", True, 0)
    assert asset_condition([Component("a", True, "healthy", False, 0), missing]) == (
        "unassessed",
        True,
        None,
    )
    assert asset_condition([Component("a", True, "critical", False, 1), missing]) == (
        "critical",
        True,
        "a",
    )
    assert asset_condition([]) == ("unassessed", True, None)


@given(
    st.permutations(
        [
            Component("n", True, "healthy", False, 50),
            Component("z", True, "critical", False, 2),
            Component("a", True, "critical", False, 2),
            Component("b", False, "critical", False, 1),
            Component("w", True, "watch", False, 5),
        ]
    )
)
def test_driver_permutation_independence(components):
    assert asset_condition(components) == ("critical", False, "a")


@given(st.integers(min_value=1, max_value=1440), st.integers(min_value=-1000, max_value=1000))
def test_freshness_boundary(limit, delta):
    assert freshness(123 + limit * 60_000 + delta, 123, limit, True) == (
        "stale" if delta > 0 else "current"
    )
