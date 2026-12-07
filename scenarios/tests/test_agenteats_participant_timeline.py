"""The participant order's own timeline is scheduled rows, written from the order's placed_at."""

import re

from aurora_pg_scenarios.agenteats import journey
from aurora_pg_scenarios.agenteats.schema import ORDER_STATES


def test_the_five_stages_are_operational_states_in_lifecycle_order() -> None:
    states = [state for _, state, _ in journey.PARTICIPANT_ORDER_STAGES]
    assert states == ["checkout", "confirmed", "cooking", "courier", "delivered"]
    assert all(state in ORDER_STATES for state in states)
    assert [stage for stage, _, _ in journey.PARTICIPANT_ORDER_STAGES] == [1, 2, 3, 4, 5]


def test_checkout_writes_one_orders_timeline_from_its_stored_placed_at() -> None:
    sql = journey.participant_timeline_sql(7)
    assert "INSERT INTO agenteats.storefront_order_status" in sql
    assert "o.placed_at + s.delay" in sql, "timed from the stored column, not a re-parsed string"
    assert "WHERE o.storefront_order_id = 7" in sql
    assert "NOT EXISTS" not in sql
    assert "ON CONFLICT (storefront_order_id, stage) DO NOTHING" in sql
    delays = re.findall(r"\((\d), '([a-z]+)', interval '([^']+)'\)", sql)
    assert delays == [
        ("1", "checkout", "0 seconds"),
        ("2", "confirmed", "45 seconds"),
        ("3", "cooking", "3 minutes"),
        ("4", "courier", "9 minutes"),
        ("5", "delivered", "16 minutes"),
    ]


def test_the_upgrade_backfill_touches_only_orders_without_a_timeline() -> None:
    sql = journey.participant_timeline_sql()
    assert "NOT EXISTS" in sql
    assert "s.storefront_order_id = o.storefront_order_id" in sql
    assert "ON CONFLICT (storefront_order_id, stage) DO NOTHING" in sql
    assert "storefront_order_id =" not in sql.split("NOT EXISTS")[0]
    assert "orders" not in sql.replace("storefront_orders", ""), "the seeded tables are not read"
