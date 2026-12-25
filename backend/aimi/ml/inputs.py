"""Bind a verified catalogue revision to the same feature builder as offline training."""

from .features import SCHEMA, VERSION, build

__all__ = ["SCHEMA", "VERSION", "build", "from_channels"]


def from_channels(profile, packet):
    if profile["code"] != packet["profile"] or profile["revision"] != packet["revision"]:
        raise ValueError("incompatible profile")
    rows = []
    signals = []
    for channel, template in zip(packet["channels"], profile["signals"], strict=True):
        if template["code"] != channel["code"] or template["unit"] != channel["unit"]:
            raise ValueError("incompatible profile")
        # Filter both clocks and the service boundary before choosing a reference or
        # limiting the window. Replayed duplicates must not evict comparable samples.
        visible = [
            s
            for s in channel["samples"]
            if s["observed_at"] <= packet["cutoff"]
            and s["received_at"] <= packet["cutoff"]
            and s["context"].get("epoch") == packet["epoch"]
            and s.get("revision", packet["revision"]) == packet["revision"]
            and s["context"].get("state") == "steady"
        ]
        times = sorted({s["observed_at"] for s in visible})
        if len(times) < 72:
            raise ValueError("insufficient comparable observations")
        latest = max(visible, key=lambda s: s["observed_at"])
        context = latest["context"]
        altitude = context.get("environment") == "high_altitude"
        if altitude and profile["code"] != "L03":
            raise ValueError("unsupported context")
        # Statistical profiles already narrow the band for load. The common
        # feature builder needs the full site-specific band before doing so.
        offset = 2 if altitude else 0
        signal = {
            **template,
            "component_signal_id": channel["signal_id"],
            **{k: template[k] + offset for k in ("low", "high", "threshold")},
        }
        signals.append(signal)
        for s in visible:
            if s["observed_at"] < times[-72]:
                continue
            if (
                s["context"].get("environment") != context.get("environment")
                or s["direction"] != signal["direction"]
                or s["threshold"] != signal["threshold"]
            ):
                raise ValueError("incompatible profile")
            rows.append(
                {**s, "component_signal_id": channel["signal_id"], "usage_reading": s["usage"]}
            )
    window = build(
        rows, signals, cutoff=packet["cutoff"], epoch=packet["epoch"], revision=packet["revision"]
    )
    return signals, window
