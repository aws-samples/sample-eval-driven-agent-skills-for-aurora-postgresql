"""The customer journey, tested for the properties that stop it being theatre.

The feature exists so a participant *feels* the incident they injected. The way that goes wrong is
a storefront that looks slow because a flag is set, so most of these assert the opposite: the number
comes from the database, a healthy database gives a fast number whatever the scenario rail says, and
an unreachable database produces an error rather than a plausible latency.
"""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from aurora_pg_scenarios.agenteats import journey
from aurora_pg_scenarios.data_api_runner import statement_arguments
from workshop_backend.models import CheckoutLine, CheckoutRequest
from workshop_backend.storefront_service import StorefrontService, StorefrontUnavailable

SUBJECT = "participant:test"


def checkout_request(*, with_promo: bool = False) -> CheckoutRequest:
    return CheckoutRequest(
        lines=[CheckoutLine(dish_id="wings-40", qty=1)],
        address="123 Workshop Way",
        promo_code="GAMEDAY40" if with_promo else None,
        lead_dish_id="wings-40",
    )


def place(
    service: StorefrontService,
    *,
    with_promo: bool = False,
    subject: str = SUBJECT,
) -> dict:
    return service.place_order(
        subject=subject,
        request=checkout_request(with_promo=with_promo),
    )


def journey_state(service: StorefrontService, *, subject: str = SUBJECT) -> dict:
    return service.journey_state(subject)


def track(
    service: StorefrontService,
    *,
    subject: str = SUBJECT,
    order_reference: str = "AE-000001",
) -> dict:
    return service.tracker(subject, order_reference)


class FakeRunner:
    """A runner that answers the journey's statements with a chosen delay per statement."""

    #: Every statement costs something. A zero-latency database is not a database, and a fake that
    #: returns instantly hides guards that key on a positive measurement.
    FLOOR_MS = 1.0

    def __init__(
        self,
        delays_ms: dict[str, float] | None = None,
        fail_on: str | None = None,
        *,
        wait: Callable[[float], None] | None = None,
    ):
        import time

        self.delays = delays_ms or {}
        self.fail_on = fail_on
        self.executed: list[str] = []
        self.wait = wait or time.sleep

    def execute(self, sql: str, params: dict[str, Any] | None = None):
        statement_arguments(sql, params)  # the same statement must also run on the Data API
        self.executed.append(sql)
        wait = self.FLOOR_MS
        for marker, extra in self.delays.items():
            if marker in sql:
                wait += extra
        # The wait happens whether or not the statement then fails: a checkout that timed out on a
        # contended row really did make the customer wait for it.
        self.wait(wait / 1000.0)
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("canceling statement due to statement timeout")
        if "INSERT INTO agenteats.storefront_orders" in sql:
            return [{"storefront_order_id": 1, "placed_at": "2026-08-31T12:00:00+00:00"}]
        if "FROM agenteats.storefront_orders" in sql:
            return [
                {
                    "storefront_order_id": 1,
                    "operational_order_id": journey.JOURNEY_ORDER_ID,
                    "address": "123 Workshop Way",
                    "promo_code": "GAMEDAY40",
                    "subtotal": "58.00",
                    "discount": "23.20",
                    "total": "34.80",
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
                }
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
            return [{"status_id": 24105, "state": "delivered", "noted_at": "2026-07-21 07:09:03"}]
        if "checkout_attempts" in sql and "SELECT" in sql:
            return [{"attempts": 600, "p99_ms": 24, "p50_ms": 9, "max_ms": 40}]
        return [{"order_id": journey.JOURNEY_ORDER_ID}]


def test_the_latency_reported_is_the_time_the_database_took():
    """The one property. A slow database makes a slow checkout; nothing else does."""
    service = StorefrontService(make_runner=lambda: FakeRunner({"agenteats.order_items": 120.0}))
    result = place(service, with_promo=True)
    assert result["succeeded"] is True
    assert result["database_ms"] >= 120.0
    cap = next(s for s in result["stages"] if s["name"] == "promotion-cap")
    assert cap["ms"] >= 120.0
    assert result["slowest_stage"] == "promotion-cap"


def test_a_healthy_database_gives_a_fast_number_with_no_scenario_input_at_all():
    """The service is never told which scenario is active, so it cannot dress one up."""
    service = StorefrontService(make_runner=lambda: FakeRunner())
    result = place(service)
    assert result["database_ms"] < 100.0
    import inspect

    assert "scenario" not in inspect.signature(service.place_order).parameters


def test_the_journey_contains_no_sleep_and_no_scenario_lookup():
    """Parsed, not grepped.

    The docstrings quote ``scenarioActive ? sleep(8000)`` as the thing this must never be, so a text
    search matches the warning and calls it the crime. Walking the syntax tree checks the code.
    """
    import ast
    import inspect

    import workshop_backend.storefront_service as service_module

    for module in (journey, service_module):
        tree = ast.parse(inspect.getsource(module))
        called = {
            ast.unparse(node.func)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and not isinstance(node.func, ast.Subscript)
        }
        assert not {name for name in called if name.endswith("sleep")}, (
            f"{module.__name__} must not simulate latency"
        )
        imported = {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            for alias in node.names
        }
        assert not {name for name in imported if "scenario_service" in name}, (
            f"{module.__name__} must not be able to read which scenario is active"
        )


def test_every_stage_names_the_mechanism_it_is_exposed_to():
    """So a slow checkout says which incident it is wearing."""
    service = StorefrontService(make_runner=lambda: FakeRunner())
    stages = {s["name"]: s["exposes"] for s in place(service, with_promo=True)["stages"]}
    assert "Midweek: the stock check with no index" in stages["promotion-cap"]
    assert "Super Bowl" in stages["redeem-promotion"]
    assert stages["read-order"], "the control still has to say it is the control"


def test_a_stage_only_claims_a_lane_that_reaches_the_object_it_touches():
    """The label is checked against the lane, not spelled.

    The previous version of this asserted ``"Friday" in stages["redeem-promotion"]`` and passed for
    as long as the claim was false: Friday locks ``inventory_reservations`` row
    ``CRITICAL_RESERVATION``, the redemption updates ``promo_counters``, and a Friday injection never
    touched this checkout at all. A label a test spells is a label nothing checks.
    """
    from aurora_pg_scenarios.agenteats.events import friday, superbowl

    stages = {name: (sql, exposes) for name, sql, exposes in journey.stages_for(with_promo=True)}

    redeem_sql, redeem_exposes = stages["redeem-promotion"]
    assert f"'{superbowl.HOT_PROMO}'" in redeem_sql, (
        "Super Bowl is claimed, so it has to be reached"
    )
    assert "Super Bowl" in redeem_exposes

    # Friday's contention is on a different relation and a different row, so no stage may claim it
    # until one of them actually acts on that row.
    friday_target = f"reservation_id = {friday.CRITICAL_RESERVATION}"
    for name, (sql, exposes) in stages.items():
        if "Friday" in exposes:
            assert friday_target in sql, (
                f"stage {name!r} claims Friday but does not touch reservation "
                f"{friday.CRITICAL_RESERVATION}"
            )


def test_a_contended_row_fails_the_order_rather_than_hanging_it():
    """A real checkout gives up. The failure is an outcome with a real elapsed time."""
    service = StorefrontService(
        make_runner=lambda: FakeRunner({"promo_counters": 30.0}, fail_on="promo_counters")
    )
    result = place(service, with_promo=True)
    assert result["succeeded"] is False
    assert result["failed_stage"] == "redeem-promotion"
    assert "timeout" in (result["error"] or "")
    assert result["database_ms"] >= 30.0, "the customer really did wait"


def test_a_statement_timeout_is_set_and_read_back_before_anything_runs():
    """Set is not the same as in force.

    Measured: over the RDS Data API each statement is its own implicit transaction, so a `SET` is
    discarded the moment it returns and `SHOW statement_timeout` still reads 0. It does not error,
    it simply does not apply - so asserting the bound without reading it back would ship a
    guarantee that is not there.
    """
    runner = FakeRunner()
    place(StorefrontService(make_runner=lambda: runner))
    assert "SET LOCAL statement_timeout" in runner.executed[0]
    assert str(journey.CHECKOUT_TIMEOUT_MS) in runner.executed[0]
    assert "SHOW statement_timeout" in runner.executed[1], "the bound has to be read back"


def test_a_transport_that_discards_the_timeout_refuses_before_business_sql():
    class Discards(FakeRunner):
        def execute(self, sql: str, params: dict[str, Any] | None = None):
            rows = super().execute(sql, params)
            if "SHOW statement_timeout" in sql:
                return [{"statement_timeout": "0"}]
            return rows

    runner = Discards()
    with pytest.raises(StorefrontUnavailable, match="did not retain statement_timeout"):
        place(StorefrontService(make_runner=lambda: runner))
    assert not any("FROM agenteats.orders" in sql for sql in runner.executed)
    assert not any("UPDATE agenteats" in sql for sql in runner.executed)


def test_a_transport_that_honours_the_timeout_does_not_cry_wolf():
    class Honours(FakeRunner):
        def execute(self, sql: str, params: dict[str, Any] | None = None):
            rows = super().execute(sql, params)
            if "SHOW statement_timeout" in sql:
                return [{"statement_timeout": "8s"}]
            return rows

    result = place(StorefrontService(make_runner=lambda: Honours()))
    assert result["transport"] == "Honours"


def test_an_unreachable_database_refuses_to_report_a_number():
    """Never a plausible latency. The storefront has to be able to say it could not measure."""

    def explode():
        raise RuntimeError("could not connect to server")

    service = StorefrontService(make_runner=explode)
    with pytest.raises(StorefrontUnavailable, match="no database connection"):
        place(service)
    with pytest.raises(StorefrontUnavailable):
        track(service)


def test_the_attempt_is_recorded_into_the_table_readiness_measures():
    """So one customer's order and the ambient traffic are the same evidence."""
    runner = FakeRunner()
    place(StorefrontService(make_runner=lambda: runner))
    inserts = [
        sql for sql in runner.executed if "INSERT INTO" in sql and "checkout_attempts" in sql
    ]
    assert len(inserts) == 1
    assert "true" in inserts[0]


def test_a_failed_order_is_still_recorded():
    runner = FakeRunner(fail_on="promo_counters")
    place(StorefrontService(make_runner=lambda: runner), with_promo=True)
    inserts = [
        sql for sql in runner.executed if "INSERT INTO" in sql and "checkout_attempts" in sql
    ]
    assert len(inserts) == 1 and "false" in inserts[0]


class TestTheBaselineIsTheCustomersOwnFirstOrder:
    def test_a_slower_second_order_leaves_the_baseline_alone(self):
        """Deterministic on purpose. Two orders of near-equal duration would make this pass or fail
        on a millisecond, and a test that flakes on timing teaches nothing about the rule."""
        delays = {"orders": 0.0}
        service = StorefrontService(make_runner=lambda: FakeRunner(dict(delays)))
        first = place(service)
        assert first["captured_baseline"] is True
        assert first["sequence"] == 1
        delays["orders"] = 50.0
        service._make_runner = lambda: FakeRunner(dict(delays))
        second = place(service)
        assert second.get("captured_baseline", False) is False, "slower, so not the floor"
        state = journey_state(service)
        assert state["baseline"]["sequence"] == 1
        assert state["latest"]["sequence"] == 2

    def test_a_failed_first_attempt_is_not_a_healthy_reference(self):
        """Treating it as one would flatter every later comparison."""
        runner = FakeRunner(fail_on="promo_counters")
        service = StorefrontService(make_runner=lambda: runner)
        failed = place(service, with_promo=True)
        assert failed["succeeded"] is False
        assert failed.get("captured_baseline", False) is False
        assert journey_state(service)["baseline"] is None

    def test_degradation_is_none_until_there_is_something_to_compare(self):
        """A ratio invented from one measurement is the kind of number that later gets quoted."""
        service = StorefrontService(make_runner=lambda: FakeRunner())
        assert journey_state(service)["degradation"] is None
        place(service)
        assert journey_state(service)["degradation"] == 1.0

    def test_degradation_is_the_same_journey_measured_twice(self):
        """The promotion journey, because a plain order does not read order_items at all."""
        delays = {"agenteats.order_items": 0.0}
        service = StorefrontService(make_runner=lambda: FakeRunner(dict(delays)))
        place(service, with_promo=True)
        delays["agenteats.order_items"] = 200.0
        service._make_runner = lambda: FakeRunner(dict(delays))
        place(service, with_promo=True)
        state = journey_state(service)
        assert state["degradation"] > 1.5
        assert state["baseline"]["database_ms"] < state["latest"]["database_ms"]


def test_a_missing_system_window_reads_as_not_measured_never_as_healthy():
    class HalfBroken(FakeRunner):
        def execute(self, sql: str, params: dict[str, Any] | None = None):
            if "percentile_disc" in sql:
                raise RuntimeError("relation does not exist")
            return super().execute(sql, params)

    service = StorefrontService(make_runner=lambda: HalfBroken())
    state = journey_state(service)
    assert state["system"] is None
    assert "relation does not exist" in (state["system_error"] or "")


def test_the_promotion_the_storefront_advertises_is_the_row_the_lanes_contend_on():
    """One promotion, two names, asserted so they cannot drift apart.

    ``GAMEDAY40`` is the customer-facing code; ``GAMEDAY1`` is the row it decrements, and it is the
    same row Super Bowl fights over. Applying the code is what walks a customer into the contention.
    """
    from aurora_pg_scenarios.agenteats.events import superbowl

    assert journey.JOURNEY_PROMO_ID == superbowl.HOT_PROMO
    assert journey.JOURNEY_PROMO_ID != superbowl.DECOY_PROMO
    assert f"'{journey.JOURNEY_PROMO_ID}'" in journey.REDEEM_PROMO_SQL


def test_the_promotion_cap_is_literally_midweeks_lookup_statement():
    """Not a lookalike. If they were two statements, one could regress and the other not."""
    from aurora_pg_scenarios.agenteats.events import midweek

    assert journey.PROMO_CAP_SQL == midweek.LOOKUP_SQL


def test_the_journey_acts_on_rows_the_generator_seeds():
    from aurora_pg_scenarios.agenteats.scale import get_profile

    profile = get_profile("workshop")
    assert 1 <= journey.JOURNEY_ORDER_ID <= profile.active_orders
    assert 1 <= journey.JOURNEY_RESERVATION_ID <= profile.inventory_rows


def test_the_tracker_reads_the_status_history_the_reader_lane_makes_stale():
    service = StorefrontService(make_runner=lambda: FakeRunner(), make_reader=lambda: None)
    tracker = track(service)
    assert tracker["state"] == "delivered"
    assert tracker["order_reference"] == "AE-000001"
    assert "order_status_history" in journey.tracker_sql()


class TestTheTrackerReadsAReplica:
    """Super Bowl's staleness is only visible through the reader endpoint.

    It used to be invisible: ``tracker()`` used the same writer runner as checkout, so the writer's
    own committed version answered every time and a lagging replica could not show through. The
    docstring on ``journey.tracker_sql`` said "run against a *reader*" while nothing did.
    """

    def test_the_customers_state_comes_from_the_reader(self):
        """The writer is read too, for the comparison, so the property is *which one the customer
        is shown* rather than which ones were touched."""

        class ReaderSays(FakeRunner):
            def execute(self, sql: str, params: dict[str, Any] | None = None):
                rows = super().execute(sql, params)
                if "order_status_history" in sql:
                    return [{**rows[0], "state": "from-the-reader"}]
                return rows

        reader = ReaderSays()
        writer = FakeRunner()
        service = StorefrontService(make_runner=lambda: writer, make_reader=lambda: reader)
        tracker = track(service)
        assert tracker["endpoint"] == "reader"
        assert tracker["staleness_observable"] is True
        assert tracker["state"] == "from-the-reader"
        assert tracker["writer_state"] == "delivered", "the writer's view is reported separately"
        assert reader.executed, "the reader is what the customer is shown"

    def test_a_stale_replica_shows_a_different_state_than_the_writer(self):
        """The whole point, end to end: two endpoints, two answers, and the customer sees the
        replica's."""

        class Behind(FakeRunner):
            def execute(self, sql: str, params: dict[str, Any] | None = None):
                if "order_status_history" in sql:
                    return [{"status_id": 24103, "state": "cooking", "noted_at": "x"}]
                return super().execute(sql, params)

        service = StorefrontService(make_runner=lambda: FakeRunner(), make_reader=lambda: Behind())
        tracker = track(service)
        assert tracker["state"] == "cooking", "the replica has not caught up"
        assert tracker["writer_state"] == "delivered", "the writer already has the courier"
        assert tracker["behind_by"] == 2, "24105 - 24103 status events unseen"

    def test_a_caught_up_replica_reports_zero_rather_than_nothing(self):
        """``0`` and ``None`` must not collapse: one is a healthy replica, the other is an
        unmeasured one, and a UI that treats them alike claims health it did not observe."""
        service = StorefrontService(
            make_runner=lambda: FakeRunner(), make_reader=lambda: FakeRunner()
        )
        tracker = track(service)
        assert tracker["behind_by"] == 0
        assert tracker["state"] == tracker["writer_state"]

    def test_version_comparison_is_arithmetic_not_lexicographic(self):
        """The Data API returns bigint as a string, and ``"9" > "10"``. A string comparison would
        report a caught-up replica as ahead of the writer."""

        class Strings(FakeRunner):
            def execute(self, sql: str, params: dict[str, Any] | None = None):
                rows = super().execute(sql, params)
                if "order_status_history" in sql:
                    return [{**rows[0], "status_id": str(rows[0]["status_id"])}]
                return rows

        class BehindAsString(Strings):
            def execute(self, sql: str, params: dict[str, Any] | None = None):
                rows = super().execute(sql, params)
                if "order_status_history" in sql:
                    return [{**rows[0], "status_id": "9", "state": "cooking"}]
                return rows

        class WriterAtTen(Strings):
            def execute(self, sql: str, params: dict[str, Any] | None = None):
                rows = super().execute(sql, params)
                if "order_status_history" in sql:
                    return [{**rows[0], "status_id": "10", "state": "delivered"}]
                return rows

        service = StorefrontService(
            make_runner=lambda: WriterAtTen(), make_reader=lambda: BehindAsString()
        )
        tracker = track(service)
        assert tracker["status_id"] == 9 and tracker["writer_status_id"] == 10
        assert tracker["behind_by"] == 1, "one event behind, not a string comparison"

    def test_a_failed_writer_read_does_not_take_the_customers_tracker_down(self):
        """The comparison sharpens the display. It must not be able to break it."""

        calls = 0

        def writer_factory():
            nonlocal calls
            calls += 1
            if calls == 1:
                return FakeRunner()
            raise RuntimeError("writer unreachable")

        service = StorefrontService(make_runner=writer_factory, make_reader=lambda: FakeRunner())
        tracker = track(service)
        assert tracker["state"] == "delivered", "the customer still gets their tracker"
        assert "writer unreachable" in (tracker["writer_error"] or "")
        assert tracker["behind_by"] is None, "not measured, and not reported as caught up"

    def test_no_reader_configured_says_so_rather_than_looking_caught_up(self):
        service = StorefrontService(make_runner=lambda: FakeRunner(), make_reader=lambda: None)
        tracker = track(service)
        assert tracker["endpoint"] == "writer"
        assert tracker["staleness_observable"] is False
        assert "cannot show replica staleness" in tracker["endpoint_note"]

    def test_a_configured_but_unreachable_reader_is_an_error_not_a_writer_read(self):
        """Falling back would render as a perfectly caught-up replica, which is the one wrong
        answer."""

        def explode():
            raise RuntimeError("could not translate host name")

        service = StorefrontService(make_runner=lambda: FakeRunner(), make_reader=explode)
        with pytest.raises(StorefrontUnavailable, match="reader endpoint could not be reached"):
            track(service)


def test_the_reader_lane_advances_the_order_the_storefront_tracks():
    """One customer, one order. These were two constants - the storefront followed 4821 while the
    reader lane advanced order 1 - so the tracker that went stale belonged to nobody."""
    from aurora_pg_scenarios.agenteats import reader_probe

    assert reader_probe.TRACKED_ORDER == journey.JOURNEY_ORDER_ID
    assert str(journey.JOURNEY_ORDER_ID) in journey.tracker_sql()


# ---------------------------------------------------------------------------
# The plain order first, then the promotion
# ---------------------------------------------------------------------------


class TestTheBlastRadiusWidensBetweenTheFirstTwoIncidents:
    """The arc, as a property rather than as narration.

    Midweek is sick on one path: applying the promotion is slow, a plain order is not. Friday holds
    the row *every* order needs, so the plain order fails too. Same button, wider blast radius, and
    both facts fall out of which rows each mechanism touches.

    Friday used to reach neither. It locks ``inventory_reservations`` row ``CRITICAL_RESERVATION``
    and the checkout held an unrelated reservation, so a participant could inject a live connection
    storm, walk to the storefront and buy the wings in 40ms.
    """

    def test_the_stock_hold_takes_the_row_friday_protects(self):
        from aurora_pg_scenarios.agenteats.events import friday

        assert journey.JOURNEY_RESERVATION_ID == friday.CRITICAL_RESERVATION
        assert f"reservation_id = {friday.CRITICAL_RESERVATION}" in journey.HOLD_RESERVATION_SQL
        assert journey.JOURNEY_RESERVATION_ID != friday.INNOCENT_RESERVATION, (
            "the innocent session's row must stay off the customer path, or ending it would look "
            "like it fixed the customer"
        )

    def test_that_row_is_critical_under_the_generators_own_expression(self):
        """Evaluated against the emitted SQL, not restated.

        A comment claiming row 1 is critical is a comment, and restating the arithmetic in Python
        would only test the restatement. This evaluates the expression the seed actually generates,
        for the protected row and for the innocent one, so it proves the expression discriminates -
        and so changing ``CRITICAL_RESERVATION_EVERY`` cannot silently leave the protected row
        uncritical.
        """
        from aurora_pg_scenarios.agenteats import seed
        from aurora_pg_scenarios.agenteats.events import friday

        def holds_for(reservation_id: int) -> bool:
            sql = seed.critical_reservation_expr(str(reservation_id))
            # The only difference between this boolean expression and a Python one is `=`.
            return bool(eval(sql.replace("=", "==")))  # noqa: S307

        assert holds_for(seed.CRITICAL_RESERVATION) is True
        assert holds_for(friday.INNOCENT_RESERVATION) is False

    def test_midweek_spares_the_plain_order_and_friday_does_not(self):
        """One test, both halves, because the contrast is the lesson."""
        midweek_shaped = StorefrontService(
            make_runner=lambda: FakeRunner({"agenteats.order_items": 400.0})
        )
        plain = place(midweek_shaped)
        assert plain["succeeded"] is True
        assert plain["database_ms"] < 100.0, "a plain order never runs the unindexed stock check"

        friday_shaped = StorefrontService(
            make_runner=lambda: FakeRunner(
                {"inventory_reservations": 30.0}, fail_on="inventory_reservations"
            )
        )
        blocked = place(friday_shaped)
        assert blocked["succeeded"] is False
        assert blocked["failed_stage"] == "hold-reservation"
        assert "Friday" in next(
            s["exposes"] for s in blocked["stages"] if s["name"] == "hold-reservation"
        )


def test_a_plain_order_touches_neither_object_the_promotion_path_exposes():
    """Which is why applying the promotion is the exposure for Midweek and Super Bowl, and why a
    plain order still succeeds during those. The database is not "down"; it is sick on one path.

    Friday is the exception and deliberately so: it holds the reservation row the plain order also
    takes. See ``TestTheBlastRadiusWidensBetweenTheFirstTwoIncidents``.
    """
    runner = FakeRunner()
    result = place(StorefrontService(make_runner=lambda: runner))
    names = [stage["name"] for stage in result["stages"]]
    assert names == ["read-order", "hold-reservation", "order-write"]
    assert result["with_promo"] is False
    assert result["promo_code"] is None
    reads = [sql for sql in runner.executed if "SELECT" in sql.upper()]
    assert not any("agenteats.order_items" in sql for sql in reads)
    assert not any("promo_counters" in sql for sql in runner.executed)


def test_the_promotion_adds_exactly_the_two_stages_the_lanes_reach():
    result = place(StorefrontService(make_runner=lambda: FakeRunner()), with_promo=True)
    names = [stage["name"] for stage in result["stages"]]
    assert names == [
        "read-order",
        "promotion-cap",
        "redeem-promotion",
        "hold-reservation",
        "order-write",
    ]
    assert result["with_promo"] is True
    assert result["promo_code"] == journey.STOREFRONT_PROMO_CODE


def test_the_redemption_runs_before_the_reservation():
    """A promotion that fails must leave no held stock."""
    names = [n for n, _, _ in journey.stages_for(with_promo=True)]
    assert names.index("redeem-promotion") < names.index("hold-reservation")


class TestBaselinesAreKeptPerAction:
    def test_a_plain_baseline_is_not_used_for_a_promotion_order(self):
        """Otherwise the promotion's own cost is reported as the incident."""
        service = StorefrontService(make_runner=lambda: FakeRunner())
        plain = place(service)
        promo = place(service, with_promo=True)
        assert plain["captured_baseline"] is True
        assert promo["captured_baseline"] is True, "the promotion journey needs its own baseline"
        state = journey_state(service)
        # The headline pair is the promotion journey, because that is the one an incident reaches.
        assert state["with_promo"] is True
        assert state["baseline"]["with_promo"] is True
        assert state["degradation"] == 1.0, "one promotion order compared with itself"
        assert state["plain"]["baseline"]["with_promo"] is False

    def test_the_plain_journey_is_reported_beside_the_promotion_one(self):
        """Its staying fast during an incident is the point, not an omission."""
        service = StorefrontService(make_runner=lambda: FakeRunner())
        place(service)
        state = journey_state(service)
        assert state["with_promo"] is False, "no promotion order yet, so plain is the headline"
        assert state["plain"]["latest"] is not None

    def test_the_incident_is_measured_against_the_promotion_baseline(self, monkeypatch):
        # This tests which baseline is selected, not OS scheduling. A loaded runner can
        # otherwise double the 1 ms control sleeps and falsely report plain degradation.
        elapsed = 0.0

        def advance(seconds: float) -> None:
            nonlocal elapsed
            elapsed += seconds

        monkeypatch.setattr(journey, "time", SimpleNamespace(monotonic=lambda: elapsed))
        delays = {"agenteats.order_items": 0.0}
        service = StorefrontService(make_runner=lambda: FakeRunner(dict(delays), wait=advance))
        place(service)  # plain, healthy
        place(service, with_promo=True)  # promotion, healthy: the baseline
        delays["agenteats.order_items"] = 400.0  # Ops injects the missing-index incident
        service._make_runner = lambda: FakeRunner(dict(delays), wait=advance)
        place(service)  # plain: still fast
        place(service, with_promo=True)  # promotion: wears it
        state = journey_state(service)
        assert state["degradation"] > 2.5, "the promotion journey degraded"
        assert (state["plain"]["degradation"] or 1.0) < 2.0, "the plain journey did not"


def test_stage_degradation_compares_a_stage_with_itself():
    """The transport-honest view: a constant HTTP cost on both sides cancels out."""
    delays = {"agenteats.order_items": 0.0}
    service = StorefrontService(make_runner=lambda: FakeRunner(dict(delays)))
    place(service, with_promo=True)
    delays["agenteats.order_items"] = 300.0
    service._make_runner = lambda: FakeRunner(dict(delays))
    place(service, with_promo=True)
    stages = journey_state(service)["stage_degradation"]
    assert stages["promotion-cap"]["ratio"] > 10.0, "the unindexed scan is visible per stage"
    assert stages["read-order"]["ratio"] < 3.0, "the control did not move"
    assert "Midweek: the stock check with no index" in stages["promotion-cap"]["exposes"]


class TestTheBaselineIsTheFastestNotTheFirst:
    """Measured in a browser: the first promotion order read 589ms because it landed straight after
    a reset whose VACUUM and ANALYZE had evicted the buffers it then paid for, and the *incident*
    order that followed read 354ms - faster than its own baseline. A cold first click is the normal
    case for a participant, so a first-order baseline is not a baseline."""

    def _service(self, delays):
        return StorefrontService(make_runner=lambda: FakeRunner(dict(delays)))

    def test_a_cold_first_order_does_not_become_the_baseline(self):
        delays = {"agenteats.order_items": 200.0}
        service = self._service(delays)
        cold = place(service, with_promo=True)
        assert cold["captured_baseline"] is True, "the first is the best so far, by definition"
        delays["agenteats.order_items"] = 5.0
        service._make_runner = lambda: FakeRunner(dict(delays))
        warm = place(service, with_promo=True)
        assert warm["captured_baseline"] is True, "faster, so it becomes the floor"
        state = journey_state(service)
        assert state["baseline"]["database_ms"] == warm["database_ms"]
        assert state["baseline_samples"] == 2

    def test_a_slower_later_order_does_not_move_the_floor(self):
        delays = {"agenteats.order_items": 5.0}
        service = self._service(delays)
        place(service, with_promo=True)
        delays["agenteats.order_items"] = 300.0
        service._make_runner = lambda: FakeRunner(dict(delays))
        incident = place(service, with_promo=True)
        assert incident.get("captured_baseline", False) is False
        state = journey_state(service)
        assert state["degradation"] > 2.5, "the incident is measured against the healthy floor"

    def test_the_floor_only_ever_moves_down_so_no_degradation_is_invented(self):
        """If the very first order lands during an incident, a later healthy one lowers the floor.
        Nothing here can manufacture a degradation that was not measured."""
        delays = {"agenteats.order_items": 300.0}
        service = self._service(delays)
        place(service, with_promo=True)
        assert journey_state(service)["degradation"] == 1.0, "one reading compares with itself"
        delays["agenteats.order_items"] = 5.0
        service._make_runner = lambda: FakeRunner(dict(delays))
        place(service, with_promo=True)
        # The latest is now the fastest, so the ratio is 1.0 rather than a fabricated improvement.
        assert journey_state(service)["degradation"] == 1.0

    def test_a_failed_order_never_becomes_the_floor_however_fast_it_was(self):
        runner = FakeRunner(fail_on="promo_counters")
        service = StorefrontService(make_runner=lambda: runner)
        failed = place(service, with_promo=True)
        assert failed["succeeded"] is False
        assert failed.get("captured_baseline", False) is False
        assert journey_state(service)["baseline"] is None
        assert journey_state(service)["baseline_samples"] == 0


class TestTheReaderTransport:
    """The reader lane must run on the transport the backend host actually has."""

    def test_the_reader_runner_uses_the_installed_psycopg(self, monkeypatch):
        import psycopg
        from workshop_backend import storefront_service

        calls: dict[str, object] = {}

        class FakeCursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql):
                calls["sql"] = sql

            def fetchall(self):
                return [{"stage": "placed", "state": "reached"}]

        class FakeConnection:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                calls["closed"] = True
                return False

            def cursor(self):
                return FakeCursor()

        def fake_connect(**kwargs):
            calls["kwargs"] = kwargs
            return FakeConnection()

        monkeypatch.setattr(psycopg, "connect", fake_connect)
        env = {
            "AGENTEATS_WRITER_ENDPOINT": "",
            "AGENTEATS_READER_ENDPOINT": "reader.internal",
            "AGENTEATS_DATABASE": "workshop",
            "AGENTEATS_PGUSER": "workshop_admin",
            "AGENTEATS_PGPASSWORD": "secret",
        }
        rows = storefront_service._ReaderRunner(env).execute("SELECT 1")
        assert rows == [{"stage": "placed", "state": "reached"}]
        assert calls["sql"] == "SELECT 1"
        assert calls["closed"] is True
        assert calls["kwargs"]["host"] == "reader.internal"
        assert calls["kwargs"]["autocommit"] is True
        assert calls["kwargs"]["sslmode"] == "require"
        assert "statement_timeout=8000" in calls["kwargs"]["options"]
        assert calls["kwargs"]["application_name"] == "agenteats:storefront:tracker-read"
        assert "password" in calls["kwargs"]

    def test_a_complete_reader_environment_builds_the_real_runner(self, monkeypatch):
        from aurora_pg_scenarios.agenteats.reader_probe import PROBE_ENV
        from workshop_backend import storefront_service

        for name in PROBE_ENV:
            monkeypatch.setenv(name, "configured")
        reader = storefront_service.StorefrontService._default_reader()
        assert isinstance(reader, storefront_service._ReaderRunner)
        monkeypatch.delenv(storefront_service.READER_ENDPOINT_ENV)
        assert storefront_service.StorefrontService._default_reader() is None

    def test_partial_reader_configuration_cannot_silently_use_the_writer(self, monkeypatch):
        from aurora_pg_scenarios.agenteats.reader_probe import PROBE_ENV

        for name in PROBE_ENV:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("AGENTEATS_READER_ENDPOINT", "reader.internal")
        with pytest.raises(StorefrontUnavailable, match="incomplete"):
            StorefrontService._default_reader()


def test_comparison_history_is_bounded_and_evicts_all_related_state(monkeypatch):
    from workshop_backend import storefront_service

    monkeypatch.setattr(storefront_service, "MAX_COMPARISON_KEYS", 2)
    service = StorefrontService(make_runner=lambda: FakeRunner())
    for owner in ("first", "second", "third"):
        place(service, subject=owner)
    assert len(service._latest) == len(service._baselines) == len(service._samples) == 2
    assert journey_state(service, subject="first")["latest"] is None
    assert journey_state(service, subject="third")["baseline_samples"] == 1
