"""Calendar display bounds and actual conservative shift crossings are different quantities."""

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from aimi.core.clock import EPOCH

DAY = timedelta(days=1)
HOUR = 3_600_000


@dataclass(frozen=True)
class Boundary:
    day: str | None = None
    instant: int | None = None
    reason: str | None = None


def local(at, zone):
    return (EPOCH + timedelta(milliseconds=at)).astimezone(ZoneInfo(zone))


def _start(day, zone):
    dt = datetime.combine(day, time(6), ZoneInfo(zone)).astimezone(UTC)
    return (dt - EPOCH) // timedelta(milliseconds=1)


def crossing(issued, hours, plans, zone, rounding):
    """A full shift consumes one planned day. Keep intrashift time for finish checks."""
    when = local(issued, zone)
    day = when.date()
    if hours == 0:
        return Boundary(day.isoformat(), issued)
    remaining = hours * HOUR
    # Long shifts may include the preceding working day's overnight remainder.
    if when.hour < 6 and day > date.min:
        day -= DAY
    used = False
    for plan in plans:
        start_day = date.fromisoformat(plan["from_date"])
        end_day = date.fromisoformat(plan["to_date"])
        if end_day < day:
            continue
        if start_day > day:
            if start_day > when.date() or used:
                return Boundary(reason="Usage plan gap")
            day = start_day
        if not plan["is_reliable"]:
            return Boundary(reason="Unreliable usage plan")
        duration = plan["daily_usage"] * HOUR
        if duration:
            elapsed = min(duration, max(0, issued - _start(day, zone)))
            capacity = ((end_day - day).days + 1) * duration - elapsed
            used = used or capacity > 0
            if remaining <= capacity:
                # Each uninterrupted plan is a sequence of equal shifts. Skip
                # completed shifts in one step and interpolate only the last.
                amount = remaining + elapsed
                whole = max(0, math.ceil(amount / duration) - 1)
                day += whole * DAY
                within = amount - whole * duration
                fraction = within / duration
                offset = {
                    "early": math.floor,
                    "expected": lambda x: math.floor(x + 0.5),
                    "late": math.ceil,
                }[rounding](fraction)
                if offset and day == date.max:
                    return Boundary(reason="Crossing outside calendar")
                return Boundary(
                    (day + offset * DAY).isoformat(), _start(day, zone) + math.floor(within)
                )
            remaining -= capacity
        if end_day == date.max:
            break
        day = end_day + DAY
    return Boundary(reason="Usage plan exhausted" if used else "No reliable operating hours")


def schedule(issued, hours, plans, zone, lead):
    names = ("early", "expected", "late")
    values = (
        [crossing(issued, h, plans, zone, name) for name, h in zip(names, hours, strict=True)]
        if hours
        else [Boundary(reason="No hours estimate")] * 3
    )
    result = {}
    for name, value in zip(names, values, strict=True):
        result[name + "_date"] = value.day
        result[name + "_reason"] = value.reason
    early = values[0]
    act_by = None
    if early.day and lead is not None:
        day = date.fromisoformat(early.day)
        act_by = (day - timedelta(days=min(lead, day.toordinal() - 1))).isoformat()
    result.update(act_by_date=act_by, finish_at=early.instant)
    return result


def timing(start, finish, prepared, zone, act_by, finish_at):
    """Consumers must request a timing exception for any returned blocker."""
    if not act_by or finish_at is None or prepared is None:
        return "Timing unconfirmed"
    if prepared > start:
        return "Preparation incomplete"
    if local(start, zone).date().isoformat() > act_by:
        return "Start after act-by"
    if finish > finish_at:
        return "Finish after conservative crossing"
    return None
