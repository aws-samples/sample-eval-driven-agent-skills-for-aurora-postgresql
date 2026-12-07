"""The storefront and work store's bound statements against a real PostgreSQL 18 server.

Each statement these two stores send carries participant values as ``%(name)s`` parameters.
This file runs them through ``PsycopgRunner`` (the event host's transport) on a throwaway
database, with values chosen to break a statement that pasted them into SQL text: quotes,
backslashes, percent signs, Data API and libpq placeholder shapes. It runs twice, the second
time with ``standard_conforming_strings`` off, where a backslash in an ordinary string literal
is an escape character.

The checkout's incident stages (``journey.place_order``) read seeded operational data and are
not what is under test, so they are replaced by a successful result; every statement the
storefront itself writes and reads runs for real. The RDS Data API transport is covered by
``scenarios/tests/test_data_api_runner.py`` and is not proven here.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Iterator

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("AURORA_LIVE_PG_TESTS") != "1",
    reason="the dedicated PostgreSQL 18 CI job is the only caller that opens a socket",
)

import psycopg  # noqa: E402
from aurora_pg_scenarios.agenteats import journey, schema  # noqa: E402
from aurora_pg_scenarios.psycopg_runner import PsycopgRunner  # noqa: E402
from psycopg import sql  # noqa: E402
from workshop_backend.models import CheckoutLine, CheckoutRequest  # noqa: E402
from workshop_backend.storefront_service import (  # noqa: E402
    InvalidStorefrontOrder,
    StorefrontService,
)
from workshop_backend.workshop_store import WorkshopStore  # noqa: E402

HOSTILE = "1 Main St'); DROP TABLE agenteats.storefront_orders; -- \\ \\' 50% %(x)s :x $1 é"


@pytest.fixture(params=["on", "off"], ids=["standard-strings", "backslash-escapes"])
def database(request, monkeypatch) -> Iterator[str]:
    """A fresh database with the AgentEats schema, dropped afterwards."""
    name = f"bound_statements_{secrets.token_hex(4)}"
    with psycopg.connect(dbname="postgres", autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        admin.execute(
            sql.SQL("ALTER DATABASE {} SET standard_conforming_strings = {}").format(
                sql.Identifier(name), sql.Literal(request.param)
            )
        )
    monkeypatch.setenv("PGDATABASE", name)
    runner = PsycopgRunner()
    for statement in schema.create_statements():
        runner.execute(statement)
    assert runner.execute("SHOW standard_conforming_strings") == [
        {"standard_conforming_strings": request.param}
    ]
    try:
        yield name
    finally:
        with psycopg.connect(dbname="postgres", autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def _checkout(address: str) -> CheckoutRequest:
    return CheckoutRequest(
        request_id="bound-statements-0001",
        lines=[CheckoutLine(dish_id="wings-40", qty=1), CheckoutLine(dish_id="smash-stack", qty=2)],
        address=address,
        promo_code="GAMEDAY40",
        lead_dish_id="wings-40",
    )


def test_a_checkout_keeps_hostile_text_exact_and_replays_it(database, monkeypatch) -> None:
    def journey_succeeds(_runner, *, with_promo):
        return journey.JourneyResult(
            succeeded=True, database_ms=1.0, transport="psycopg", with_promo=with_promo
        )

    monkeypatch.setattr(journey, "place_order", journey_succeeds)
    service = StorefrontService(make_runner=PsycopgRunner, make_reader=lambda: None)
    subject = "participant'a\\"

    placed = service.place_order(subject=subject, request=_checkout(HOSTILE))
    replayed = service.place_order(subject=subject, request=_checkout(HOSTILE))
    with pytest.raises(InvalidStorefrontOrder, match="different bag"):
        service.place_order(subject=subject, request=_checkout("Somewhere else"))

    assert placed["succeeded"] is True
    assert replayed == placed
    latest = service.latest_order(subject)
    assert latest is not None
    assert latest["address"] == HOSTILE
    assert latest["total"] == placed["order"]["total"] == 51.6
    assert [line["dish_id"] for line in latest["lines"]] == ["wings-40", "smash-stack"]
    assert service.latest_order("participant'a") is None, "the key is matched exactly"
    tracker = service.tracker(subject, placed["order_reference"])
    assert tracker["order"]["address"] == HOSTILE
    assert len(tracker["stages"]) == 5

    rows = PsycopgRunner().execute(
        "SELECT count(*) AS orders, min(address) AS address FROM agenteats.storefront_orders"
    )
    assert rows == [{"orders": 1, "address": HOSTILE}]


def test_a_replay_claim_and_receipt_keep_hostile_text_exact(database) -> None:
    store = WorkshopStore(PsycopgRunner)
    participant = "participant'b\\ %(x)s :x"
    replay_id = "00000000-0000-4000-8000-000000000001"
    contract = {"event_id": "midweek", "note": HOSTILE}

    store.create_replay(
        replay_id=replay_id,
        participant_key=participant,
        event_id="midweek",
        run_kind="baseline",
        scenario_contract=contract,
        scenario_fingerprint=None,
        artifact_name=HOSTILE,
        artifact_fingerprint="sha256:artifact",
        lease_owner="owner'1",
        lease_seconds=45,
    )
    active = store.get_active_replay(participant_key=participant)
    assert active is not None and active["scenario_contract"] == contract
    assert active["artifact_name"] == HOSTILE
    assert store.claim_running(
        participant_key=participant, replay_id=replay_id, lease_owner="owner'1"
    )
    assert store.renew_lease(
        participant_key=participant, replay_id=replay_id, lease_owner="owner'1", lease_seconds=60
    )
    assert not store.renew_lease(
        participant_key="participant'b", replay_id=replay_id, lease_owner="owner'1"
    ), "another participant's key never matches"

    envelope = store.complete_replay(
        participant_key=participant,
        replay_id=replay_id,
        receipt_id="00000000-0000-4000-8000-000000000002",
        event_id="midweek",
        verdict="PASS",
        receipt={"overall_verdict": "PASS", "detail": HOSTILE},
        lease_owner="owner'1",
    )

    assert envelope["detail"] == HOSTILE
    (receipt,) = store.list_receipts(participant_key=participant)
    assert receipt["detail"] == HOSTILE
    assert receipt["replay_id"] == replay_id
    replay = store.get_replay(participant_key=participant, replay_id=replay_id)
    assert replay is not None and replay["status"] == "completed"
    assert store.get_active_replay(participant_key=participant) is None
