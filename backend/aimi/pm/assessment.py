"""Pure PM-F01 condition rules. All time arguments are synthetic milliseconds."""

from dataclasses import dataclass
from typing import Literal

RANK = {"healthy": 0, "watch": 1, "critical": 2}


@dataclass(frozen=True)
class WarningEvidence:
    component_id: str
    epoch: int
    observed_at: int
    method: Literal["statistical", "model"]
    condition: Literal["watch", "critical"]
    deviation: float


@dataclass(frozen=True)
class Signal:
    required: bool
    freshness: str
    condition: str | None


@dataclass(frozen=True)
class Component:
    id: str
    required: bool
    condition: str
    incomplete: bool
    deviation: float


def limit_minutes(rules, signal_type, asset_class):
    for key in ((signal_type, asset_class), (signal_type, None), (None, asset_class)):
        if key in rules:
            return rules[key]
    return 120


def freshness(now, observed_at, limit, eligible):
    if observed_at is None:
        return "missing"
    if now - observed_at > limit * 60_000:
        return "stale"
    return "current" if eligible else "unsupported"


def component_condition(signals, last_known, warnings=()):
    valid = [s.condition for s in signals if s.freshness == "current" and s.condition in RANK]
    valid.extend(w.condition for w in warnings)
    incomplete = any(
        s.required and (s.freshness != "current" or s.condition not in RANK) for s in signals
    )
    worst = max(valid, key=RANK.get, default=None)
    if (
        incomplete
        and last_known in ("watch", "critical")
        and RANK[last_known] > RANK.get(worst, -1)
    ):
        return last_known, "last_known", True
    if worst in ("watch", "critical"):
        return worst, "current", incomplete
    if incomplete or worst is None:
        return "unassessed", "current", True
    return "healthy", "current", False


def asset_condition(components):
    incomplete = any(c.required and (c.incomplete or c.condition not in RANK) for c in components)
    valid = [c for c in components if c.condition in RANK]
    if valid:
        driver = min(valid, key=lambda c: (-RANK[c.condition], -c.deviation, c.id))
        if driver.condition != "healthy" or not incomplete:
            return driver.condition, incomplete, driver.id
    return "unassessed", True, None


def classify(value, band):
    """Thresholds are immediate. Persistent deviations arrive via WarningEvidence."""
    if not band:
        return None, 0.0
    low, high, threshold, direction = band
    deviation = max(0.0, low - value, value - high) / (high - low)
    breach = threshold is not None and (
        value >= threshold if direction == "above" else value <= threshold
    )
    return ("critical" if breach else "healthy"), deviation
