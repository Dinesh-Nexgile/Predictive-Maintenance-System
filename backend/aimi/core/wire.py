"""Common JSON primitives. Instants are UTC integer milliseconds internally."""

from datetime import date
from typing import Annotated, Literal, TypeVar

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, PlainSerializer, WithJsonSchema

from .clock import iso, parse_instant


def local_date(value: str) -> str:
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("Use YYYY-MM-DD.")
    return value


Instant = Annotated[
    int,
    BeforeValidator(parse_instant),
    PlainSerializer(iso, return_type=str),
    WithJsonSchema({"type": "string", "format": "date-time"}),
]
LocalDate = Annotated[
    str, BeforeValidator(local_date), WithJsonSchema({"type": "string", "format": "date"})
]
Basis = Literal["recorded", "projected", "assumed", "estimated"]
Positive = Annotated[int, Field(ge=1)]
T = TypeVar("T")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Output(Input):
    data_origin: Literal["synthetic"] = "synthetic"


class RunCommand(Input):
    run_id: str = Field(pattern=r"^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$")
    expected_version: Positive


class Measurement(Output):
    basis: Basis
    value: float | None
    unit: str = Field(min_length=1)
    observed_at: Instant
    received_at: Instant
    as_of: Instant


class Estimate(Output):
    basis: Basis
    usage: float | None
    usage_unit: str = Field(min_length=1)
    minutes: int | None
    minor_units: int | None
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    site_date: LocalDate


class Page[T](Output):
    items: list[T]
    total: int = Field(ge=0)
    next_cursor: str | None


class FieldError(Input):
    field: str
    message: str


class ProblemBody(Output):
    type: str
    code: str
    status: int
    title: str
    correlation_id: str
    errors: list[FieldError]
    current_version: int | None = None
    retry_after: int | None = None
