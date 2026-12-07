from pathlib import Path

from aurora_pg_scenarios.agenteats.preflight import build_checks
from aurora_pg_scenarios.agenteats.schema import TABLES


class Runner:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, _sql):
        return self.rows


def probe(name, rows):
    checks = build_checks(Runner(rows), skills_root=Path("/nonexistent"), env={})
    return next(check for check in checks if check.name == name).probe()


def test_unrelated_tables_cannot_replace_a_required_table():
    rows = [{"table_name": name} for name in TABLES if name != "storefront_orders"]
    rows.append({"table_name": "unrelated"})
    result = probe("agenteats-schema", rows)
    assert not result.ok
    assert "storefront_orders" in result.detail


def test_seed_readiness_requires_more_than_orders():
    result = probe("seeded-dataset", [{"table_name": "orders", "populated": True}])
    assert not result.ok
    assert "promo_counters" in result.detail


def test_seed_readiness_rejects_an_empty_restored_table():
    names = (
        "customers",
        "restaurants",
        "couriers",
        "orders",
        "order_items",
        "order_status_history",
        "inventory_reservations",
        "promo_counters",
        "cart_items",
    )
    rows = [{"table_name": name, "populated": "t"} for name in names]
    assert probe("seeded-dataset", rows).ok
    rows[0]["populated"] = "f"
    assert not probe("seeded-dataset", rows).ok
