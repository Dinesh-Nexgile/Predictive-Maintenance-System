"""Independent statistical forecasts at the same checkpoints as the candidate."""

import numpy as np
from scipy.stats import theilslopes

from aimi.pm.forecasting import bounds, choose

from . import data


def formula(history, indices, profile):
    """Batched SciPy 80% fits using PM's exact units, bounds and driver choice."""
    signals = data.PROFILES[profile]["signals"]
    results = []
    for base in range(0, len(indices), 96):
        chunk = indices[base : base + 96]
        windows = chunk[:, None] + np.arange(-71, 1)
        x = history["usage"][windows]
        if np.any(np.diff(x) <= 0) or not history["valid"][windows].all():
            raise ValueError("invalid comparison window")
        y = (history["raw"][windows] - history["offset"][windows]).transpose(0, 2, 1)
        fit = theilslopes(y, np.broadcast_to(x[:, None, :], y.shape), alpha=0.80, axis=-1)
        slopes = np.stack([fit.low_slope, fit.slope, fit.high_slope], axis=2)
        thresholds = history["limits"] - history["offset"][chunk]
        levels = np.median(y[:, :, -5:], axis=2)
        for values, limits, rates in zip(
            levels.tolist(), thresholds.tolist(), slopes.tolist(), strict=True
        ):
            candidates = [
                {
                    "signal_id": signal["code"],
                    "hours": bounds(values[i], limits[i], signal["direction"], rates[i]),
                }
                for i, signal in enumerate(signals)
            ]
            selected = choose(candidates)
            results.append(selected["hours"] if selected else None)
    return results
