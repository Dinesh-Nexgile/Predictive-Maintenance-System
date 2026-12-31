"""Public maintenance contracts. Dates are local, instants are UTC on the wire."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from aimi.core.wire import Input, Instant, LocalDate, Output

Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
State = Literal["open", "acknowledged", "planned", "closed"]
Level = Literal["urgent", "high", "medium", "low"]
Outcome = Literal["resolved", "awaiting_evidence", "follow_up_required"]
Work = Literal["corrective", "inspection"]
JobStatus = Literal["planned", "in_progress", "completed"]
SubsystemStatus = Literal["available", "unavailable", "unknown"]
RepairReviewStatus = Literal["ready_to_close", "awaiting_verification", "follow_up"]


class AssignAlert(Input):
    state: Literal["acknowledged"] | None = None
    owner_user_id: Identifier | None = None
    next_action: Text | None = None
    review_date: LocalDate | None = None


class ConfirmRepair(Input):
    job_id: Identifier
    completion_id: Identifier


class CloseAlert(Input):
    reason: Literal["confirmed_resolution", "expected_behaviour", "duplicate", "other"]
    note: Text | None = None
    duplicate_of_id: Identifier | None = None


class Staff(Input):
    id: str
    name: str


class Option(Input):
    id: str
    name: str
    duration_min: int
    interruption_min: int
    implications: str
    parts: dict
    skills: dict
    action_kind: Work


class Recommendation(Input):
    id: str
    version_no: int
    alert_id: str
    failure_mode_id: str | None
    action_option_id: str
    timing_reason: str
    suspected_condition: str
    confirmation_check: str
    provisional: bool
    evidence_gaps: list[str]
    options: list[Option]
    what_changed: dict
    decision_id: str | None
    created_at: str


class Approve(Input):
    owner_user_id: Identifier
    action_option_id: Identifier
    reason: str | None = Field(default=None, max_length=2000)


class Approved(Output):
    job_id: str
    code: str
    decision_id: str


class Alert(Output):
    id: str
    asset_id: str
    tag: str
    group: str
    asset_group_id: str
    component_id: str
    component_name: str
    owner_user_id: str | None
    owner_name: str | None
    urgency: Level
    urgency_score: int
    urgency_reasons: dict
    flags: list[str]
    review_date: str | None
    act_by_date: str | None
    first_overdue_act_by_date: str | None
    next_action: str | None
    first_identified_at: str
    visible_at: str
    state: State
    issue_group: str | None
    severity: str | None
    method: str | None
    forecast_id: str | None
    anomaly_id: str | None
    local_record_id: str | None
    previous_alert_id: str | None
    duplicate_of_id: str | None
    closure_reason: str | None
    closure_note: str | None
    closed_at: str | None
    version: int


class RankedAlert(Alert):
    repair_status: RepairReviewStatus | None = None


class RepairReview(Output):
    job_id: str
    completion_id: str
    status: RepairReviewStatus
    explanation: str


class AlertDetail(Alert):
    owners: list[Staff]
    jobs: list[dict]
    history: list[dict]
    recommendations: list[Recommendation]
    repair_review: RepairReview | None = None


class StatusCommand(Input):
    status: SubsystemStatus
    observed_at: Instant
    check_id: Identifier
    reason: Text
    supersedes_id: Identifier | None = None


class Subsystem(Output):
    component_id: str
    asset_id: str
    event_id: str | None
    observed_at: str | None
    received_at: str | None
    check_id: str | None
    status: SubsystemStatus
    recorded_status: SubsystemStatus | None
    reason: str | None
    actor_id: str | None
    parent_status: str
    age_hours: float | None
    supersedes_id: str | None
    freshness: Literal["missing", "current", "stale"]


class Calibration(Input):
    profile: Literal["M03"]
    observed_at: Instant
    reference: Identifier
    unit: Identifier
    pre_deviation: float
    post_deviation: float
    inspector: Identifier


class QualityCheck(Input):
    profile: Literal["M04"]
    observed_at: Instant
    sample_id: Identifier
    unit: Identifier
    measured_Q: float
    disposition: Literal["accepted", "rejected", "pending"]


class SelfTest(Input):
    profile: Literal["A04", "N05"]
    observed_at: Instant
    subsystem_event_id: Identifier
    self_test_reference: Identifier


class Check(Input):
    profile: Literal["general"]
    observed_at: Instant
    result: Literal["passed", "failed", "pending"]
    reference: Identifier


class Start(Input):
    started_at: Instant | None = None


class AssignJob(Input):
    technician_user_id: Identifier | None = None
    owner_user_id: Identifier | None = None


class Cost(Input):
    kind: Literal["labour", "parts", "other"]
    labour_min: int | None = Field(default=None, ge=0, le=2**31 - 1)
    amount_minor: int | None = Field(default=None, ge=0, le=2**53 - 1)
    currency: Literal["INR"]
    shared_stop_id: Identifier | None = None


class Complete(Input):
    finding: Literal["suspected_confirmed", "different_condition", "no_issue_found", "not_verified"]
    finding_detail: Text | None = None
    work_performed: Text
    action_kind: Work
    downtime_start_at: Instant
    downtime_end_at: Instant | None = None
    check_evidence: (
        Annotated[Calibration | QualityCheck | SelfTest | Check, Field(discriminator="profile")]
        | None
    ) = None
    costs: list[Cost] = Field(default_factory=list, max_length=100)


class Correction(Complete):
    downtime_end_at: Instant
    supersedes_id: Identifier
    correction_reason: Text


class Override(Input):
    status: Outcome
    reason: Text


class Job(Output):
    id: str
    code: str
    status: JobStatus
    version: int
    asset_id: str
    tag: str
    group: str
    asset_group_id: str
    component_id: str
    component_name: str
    profile: str
    alert_id: str
    action_decision_id: str
    action_name: str
    action_kind: Work
    duration_min: int
    owner_user_id: str
    owner_name: str
    technician_user_id: str | None
    technician_name: str | None
    started_at: str | None
    completed_at: str | None
    booking_id: str | None
    shared_stop_id: str | None
    outcome: Outcome | None


class JobDetail(Job):
    owners: list[Staff]
    technicians: list[Staff]
    alert: Alert
    decision: dict
    completions: list[dict]
    costs: list[dict]
    outcomes: list[dict]
