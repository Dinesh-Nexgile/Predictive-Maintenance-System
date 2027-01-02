"""Work decisions for the live simulation. Model assessments remain sensor-only."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from aimi.core.wire import Input

LiveStage = Literal[
    "review", "watching", "recheck", "assigned", "working", "verifying", "follow_up", "ready", "released"
]
REVIEW_STATES = {"Warning", "Review", "Limit"}
REVIEW_STAGES = {"review", "watching", "recheck", "follow_up"}
VERIFICATION_SAMPLES = 72
FRESH_CHECK_HOURS = 4


class LiveAssignment(Input):
    task: Literal["inspection", "repair"]
    priority: Literal["routine", "high", "urgent"]
    due_in: int = Field(ge=1, le=168)


class LiveReport(Input):
    finding: Literal["confirmed", "different", "no_fault", "inconclusive"]
    notes: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=800)]
    repaired: bool
    check: Literal["passed", "failed", "pending"]


class LiveInspection(Input):
    condition: Literal["Healthy", "Warning", "Review", "Limit", "Watch", "Learning"]
    signal: str
    unit: str
    value: float | None
    observed_at: int | None
    assessed_at: int | None
    fresh: bool
    outside: int | None
    other_channels: list[str]
    suspected_fault: str | None


class LiveCase(Input):
    stage: LiveStage
    inspection: LiveInspection
    assignment: LiveAssignment | None = None
    due_at: int | None = None
    report: LiveReport | None = None
    decision: str = ""


def inspection(unit):
    evidence = unit.evidence
    index = unit.primary()
    observed = next((row for row in reversed(unit.history) if row[2][index] is not None), None)
    signal = unit.signals[index]
    fresh = observed is not None and unit.clock - observed[0] <= FRESH_CHECK_HOURS
    return LiveInspection(
        condition=unit.status,
        signal=signal["name"],
        unit=signal["unit"],
        value=observed[2][index] if observed else None,
        observed_at=observed[0] if observed else None,
        assessed_at=evidence["hour"] if evidence else None,
        fresh=fresh,
        outside=evidence["recent"][index]["outside"] if evidence else None,
        other_channels=[
            s["name"] for i, s in enumerate(unit.signals)
            if observed and i != index and not s["low"] <= observed[2][i] <= s["high"]
        ],
        suspected_fault=evidence["mode"] if evidence and fresh and unit.status == "Warning" else None,
    )


def report_hold(report, stopped):
    if report.check != "passed":
        return "A technician check must pass before the unit starts a verification run."
    if report.finding == "inconclusive":
        return "The technician could not confirm the condition. Review the findings and arrange follow-up."
    if not report.repaired and (stopped or report.finding in ("confirmed", "different")):
        return "The unit reached its limit or a fault was found. Review the repair before starting verification."
    return None


def recovery_supported(unit):
    if unit.status != "Healthy" or len(unit.window) < VERIFICATION_SAMPLES:
        return False
    return all(
        signal["low"] <= row[i + 1] <= signal["high"]
        for row in list(unit.window)[-5:]
        for i, signal in enumerate(unit.signals)
    )
