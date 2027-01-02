"""Public, strict contracts shared by authentication, administration and history."""

from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, model_validator

from .wire import Input as Contract
from .wire import Output as Envelope
from .wire import Page

Username = Annotated[
    str, StringConstraints(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9._-]+$")
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Password = Annotated[str, Field(min_length=10, max_length=512, repr=False)]
Status = Literal["active", "disabled"]


class Login(Contract):
    username: Username
    password: str = Field(min_length=1, max_length=512, repr=False)


class ChangePassword(Contract):
    current_password: str = Field(min_length=1, max_length=512, repr=False)
    new_password: Password


class Done(Envelope):
    ok: Literal[True] = True


class CreateUser(Contract):
    username: Username
    display_name: Name
    password: Password
    must_change_password: bool = True


class EditUser(Contract):
    display_name: Name | None = None
    status: Status | None = None

    @model_validator(mode="after")
    def check_change(self):
        if not self.model_fields_set or None in self.model_dump(exclude_unset=True).values():
            raise ValueError("Provide a display name or status.")
        return self


class GrantRole(Contract):
    role_code: str = Field(min_length=1, max_length=80)
    asset_group_id: str | None = Field(default=None, min_length=1, max_length=120)


class RevokeRole(Contract):
    reason: str = Field(default="", max_length=1000)


class AssignmentView(Contract):
    id: str
    role_code: str
    asset_group_id: str | None


class UserView(Envelope):
    id: str
    username: str
    display_name: str
    status: Status
    must_change_password: bool
    version: int
    assignments: list[AssignmentView]


class GroupView(Contract):
    id: str
    code: str
    name: str


class SessionView(Envelope):
    user: UserView
    permissions: list[str]
    scopes: dict[str, list[str]]
    groups: list[GroupView] = Field(default_factory=list)
    account_created_at: str | None = None
    signed_in_at: str | None = None
    csrf_token: str
    expires_at: str
    idle_expires_at: str


class RoleView(Contract):
    code: str
    name: str
    scope_kind: Literal["global", "asset_group"]


class UserPage(Page[UserView]):
    roles: list[RoleView]
    groups: list[GroupView]


class AuditView(Contract):
    seq: int
    occurred_at: str
    synthetic_at: str | None
    actor_user_id: str | None
    actor: str | None
    action: str
    object_type: str
    object_id: str
    asset_group_id: str | None
    reason: str | None
    previous: dict[str, Any] | None
    new: dict[str, Any] | None
    correlation_id: str
    client_address: str | None


class AuditPage(Page[AuditView]):
    pass


Weight = Annotated[int, Field(ge=1, le=10)]
Threshold = Annotated[int, Field(ge=1, le=100)]


class Urgency(Contract):
    time_weight: Weight
    availability_weight: Weight
    importance_weight: Weight
    medium: Threshold
    high: Threshold
    urgent: Threshold

    @model_validator(mode="after")
    def ordered(self):
        if not self.medium < self.high < self.urgent:
            raise ValueError("Thresholds must increase from Medium to High to Urgent.")
        return self


class SettingView(Envelope):
    key: str
    value: Urgency
    version: int


class UpdateSetting(Contract):
    value: Urgency
    reason: str = Field(default="", max_length=1000)
