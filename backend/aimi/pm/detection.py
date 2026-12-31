"""PM-F02 statistical evidence over chronological, epoch-isolated samples."""

from collections import defaultdict
from statistics import median

from .forecasting import crossed


def deviation(sample):
    low, high = sample["low"], sample["high"]
    value = sample["value"]
    return max(0.0, low - value, value - high) / (high - low)


def _window(channel):
    samples = channel["samples"]
    if channel["freshness"] != "current" or not samples:
        return None
    latest = samples[-1]
    breach = crossed(latest)
    if latest["context"].get("state") != "steady":
        if not breach:
            return None
        samples = [latest]
    recent = samples[-5:]
    distances = [deviation(s) for s in recent]
    # Persistence may still hold at the first in-band reading after a run.
    onset = latest["observed_at"]
    for sample in reversed(samples[:-1] if distances[-1] == 0 else samples):
        if not deviation(sample):
            break
        onset = sample["observed_at"]
    outside = sum(d > 0 for d in distances) if len(recent) == 5 else 0
    return {
        "count": outside,
        "median": median(distances),
        "clear": len(recent) == 5 and outside == 0,
        "breach": breach,
        "onset": onset,
        "latest": latest,
        "signal_id": channel["signal_id"],
        "times": tuple(s["observed_at"] for s in recent),
    }


def detect(channels, *, observed_only=False):
    """Return confirmed groups and groups with five healthy samples on every channel."""
    by_group = defaultdict(list)
    clear = set()
    evidence = []
    for channel in channels:
        by_group[channel["issue_group"]].append(_window(channel))
    for group, windows in sorted(by_group.items()):
        if all(w and w["clear"] for w in windows):
            clear.add(group)
        eligible = [
            w for w in windows if w and (w["breach"] or (not observed_only and w["count"] >= 3))
        ]
        affected = [
            w
            for w in eligible
            if w["breach"]
            or w["count"] >= 4
            or any(
                other is not w and other["count"] >= 3 and other["times"] == w["times"]
                for other in eligible
            )
        ]
        if not affected:
            continue
        driver = max(affected, key=lambda w: (w["breach"], w["median"], w["signal_id"]))
        distance = max(w["median"] for w in affected)
        critical = driver["breach"] or distance >= 0.5
        evidence.append(
            {
                "issue_group": group,
                "severity": "critical" if critical else "watch",
                "method": "formula",
                "signal_ids": sorted(w["signal_id"] for w in affected),
                "observed_at": driver["latest"]["observed_at"],
                "change_began_at": min(w["onset"] for w in affected),
                "deviation": distance,
                "operating_condition_id": driver["latest"]["operating_condition_id"],
            }
        )
    return evidence, clear
