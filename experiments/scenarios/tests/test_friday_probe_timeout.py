"""Friday has two checkout timeout paths, and each fails with its own SQLSTATE.

The participant's own order (``live friday checkout``, **Try order again**) is
``probe_checkout``: one psycopg connection with ``SET LOCAL statement_timeout = 25000`` and
no client socket timeout, so a held row lock ends it with SQLSTATE ``57014`` after the
25-second bound. The background Java checkout workers send the same 25 seconds as a startup
parameter, but their 20-second socket timeout fires first and they fail with ``08006`` after
about 20 seconds (``test_friday_containment.py`` pins that order).
"""

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import friday_runtime as runtime  # noqa: E402
from test_friday_containment import socket_timeout_seconds  # noqa: E402
from test_friday_live_runtime import seeded  # noqa: E402,F401

LIVE = os.environ.get("AURORA_LIVE_PG_TESTS") == "1"
SHORT_TIMEOUT_MS = 600


def test_the_probe_waits_for_the_25_second_bound_the_workers_never_reach():
    assert runtime.CHECKOUT_TIMEOUT_MS == 25_000
    assert socket_timeout_seconds() == 20
    assert socket_timeout_seconds() < runtime.CHECKOUT_TIMEOUT_MS / 1000


@pytest.mark.skipif(not LIVE, reason="needs AURORA_LIVE_PG_TESTS=1 and a PostgreSQL 18")
def test_a_probe_behind_a_held_row_lock_fails_with_the_statement_timeout(request, monkeypatch):
    import psycopg

    run = request.getfixturevalue("seeded")

    monkeypatch.setattr(runtime, "CHECKOUT_TIMEOUT_MS", SHORT_TIMEOUT_MS)
    holder = psycopg.connect(autocommit=False)
    try:
        holder.execute(
            "UPDATE weekend.merchants SET open_orders = open_orders + 1 "
            "WHERE run_id = %s AND merchant_id = %s",
            (run.run_id, runtime.RESTAURANT),
        )
        started = time.monotonic()
        probe = run.probe_checkout()
        waited = time.monotonic() - started
    finally:
        holder.rollback()
        holder.close()
    assert probe["outcome"] == "ERROR"
    assert probe["sqlstate"] == "57014"
    assert probe["database_order_ids"] == []
    assert waited >= SHORT_TIMEOUT_MS / 1000 * 0.8
