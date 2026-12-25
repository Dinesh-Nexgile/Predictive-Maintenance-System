"""Independent PM-F03 directional estimates. No classifier state is used here."""

import math
from dataclasses import dataclass
from statistics import median

Triple = tuple[float, float, float]
ZERO = (0.0, 0.0, 0.0)


@dataclass(frozen=True)
class Estimate:
    hours: Triple | None = None
    level: float | None = None
    slopes: Triple | None = None
    reason: str | None = None
    observed_limit: bool = False


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def valid(hours):
    return (
        isinstance(hours, (list, tuple))
        and len(hours) == 3
        and all(finite(x) for x in hours)
        and 0 <= hours[0] <= hours[1] <= hours[2]
    )


def bounds(level, threshold, direction, slopes, epsilon=1e-6) -> Triple | None:
    if (
        direction not in ("above", "below")
        or len(slopes) != 3
        or not all(finite(x) for x in (level, threshold, epsilon, *slopes))
        or epsilon < 0
    ):
        return None
    sign = 1 if direction == "above" else -1
    gap = sign * (threshold - level)
    if gap <= 0:
        return ZERO
    slow, mid, fast = sorted(sign * s for s in slopes)
    if slow <= epsilon:
        return None
    hours = (gap / fast, gap / mid, gap / slow)
    return hours if valid(hours) else None


def crossed(sample):
    direction = sample.get("direction")
    value = sample.get("value")
    limit = sample.get("threshold")
    return (
        finite(limit)
        and finite(value)
        and ((direction == "above" and value >= limit) or (direction == "below" and value <= limit))
    )


@dataclass(frozen=True)
class Trend:
    values: list[float]
    usage: list[float]
    threshold: float
    direction: str
    epsilon: float


def inputs(samples, epsilon=1e-6, *, fresh=True) -> Estimate | Trend:
    """Samples use raw measured values. A shifted band also shifts its limit."""
    if not fresh or not samples:
        return Estimate(reason="No current comparable observation")
    latest = samples[-1]
    if crossed(latest):
        return Estimate(ZERO, latest["value"], None, "observed_limit", True)
    direction = latest.get("direction")
    if direction not in ("above", "below") or not finite(latest.get("threshold")):
        return Estimate(reason="No compatible maintenance limit")
    if latest["context"].get("state") != "steady":
        return Estimate(reason="Await current steady operation")
    epoch = latest["context"].get("epoch", 1)
    recent = [
        s
        for s in samples
        if s["context"].get("state") == "steady" and s["context"].get("epoch", 1) == epoch
    ][-72:]
    if len(recent) < 20:
        return Estimate(reason="Fewer than 20 comparable usage points")
    usage = []
    values = []
    for sample in recent:
        x = sample.get("usage")
        if (
            sample.get("direction") != direction
            or sample.get("unit") != latest.get("unit")
            or not all(
                finite(n)
                for n in (x, sample["value"], sample.get("offset", 0), sample.get("threshold"))
            )
        ):
            return Estimate(reason="Missing or incompatible trend inputs")
        if x < 0 or (usage and x <= usage[-1]):
            return Estimate(reason="Usage must increase strictly")
        usage.append(x)
        values.append(sample["value"] - sample.get("offset", 0))
    return Trend(values, usage, latest["threshold"] - latest.get("offset", 0), direction, epsilon)


def _result(trend, slopes):
    raw = tuple(float(n) for n in slopes)
    if not all(finite(n) for n in raw):
        return Estimate(reason="Nonfinite trend")
    level = median(trend.values[-5:])
    hours = bounds(level, trend.threshold, trend.direction, raw, trend.epsilon)
    return Estimate(
        hours,
        level,
        raw,
        None if hours else "Trend is flat, uncertain or moving away from the limit",
    )


def estimate(samples, epsilon=1e-6, *, fresh=True):
    trend = inputs(samples, epsilon, fresh=fresh)
    if isinstance(trend, Estimate):
        return trend
    from scipy.stats import theilslopes

    fit = theilslopes(trend.values, trend.usage, alpha=0.80)
    return _result(trend, (fit.low_slope, fit.slope, fit.high_slope))


def fit_many(candidates):
    """Vectorize equal-length fits over a batch, with an independent x-axis for each signal."""
    results = list(candidates)
    widths = {}
    for i, candidate in enumerate(results):
        if isinstance(candidate, Trend):
            widths.setdefault(len(candidate.values), []).append(i)
    for indices in widths.values():
        from scipy.stats import theilslopes

        for start in range(0, len(indices), 64):
            keys = indices[start : start + 64]
            fit = theilslopes(
                [results[i].values for i in keys],
                [results[i].usage for i in keys],
                alpha=0.80,
                axis=-1,
            )
            for i, low, mid, high in zip(
                keys, fit.low_slope, fit.slope, fit.high_slope, strict=True
            ):
                results[i] = _result(results[i], (low, mid, high))
    return iter(results)


def choose(candidates):
    """Return the winning candidate intact. A raw crossing precedes a zero estimate."""
    return min(
        (item for item in candidates if valid(item["hours"])),
        key=lambda item: (not item.get("observed_limit"), item["hours"][0], item["signal_id"]),
        default=None,
    )
