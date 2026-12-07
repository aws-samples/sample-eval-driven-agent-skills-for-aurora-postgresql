"""The bounded checkout workload connects through psycopg 3 under a named role."""

from __future__ import annotations

import sys
import types

import pytest
from aurora_pg_scenarios.agenteats import checkout, ownership

ENV = {
    "AGENTEATS_WRITER_ENDPOINT": "writer.example.internal",
    "AGENTEATS_DATABASE": "workshop",
    "AGENTEATS_PGUSER": "app",
    "AGENTEATS_PGPASSWORD": "secret",
}


class _Conn:
    def __init__(self, **kwargs: object) -> None:
        self.kwargs = kwargs
        self.autocommit = True

    def close(self) -> None:
        pass


def _fake_psycopg(monkeypatch: pytest.MonkeyPatch) -> list[_Conn]:
    made: list[_Conn] = []
    module = types.ModuleType("psycopg")

    def connect(**kwargs: object) -> _Conn:
        conn = _Conn(**kwargs)
        made.append(conn)
        return conn

    module.connect = connect  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psycopg", module)
    return made


def test_the_workload_connects_through_psycopg_three_with_its_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made = _fake_psycopg(monkeypatch)
    load = checkout.CheckoutWorkload(ENV, scenario="midweek", role=ownership.ROLE_PROMO_CHECKOUT)
    conn = load._connect()
    assert made == [conn]
    assert conn.kwargs["host"] == "writer.example.internal"
    assert conn.kwargs["dbname"] == "workshop"
    assert conn.kwargs["application_name"] == "agenteats:midweek:promo-checkout"
    assert conn.autocommit is False


def test_the_default_role_is_the_ambient_workload(monkeypatch: pytest.MonkeyPatch) -> None:
    made = _fake_psycopg(monkeypatch)
    checkout.CheckoutWorkload(ENV, scenario="midweek")._connect()
    assert made[0].kwargs["application_name"] == ownership.tag("midweek", ownership.ROLE_WORKLOAD)


def test_the_module_no_longer_imports_psycopg_two() -> None:
    import inspect

    assert "psycopg2" not in inspect.getsource(checkout)


def test_the_analytics_workload_is_gone() -> None:
    assert not hasattr(checkout, "AnalyticsWorkload")
