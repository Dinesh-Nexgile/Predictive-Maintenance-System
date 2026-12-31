"""Public equipment and administrative configuration contracts."""

from typing import Any, Literal

from pydantic import Field

from aimi.core.wire import Input, Output, Page


class Option(Input):
    id: str
    code: str
    name: str


class SignalView(Option):
    unit: str
    freshness: str
    age_min: float | None
    reason: str | None
    observed_at: str | None
    received_at: str | None
    value: float | None
    context: dict[str, Any]
    assessable: bool


class ComponentView(Input):
    id: str
    name: str
    profile: str | None
    revision: int | None
    domain: str | None
    condition: str
    basis: str
    is_incomplete: bool
    assessed_at: str | None
    age_min: float | None
    method: str | None
    signals: list[SignalView]


class AssetView(Output):
    reassessment_status: str | None = None
    id: str
    tag: str
    name: str
    asset_class: str
    group: Option
    site: Option
    equipment_type: Option
    condition: str
    driving_component_id: str | None
    assessed_at: str | None
    age_min: float | None
    availability: str
    availability_observed_at: str | None
    is_incomplete: bool
    basis: str
    components: list[ComponentView]


class AssetPage(Page[AssetView]):
    groups: list[Option]
    sites: list[Option]
    equipment_types: list[Option]


class CatalogueChannel(Input):
    code: str
    name: str
    unit: str
    value: float | None


class CatalogueComponent(Input):
    profile: str
    name: str
    revision: int
    signals: list[CatalogueChannel]


class CatalogueEquipment(Input):
    tag: str
    name: str
    components: list[CatalogueComponent]


class CatalogueFixture(Input):
    fixture: str
    sample_at: str
    items: list[CatalogueEquipment]


class EquipmentCatalogue(Output):
    fixtures: list[CatalogueFixture]


class HistoryPoint(Input):
    observed_at: str
    received_at: str | None
    value: float | None
    context: dict[str, Any]
    expected_low: float | None
    expected_high: float | None
    reason: str | None
    freshness: str


class SignalSeries(Option):
    unit: str
    interval_min: int
    reduced: bool
    points: list[HistoryPoint]


class HistoryEvent(Input):
    at: str
    kind: str
    label: str


class HistoryView(Output):
    component_id: str
    series: list[SignalSeries]
    events: list[HistoryEvent]


class MasterField(Input):
    name: str
    type: Literal["text", "integer", "real", "json", "reference"]
    required: bool
    resource: str | None
    choices: list[str]


class MasterRow(Output):
    id: str
    version: int
    values: dict[str, Any]
    frozen: bool


class MasterPage(Page[MasterRow]):
    fields: list[MasterField]


class MasterCreate(Input):
    values: dict[str, Any] = Field(min_length=1)


class MasterEdit(MasterCreate):
    id: str = Field(min_length=1)
