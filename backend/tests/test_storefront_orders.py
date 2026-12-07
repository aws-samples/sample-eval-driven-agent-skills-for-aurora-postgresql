from __future__ import annotations

import json
import re

import pytest
from aurora_pg_scenarios.data_api_runner import statement_arguments
from workshop_backend.models import CheckoutLine, CheckoutRequest
from workshop_backend.storefront_service import (
    StorefrontOrderNotFound,
    StorefrontService,
)


class OrderRunner:
    """Answers the storefront's statements, and checks each one also runs on the Data API."""

    def __init__(self) -> None:
        self.executed: list[str] = []
        self.params: list[dict[str, object]] = []
        self.persisted = False

    def execute(self, sql: str, params: dict[str, object] | None = None):
        statement_arguments(sql, params)  # type: ignore[arg-type]
        self.executed.append(sql)
        self.params.append(dict(params or {}))
        if "SHOW statement_timeout" in sql:
            return [{"statement_timeout": "8s"}]
        if "INSERT INTO agenteats.storefront_orders" in sql:
            self.persisted = True
            return [{"storefront_order_id": 1, "placed_at": "2026-08-31T12:00:00+00:00"}]
        if "FROM agenteats.storefront_orders" in sql:
            if (params or {}).get("subject") == "participant-b":
                return []
            return [
                {
                    "storefront_order_id": 1,
                    "operational_order_id": 4821,
                    "address": "123 Workshop Way",
                    "promo_code": "GAMEDAY40",
                    "subtotal": "86.00",
                    "discount": "34.40",
                    "total": "51.60",
                    "lead_dish_id": "wings-40",
                    "placed_at": "2026-08-31T12:00:00+00:00",
                }
            ]
        if "FROM agenteats.storefront_order_items" in sql:
            return [
                {
                    "dish_id": "wings-40",
                    "qty": 1,
                    "unit_price": "58.00",
                    "line_total": "58.00",
                },
                {
                    "dish_id": "smash-stack",
                    "qty": 2,
                    "unit_price": "14.00",
                    "line_total": "28.00",
                },
            ]
        if "FROM agenteats.storefront_order_status" in sql:
            return [
                {
                    "stage": 1,
                    "state": "checkout",
                    "noted_at": "2026-08-31 12:00:00+00",
                    "reached": True,
                },
                {
                    "stage": 2,
                    "state": "confirmed",
                    "noted_at": "2026-08-31 12:00:45+00",
                    "reached": True,
                },
                {
                    "stage": 3,
                    "state": "cooking",
                    "noted_at": "2026-08-31 12:03:00+00",
                    "reached": False,
                },
                {
                    "stage": 4,
                    "state": "courier",
                    "noted_at": "2026-08-31 12:09:00+00",
                    "reached": False,
                },
                {
                    "stage": 5,
                    "state": "delivered",
                    "noted_at": "2026-08-31 12:16:00+00",
                    "reached": False,
                },
            ]
        if "INSERT INTO agenteats.storefront_order_status" in sql:
            return []
        if "order_status_history" in sql:
            return [{"status_id": 24105, "state": "courier", "noted_at": "2026-08-31T12:01:00Z"}]
        if "checkout_attempts" in sql and "SELECT" in sql:
            return [{"attempts": 1, "p50_ms": 5, "p99_ms": 5, "max_ms": 5}]
        return [{"order_id": 4821}]


def request() -> CheckoutRequest:
    return CheckoutRequest(
        lines=[
            CheckoutLine(dish_id="wings-40", qty=1),
            CheckoutLine(dish_id="smash-stack", qty=2),
        ],
        address="123 Workshop Way",
        promo_code="GAMEDAY40",
        lead_dish_id="wings-40",
    )


def test_successful_checkout_persists_the_exact_participant_order() -> None:
    runner = OrderRunner()
    service = StorefrontService(make_runner=lambda: runner, make_reader=lambda: None)

    result = service.place_order(subject="participant-a", request=request())

    assert result["succeeded"] is True
    assert result["order"]["id"] == "AE-000001"
    assert result["order"]["lead_dish_id"] == "wings-40"
    assert result["order"]["lines"][1] == {
        "dish_id": "smash-stack",
        "qty": 2,
        "unit_price": 14.0,
        "line_total": 28.0,
    }
    assert result["order"]["discount"] == 34.4
    assert result["order"]["total"] == 51.6
    assert any(stage["name"] == "order-write" for stage in result["stages"])


def test_participant_text_reaches_the_database_only_as_bound_values() -> None:
    """The address is free text a participant types, and the participant key comes from sign-in.
    Both travel as parameters, so no quote, backslash, percent sign or placeholder in them can
    change a statement. (Promo codes and dishes are checked against the catalog first.)"""
    hostile = "1 Main St'); DROP TABLE agenteats.storefront_orders; -- \\ 50% :x $1"
    runner = OrderRunner()
    service = StorefrontService(make_runner=lambda: runner, make_reader=lambda: None)
    checkout = request()
    checkout.address = hostile

    service.place_order(subject="participant'a", request=checkout)

    assert not any("DROP TABLE" in sql or "participant'a" in sql for sql in runner.executed)
    insert = next(
        bound
        for sql, bound in zip(runner.executed, runner.params, strict=True)
        if "INSERT INTO agenteats.storefront_orders" in sql
    )
    assert insert["address"] == hostile
    assert insert["promo_code"] == "GAMEDAY40"
    assert insert["subject"] == "participant'a"
    assert insert["total"] == "51.60", "money is bound as exact decimal text"
    items = next(
        bound
        for sql, bound in zip(runner.executed, runner.params, strict=True)
        if "INSERT INTO agenteats.storefront_order_items" in sql
    )
    assert items["order_id"] == 1
    assert json.loads(str(items["lines"])) == [
        {"dish_id": "wings-40", "qty": 1, "unit_price": "58.00", "line_total": "58.00"},
        {"dish_id": "smash-stack", "qty": 2, "unit_price": "14.00", "line_total": "28.00"},
    ]


def test_an_order_without_a_promotion_binds_a_null_code() -> None:
    runner = OrderRunner()
    service = StorefrontService(make_runner=lambda: runner, make_reader=lambda: None)
    checkout = request()
    checkout.promo_code = None

    service.place_order(subject="participant-a", request=checkout)

    insert = next(
        bound
        for sql, bound in zip(runner.executed, runner.params, strict=True)
        if "INSERT INTO agenteats.storefront_orders" in sql
    )
    assert insert["promo_code"] is None


def test_checkout_schedules_the_participant_orders_whole_timeline() -> None:
    """Five stages, written in the checkout transaction and timed from the row's own placed_at,
    so the storefront tracker reads which rows have come due rather than inventing a state."""
    runner = OrderRunner()
    service = StorefrontService(make_runner=lambda: runner, make_reader=lambda: None)

    service.place_order(subject="participant-a", request=request())

    timeline = [
        sql for sql in runner.executed if "INSERT INTO agenteats.storefront_order_status" in sql
    ]
    assert len(timeline) == 1
    sql = timeline[0]
    assert "o.placed_at + s.delay" in sql
    assert "o.storefront_order_id = 1" in sql
    delays = re.findall(r"\(\d, '([a-z]+)', interval '([^']+)'\)", sql)
    assert delays == [
        ("checkout", "0 seconds"),
        ("confirmed", "45 seconds"),
        ("cooking", "3 minutes"),
        ("courier", "9 minutes"),
        ("delivered", "16 minutes"),
    ]
    items_index = next(i for i, s in enumerate(runner.executed) if "storefront_order_items" in s)
    assert runner.executed.index(sql) == items_index + 1, "same transaction, right after the lines"


def test_owned_latest_order_and_tracker_use_the_persisted_operational_order() -> None:
    runner = OrderRunner()
    service = StorefrontService(make_runner=lambda: runner, make_reader=lambda: None)

    latest = service.latest_order("participant-a")
    tracker = service.tracker("participant-a", "AE-000001")

    assert latest is not None and latest["id"] == "AE-000001"
    assert "storefront_order_id" not in latest and "operational_order_id" not in latest
    assert tracker["order"]["id"] == "AE-000001"
    assert "storefront_order_id" not in tracker["order"]
    assert tracker["state"] == "courier"
    assert tracker["cohort_order_id"] == 4821
    tracker_sql = next(sql for sql in runner.executed if "order_status_history" in sql)
    assert "order_id = 4821" in tracker_sql


def test_the_tracker_reports_the_participant_orders_reached_stages() -> None:
    """The cohort order's state and the participant's own stage are different facts and both
    travel: the storefront shows the second, the lab reads the first."""
    runner = OrderRunner()
    service = StorefrontService(make_runner=lambda: runner, make_reader=lambda: None)

    tracker = service.tracker("participant-a", "AE-000001")

    assert [stage["state"] for stage in tracker["stages"]] == [
        "checkout",
        "confirmed",
        "cooking",
        "courier",
        "delivered",
    ]
    assert [stage["reached"] for stage in tracker["stages"]] == [True, True, False, False, False]
    assert tracker["current_state"] == "confirmed"
    assert tracker["state"] == "courier", "the cohort order is untouched"
    timeline_sql, bound = next(
        (sql, bound)
        for sql, bound in zip(runner.executed, runner.params, strict=True)
        if "FROM agenteats.storefront_order_status" in sql
    )
    assert "noted_at <= now() AS reached" in timeline_sql
    assert "storefront_order_id = %(order_id)s" in timeline_sql
    assert bound == {"order_id": 1}


def test_the_participants_stages_come_from_the_writer_even_when_a_reader_serves_the_feed() -> None:
    """The customer's own tracker must be true whatever the replica is doing. A lagging reader
    that has not received the checkout's rows yet would otherwise show "Placed" with the wrong
    explanation, in the very lab where the reader lags on purpose."""

    class LaggingReader(OrderRunner):
        def execute(self, sql: str, params: dict[str, object] | None = None):
            if "FROM agenteats.storefront_order_status" in sql:
                return []
            if "order_status_history" in sql:
                return [
                    {"status_id": 24103, "state": "cooking", "noted_at": "2026-08-31T12:00:50Z"}
                ]
            return super().execute(sql, params)

    writer = OrderRunner()
    reader = LaggingReader()
    service = StorefrontService(make_runner=lambda: writer, make_reader=lambda: reader)

    tracker = service.tracker("participant-a", "AE-000001")

    assert tracker["endpoint"] == "reader"
    assert tracker["state"] == "cooking", "the cohort feed is still the reader's view"
    assert tracker["behind_by"] == 2
    assert tracker["current_state"] == "confirmed", "the participant's stages came from the writer"
    assert len(tracker["stages"]) == 5
    assert not any("storefront_order_status" in sql for sql in reader.executed)
    assert any("FROM agenteats.storefront_order_status" in sql for sql in writer.executed)


def test_an_order_with_no_timeline_rows_has_no_current_state() -> None:
    """An order placed before the timeline existed is 'placed', never a guessed stage."""

    class NoTimeline(OrderRunner):
        def execute(self, sql: str, params: dict[str, object] | None = None):
            if "FROM agenteats.storefront_order_status" in sql:
                return []
            return super().execute(sql, params)

    service = StorefrontService(make_runner=NoTimeline, make_reader=lambda: None)

    tracker = service.tracker("participant-a", "AE-000001")

    assert tracker["stages"] == []
    assert tracker["current_state"] is None


def test_a_participant_cannot_read_another_participants_order() -> None:
    service = StorefrontService(make_runner=OrderRunner, make_reader=lambda: None)

    with pytest.raises(StorefrontOrderNotFound):
        service.tracker("participant-b", "AE-000001")


def test_baselines_are_scoped_to_the_participant_subject() -> None:
    service = StorefrontService(make_runner=OrderRunner, make_reader=lambda: None)

    service.place_order(subject="participant-a", request=request())

    assert service.journey_state("participant-a")["latest"] is not None
    assert service.journey_state("participant-b")["latest"] is None
