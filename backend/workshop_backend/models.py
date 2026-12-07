"""Pydantic request/response models for the workshop API.

Kept small and explicit — the dashboard is the only client, and the response
shapes mirror what the service layer already serializes.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# -- health -----------------------------------------------------------------


class Ping(BaseModel):
    status: str = "ok"
    source_revision: str | None = None
    agent_available: bool
    agent_ready: bool = False
    database_ready: bool = False
    checks: dict[str, dict[str, Any]] = Field(default_factory=dict)


# -- skills ------------------------------------------------------------------


class SkillSection(BaseModel):
    title: str
    body: str


class SkillDoc(BaseModel):
    name: str
    title: str
    path: str
    #: From the file's front matter. ``None`` when the file declares none, never a default.
    version: str | None = None
    sections: list[SkillSection]


class SkillList(BaseModel):
    skills: list[SkillDoc]


# -- storefront: checkout and order tracking -----------------------------------
#
# Loosely typed on purpose. The stage list is a measurement whose shape is owned by
# `aurora_pg_scenarios.agenteats.journey` and `.checkout`, and restating its fields here would
# give two places to change and one of them would drift.


class CheckoutStage(BaseModel):
    name: str
    exposes: str
    ms: float
    failed: bool = False
    error: str | None = None

    @field_validator("error", mode="before")
    @classmethod
    def redact_database_error(cls, value: object) -> str | None:
        return "Database operation failed. Check backend logs." if value else None


class CheckoutLine(BaseModel):
    dish_id: str = Field(min_length=1, max_length=80)
    qty: int = Field(ge=1, le=20)


class CheckoutRequest(BaseModel):
    request_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{16,64}$")
    lines: list[CheckoutLine] = Field(min_length=1, max_length=20)
    address: str = Field(min_length=1, max_length=200)
    promo_code: str | None = Field(default=None, max_length=40)
    lead_dish_id: str = Field(min_length=1, max_length=80)

    @field_validator("address")
    @classmethod
    def normalize_address(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("address must not be blank")
        return normalized

    @field_validator("promo_code")
    @classmethod
    def normalize_promo(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        return normalized or None

    @model_validator(mode="after")
    def lead_dish_is_in_the_bag(self) -> CheckoutRequest:
        if self.lead_dish_id not in {line.dish_id for line in self.lines}:
            raise ValueError("lead_dish_id must identify one of the submitted lines")
        return self


class StorefrontOrderLine(BaseModel):
    dish_id: str
    qty: int
    unit_price: float
    line_total: float


class StorefrontOrder(BaseModel):
    id: str
    placed_at: str
    address: str
    promo_code: str | None = None
    lead_dish_id: str
    lines: list[StorefrontOrderLine]
    subtotal: float
    discount: float
    total: float


class CheckoutResult(BaseModel):
    """One real checkout. ``database_ms`` is what the database took, never a simulated wait."""

    succeeded: bool
    database_ms: float
    #: Which connection produced the timings. Over the Data API each stage is an HTTP round trip, so
    #: a figure without this is not interpretable as database latency.
    transport: str
    #: Whether the customer applied the promotion. A plain order skips the promotion cap and the
    #: redemption, and therefore skips both objects the lanes break.
    with_promo: bool = False
    promo_code: str | None = None
    customer: str | None = None
    order_reference: str | None = None
    description: str | None = None
    stages: list[CheckoutStage]
    slowest_stage: str | None = None
    failed_stage: str | None = None
    error: str | None = None
    sequence: int
    #: True when this order became the fastest of its kind, and therefore the baseline.
    captured_baseline: bool = False
    #: How many successful orders of this kind the baseline is drawn from.
    baseline_samples: int = 0
    order: StorefrontOrder | None = None

    @field_validator("error", mode="before")
    @classmethod
    def redact_database_error(cls, value: object) -> str | None:
        return "Database operation failed. Check backend logs." if value else None


class OrderStage(BaseModel):
    """One scheduled stage of the participant's own order."""

    stage: int
    state: str
    noted_at: str
    #: Decided by the database clock, never the browser's.
    reached: bool


class OrderTracker(BaseModel):
    order_reference: str
    customer: str
    #: ``reader`` or ``writer``. Part of the answer, not metadata: a tracker read from the writer is
    #: indistinguishable from a replica that is perfectly caught up, so the endpoint has to travel
    #: with the state or the third incident's absence looks like its absence of symptoms.
    endpoint: str
    staleness_observable: bool
    #: Why not, when it is not. ``None`` when the reader answered.
    endpoint_note: str | None = None
    status_id: int | None = None
    state: str | None = None
    noted_at: str | None = None
    #: The writer's view of the same order, read only when a reader answered. Not what a customer
    #: would see: it is the other half of the disagreement, without which staleness is unobservable.
    writer_status_id: int | None = None
    writer_state: str | None = None
    #: Status events the customer's tracker has not caught up to. ``0`` on a healthy replica and
    #: ``None`` when it was not measured, so those two never collapse into each other.
    behind_by: int | None = None
    writer_error: str | None = None
    #: The seeded operational order the cohort fields above describe.
    cohort_order_id: int | None = None
    #: The participant order's own timeline, from the rows checkout wrote. Empty for an order
    #: placed before the timeline existed, and then ``current_state`` is ``None``.
    stages: list[OrderStage] = Field(default_factory=list)
    current_state: str | None = None
    order: StorefrontOrder | None = None

    @field_validator("writer_error", mode="before")
    @classmethod
    def redact_writer_error(cls, value: object) -> str | None:
        return "Writer comparison is temporarily unavailable." if value else None


# -- participant workshop replay ---------------------------------------------


class WorkshopReplayRequest(BaseModel):
    event_id: Literal["midweek", "friday", "superbowl"]
    run_kind: Literal["baseline", "corrected", "held_out"]
