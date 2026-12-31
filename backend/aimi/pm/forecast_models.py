"""Planner-facing forecasts, frozen evidence and operational-plan input."""

from typing import Literal

from pydantic import Field

from aimi.core.wire import Input, LocalDate, Output, Page

from .demo_mode import DemoMode


class UsagePlan(Input):
    from_date: LocalDate
    to_date: LocalDate
    daily_usage: float = Field(ge=0, le=24)
    is_reliable: bool


class UsageView(UsagePlan, Output):
    id: str
    asset_id: str
    version: int


class AnomalyEvent(Input):
    id: str
    occurred_at: str
    change: str
    severity: str
    deviation: float
    method: str
    signal_ids: list[str]
    epoch: int
    model_result_id: str


class AnomalyView(Output):
    id: str
    asset_id: str
    component_id: str
    issue_group: str
    status: str
    severity: str
    change_began_at: str
    detected_at: str
    deviation: float
    method: str
    model_result_id: str
    signal_ids: list[str]
    history: list[AnomalyEvent]


class ForecastView(Output):
    id: str
    component_id: str
    version_no: int
    issued_at: str
    revised_at: str
    status: Literal["available", "unavailable"]
    unavailable_reason: str | None
    next_review_action: str | None
    threshold_id: str | None
    threshold: float | None
    threshold_version: int | None
    direction: str | None
    lead_time_days: int | None
    signal_id: str | None
    unit: str | None
    issued_usage: float | None
    consumed_usage: float | None
    remaining_early: float | None
    remaining_expected: float | None
    remaining_late: float | None
    early_date: str | None
    expected_date: str | None
    late_date: str | None
    early_reason: str | None
    expected_reason: str | None
    late_reason: str | None
    conservative_finish_at: str | None
    act_by_date: str | None
    first_overdue_act_by_date: str | None
    overdue: bool
    observed_limit: bool
    timing_review: bool
    unconfirmed: bool
    formula_early: float | None
    formula_early_date: str | None
    formula_act_by_date: str | None
    is_incomplete: bool
    uncertainty: str
    q: float | None = None
    assumptions: str
    change_cause: str
    method: str
    model_result_id: str
    epoch: int
    revision: int | None
    evidence_ids: list[int]
    evidence_from: str | None
    evidence_to: str | None
    demo_mode: DemoMode | None = None
    demo_mode_version: int | None = None


class ForecastPage(Page[ForecastView]):
    component_id: str
    anomaly_ids: list[str]
    plans: list[UsageView]
    timezone: str
