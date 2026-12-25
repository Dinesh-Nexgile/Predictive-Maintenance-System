"""Feed-only hourly physics. No database, model decisions or wall-clock inputs.

The manifest, signed-in command history and sample time suffice to regenerate
a slice. UUIDs address the receiver's rows but never enter the noise stream.
"""

import hashlib
import json
import math
from pathlib import Path

HOUR = 3_600_000
DAY = 24 * HOUR
SCRIPTS = Path(__file__).resolve().parents[3] / "fixtures/scenarios"
CODES = {f"S{n:02d}" for n in range(1, 15)}
DAYS = (7, 14, 30, 60, 90)
SERVICE_END = {"inspection", "corrective", "replacement"}


def _file(fixture):
    return SCRIPTS / ("june.json" if fixture == "june" else "healthy.json")


def script_digest(fixture: str) -> str:
    # No timing data needs to be parsed by a caller that only verifies the file.
    return hashlib.sha256(_file(fixture).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _component(manifest, uid):
    component = next((c for c in manifest["components"] if c["component_id"] == uid), None)
    if component is None:
        raise ValueError("Unknown component.")
    return component


def _secondary(manifest, component):
    for other in manifest["components"]:
        if other["component_id"] != component["component_id"] and any(
            s["code"] == "P" and s["direction"] == "below" for s in other["signals"]
        ):
            return other
    raise ValueError("S09 needs a second component with a falling pressure limit.")


def validate_scenario(manifest: dict, scenario: dict) -> dict:
    """Normalize only supported variants and channels from the frozen profile."""
    component = _component(manifest, scenario.get("component_id"))
    code = scenario.get("code")
    if (
        scenario.get("profile_id") != component["profile_id"]
        or not isinstance(code, str)
        or code not in CODES
    ):
        raise ValueError("Unknown scenario or mismatched profile.")
    days = scenario.get("days", 14)
    severity = scenario.get("severity", 1)
    if (
        type(days) is not int
        or days not in DAYS
        or type(severity) not in (int, float)
        or not 0.25 <= severity <= 2
    ):
        raise ValueError("Choose an approved duration and severity.")
    if type(component["hours_per_day"]) is not int or not 0 < component["hours_per_day"] <= 24:
        raise ValueError("Planned usage must be positive.")
    if type(scenario.get("start_at")) is not int:
        raise ValueError("Use an integer UTC sample boundary.")
    if scenario.get("stop_at") is not None and type(scenario["stop_at"]) is not int:
        raise ValueError("Use integer UTC milliseconds for stop time.")
    variant = scenario.get("variant", "default")
    if variant != "default" and not (code == "S05" and variant == "directional"):
        raise ValueError("Unsupported variant.")
    state = scenario.get("state", "running")
    if state not in ("ready", "running", "paused", "stopped", "done"):
        raise ValueError("Unknown scenario state.")
    signals = {s["code"]: s for s in component["signals"]}
    codes = {s["component_signal_id"]: s["code"] for s in signals.values()}
    channels = scenario.get("channels", [])
    if not isinstance(channels, list) or not all(isinstance(key, str) for key in channels):
        raise ValueError("Use a list of channel codes.")
    channels = [codes.get(key, key) for key in channels]
    if not set(channels) <= signals.keys() or len(set(channels)) != len(channels):
        raise ValueError("Invalid or duplicated channel.")
    if code in ("S02", "S09"):
        if (
            component["code"] not in ("L01", "M01")
            or channels not in ([], ["V"], ["V", "T"])
            or (component["code"] == "M01" and "T" in channels)
        ):
            raise ValueError("Bearing wear requires L01 or M01.")
        channels = ["V", "T"] if component["code"] == "L01" else ["V"]
        if code == "S09":
            _secondary(manifest, component)
    elif code in ("S03", "S04", "S05"):
        if variant == "directional":
            if len(channels) != 1 or signals[channels[0]]["slot"] not in ("primary", "alternate"):
                raise ValueError("Select one primary or alternate driver.")
        else:
            driver = {"S03": "T", "S04": "P", "S05": "V"}[code]
            if (
                driver not in signals
                or channels not in ([], [driver])
                or (code == "S04" and signals[driver]["direction"] != "below")
            ):
                raise ValueError("Driver is incompatible with this channel.")
            channels = [driver]
    elif code in ("S06", "S07", "S08"):
        channels = channels or [next(iter(signals))]
        if len(channels) != 1 or not signals[channels[0]]["required"]:
            raise ValueError("Select exactly one required channel.")
    else:
        channels = channels or list(signals)
    return {
        **scenario,
        "days": days,
        "severity": severity,
        "channels": channels,
        "variant": variant,
        "state": state,
    }


def writer_keys(manifest: dict, scenario: dict) -> set[tuple[str, str]]:
    item = validate_scenario(manifest, scenario)
    if item["code"] in ("S10", "S11", "S12", "S13"):
        # Job scripts are commands. An inspection or a deferral cannot
        # supersede a deterioration writer or mask the next observation.
        return set()
    keys = {(item["component_id"], ch) for ch in item["channels"]}
    if item["code"] == "S09":
        keys.add(
            (_secondary(manifest, _component(manifest, item["component_id"]))["component_id"], "P")
        )
    return keys


def _writers(manifest, scenarios, defaults):
    result = {}
    closed = {"done", "stopped"}
    for raw in scenarios:
        item = validate_scenario(manifest, raw)
        if item["state"] == "ready" or (
            item.get("stop_at") is not None and item["stop_at"] <= item["start_at"]
        ):
            continue
        for key in writer_keys(manifest, item):
            entries = result.setdefault(key, [])
            if item["state"] not in closed and any(e["state"] not in closed for e in entries):
                raise ValueError("Overlapping scenario writers.")
            if item["code"] == "S09":
                entries.append({**item, "code": "S02" if key[0] == item["component_id"] else "S04"})
            else:
                entries.append(item)
    if defaults:
        fixture = manifest["fixture"]
        raw = _file(fixture).read_bytes().replace(b"\r\n", b"\n")
        if (
            manifest.get("script_digest")
            and manifest["script_digest"] != hashlib.sha256(raw).hexdigest()
        ):
            raise ValueError("Feed script has changed.")
        by_key = {c["key"]: c for c in manifest["components"]}
        for recipe in json.loads(raw)["writers"]:
            component = by_key.get(recipe["key"])
            if component is None:
                continue
            item = validate_scenario(
                manifest,
                {
                    **recipe,
                    "start_at": manifest["start_at"] + recipe["offset_hours"] * HOUR,
                    "component_id": component["component_id"],
                    "profile_id": component["profile_id"],
                },
            )
            for channel in item["channels"]:
                key = (item["component_id"], channel)
                entries = result.setdefault(key, [])
                if not any(
                    e["code"] != "S06" and e["start_at"] <= item["start_at"] for e in entries
                ):
                    entries.append(item)
    for entries in result.values():
        entries.sort(key=lambda e: (e["start_at"], e["state"] not in closed), reverse=True)
    return result


def _operating(origin, at, hours):
    days, offset = divmod(at - origin, DAY)
    return days * hours + min(hours, offset / HOUR)


def _usage(origin, start, end, hours, outages):
    if end <= start:
        return 0.0
    total = _operating(origin, end, hours) - _operating(origin, start, hours)
    for left, right in outages:
        lo, hi = max(start, left), min(end, right)
        if lo < hi:
            total -= _operating(origin, hi, hours) - _operating(origin, lo, hours)
    return max(0.0, total)


def service_timeline(manifest, events, start, end):
    """Merge work on each asset, keeping service epochs specific to each component."""
    outages = {}
    epochs = {}
    statuses = []
    changes = {}
    pending = set()
    for event in events:
        kind = event["kind"]
        at = event["effective_at"]
        if kind not in SERVICE_END | {"start"} or at >= end:
            continue
        cid = event["component_id"]
        asset = _component(manifest, cid)["asset_id"]
        key = (at, asset)
        if event.get("unreported"):
            pending.add(key)
        changes[key] = changes.get(key, 0) + (1 if kind == "start" else -1)
        if kind in ("corrective", "replacement"):
            epochs.setdefault(cid, []).append(at)
    for times in epochs.values():
        times.sort()

    # Replay earlier events to recover open intervals on reconnect. Apply all
    # starts and completions at one instant before emitting one transition.
    active = {}
    for (at, asset), delta in sorted(changes.items()):
        before = active.get(asset, 0)
        after = active[asset] = max(0, before + delta)
        if bool(before) == bool(after):
            continue
        if after:
            outages.setdefault(asset, []).append([at, math.inf])
        else:
            outages[asset][-1][1] = at
        if at >= start or (at, asset) in pending:
            statuses.append(
                {
                    "asset_id": asset,
                    "observed_at": at,
                    "status": "known_unavailable" if after else "known_available",
                    "note": "Recorded work started" if after else "Recorded return to service",
                }
            )
    return outages, epochs, statuses


def _noise(seed, key, channel, epoch, at):
    material = f"{seed}/{key}/{channel}/{epoch}/{at}".encode()
    number = int.from_bytes(hashlib.blake2s(material, digest_size=8).digest(), "big")
    return (number / (2**64 - 1) - 0.5) * 0.04


def _measure(signal, component, writer, baseline, noise, state, at, epoch_start, origin, outages):
    """Return a measured value or a gap, never a label or a fault parameter."""
    if not writer or at < writer["start_at"] or writer["start_at"] < epoch_start:
        return baseline + noise
    code = writer["code"]
    stop = writer.get("stop_at")
    if stop is None and writer["state"] in ("done", "stopped"):
        stop = writer["start_at"]
    if state == "stopped":
        return baseline + noise
    start = writer["start_at"]
    effective = min(at, stop) if stop is not None else at
    hours = component["hours_per_day"]
    elapsed = _usage(origin, start, effective, hours, outages)
    width = signal["high"] - signal["low"]
    limit = signal["threshold"]
    if code == "S07" and elapsed == 0 and (stop is None or at < stop):
        edge = signal["high"] if signal["direction"] == "above" else signal["low"]
        return (edge + limit) / 2
    if code == "S08":
        sign = 1 if signal["direction"] == "above" else -1
        return baseline + noise + sign * 0.5 * width * min(1, (elapsed + 1) / 24)
    if code == "S14" and state == "steady":
        # Ignore the first (startup) hour of every shift for the 19-sample branch.
        steady = _usage(origin + HOUR, start, effective, hours - 1, outages)
        if steady >= 19:
            return None
    if code not in ("S02", "S03", "S04", "S05"):
        # S10–13 only take effect through real commands represented by events.
        return baseline + noise
    progress = min(1.0, writer["severity"] * elapsed / (hours * writer["days"]))
    if code == "S02" and signal["code"] == "T":
        if progress <= 0.5:
            return baseline + noise
        return min(
            signal["high"], max(signal["low"], baseline + noise + 0.1 * width * (2 * progress - 1))
        )
    if progress == 1:
        return float(limit)
    return baseline + progress * (limit - baseline) + noise * (1 - progress)


def _writer_at(writers, at):
    # A stopped disconnect restores reporting of the underlying progression.
    # It must not substitute a new physical baseline for the masked samples.
    hidden = False
    for writer in writers:
        if writer["start_at"] > at:
            continue
        if writer["code"] != "S06":
            return writer, hidden
        if writer.get("stop_at") is not None:
            hidden = at < writer["stop_at"]
        else:
            hidden = writer["state"] not in ("done", "stopped")
    return None, hidden


def generate_slice(
    manifest: dict, start_at: int, end_at: int, scenarios=None, events=(), *, defaults=True
) -> dict:
    """Compute [start_at,end_at) from frozen inputs using start-of-hour samples."""
    origin = manifest["start_at"]
    if type(start_at) is not int or type(end_at) is not int or end_at < start_at:
        raise ValueError("Supply an ordered UTC millisecond interval.")
    active = _writers(manifest, scenarios or (), defaults)
    outages, epochs, statuses = service_timeline(manifest, events, start_at, end_at)
    for (cid, _), writers in active.items():
        for entry in writers:
            if entry["code"] == "S14":
                epochs[cid] = sorted(set(epochs.get(cid, ())) | {entry["start_at"]})
    readings = []
    gaps = []
    digest = hashlib.sha256()
    for at in range(start_at, end_at, HOUR):
        day, offset = divmod(at - origin, DAY)
        for comp in manifest["components"]:
            key = comp["key"]
            cid = comp["component_id"]
            hours = comp["hours_per_day"]
            periods = outages.get(comp["asset_id"], ())
            repairs = [t for t in epochs.get(cid, ()) if t <= at]
            epoch = 1 + len(repairs)
            epoch_start = repairs[-1] if repairs else origin - 60 * DAY
            if offset >= hours * HOUR or any(lo <= at < hi for lo, hi in periods):
                state = "stopped"
            elif offset < HOUR:
                state = "startup"
            else:
                state = "steady"
            load = "high" if bool(day % 2) != bool(comp.get("high_load")) else "low"
            environment = comp["environment"]
            condition = f"{environment}_{load if state == 'steady' else state}".upper()
            condition_id = manifest["conditions"][condition]
            usage = _usage(origin, epoch_start, at, hours, periods)
            context = {
                "state": state,
                "load": load,
                "environment": environment,
                "epoch": epoch,
                "ambient": round(27 + 5 * math.sin(math.tau * (offset / DAY - 0.3)), 3),
                "usage_increment": _usage(origin, at, min(at + HOUR, end_at), hours, periods),
            }
            for signal in comp["signals"]:
                code = signal["code"]
                low, high = signal["low"], signal["high"]
                width = high - low
                baseline = (
                    high if state == "startup" else low + width * (0.75 if load == "high" else 0.25)
                )
                noise = width * _noise(manifest["seed"], key, code, epoch, at)
                writers = active.get((cid, code), ())
                writer, hidden = _writer_at(writers, at) if writers else (None, False)
                value = _measure(
                    signal, comp, writer, baseline, noise, state, at, epoch_start, origin, periods
                )
                if hidden:
                    value = None
                slot = {"component_signal_id": signal["component_signal_id"], "observed_at": at}
                if value is None:
                    gaps.append(slot)
                else:
                    readings.append(
                        {
                            **slot,
                            "value": value,
                            "unit": signal["unit"],
                            "usage_reading": usage,
                            "context": context,
                            "operating_condition_id": condition_id,
                        }
                    )
                digest.update(f"{at}|{key}|{code}|{epoch}|{condition}|{usage}|{value}\n".encode())
    return {
        "readings": readings,
        "gaps": gaps,
        "statuses": statuses,
        "expected": len(readings) + len(gaps),
        "digest": digest.hexdigest(),
    }
