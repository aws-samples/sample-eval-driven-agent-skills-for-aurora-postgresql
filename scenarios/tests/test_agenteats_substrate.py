"""The live runtime's substrate: held sessions, the mutable slice, evidence records.

Three modules that every event stands on, tested without a database or an AWS call.
The properties here are the ones whose failure is silent and expensive: a half-started
session holder that leaves a backend holding locks, a reset that quietly rewrites two
million rows of settled history, an evidence record that reports a stale reading as
current.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import pytest
from aurora_pg_scenarios.agenteats import ownership, sessions
from aurora_pg_scenarios.agenteats.evidence import (
    EvidenceBundle,
    EvidenceRecord,
    EvidenceSource,
)
from aurora_pg_scenarios.agenteats.scale import get_profile
from aurora_pg_scenarios.agenteats.scenario_state import (
    IMMUTABLE_TABLES,
    MUTABLE_TABLES,
    PERSISTENT_PARTICIPANT_TABLES,
    base_dataset_probe,
    maintenance_statements,
    mutable_row_estimate,
    restore_block,
    restore_statements,
)
from aurora_pg_scenarios.agenteats.schema import (
    SCHEMA,
    TABLES,
    create_statements,
    expected_indexes,
    index_statements,
)
from aurora_pg_scenarios.agenteats.seed import (
    PROMOTED_SKU,
    analyze_statements,
    cart_high_water,
    expected_counts,
    seed_statements,
)
from aurora_pg_scenarios.agenteats.sessions import SessionHolder, SessionPool, held

# ---------------------------------------------------------------------------
# A fake Data API client. Records calls; fails on demand.
# ---------------------------------------------------------------------------


class FakeDataApi:
    """Enough of the RDS Data API to drive a session holder.

    Returns a PID from ``pg_backend_pid`` so a test can assert the holder reports what
    the *server* said rather than anything it chose, and refuses any statement whose
    text matches ``fail_on`` so the all-or-nothing paths can be exercised.
    """

    def __init__(self, pid: int = 4242, fail_on: str | None = None) -> None:
        self.pid = pid
        self.fail_on = fail_on
        self.statements: list[str] = []
        self.begun = 0
        self.rolled_back: list[str] = []

    def begin_transaction(self, **_kwargs: object) -> dict:
        self.begun += 1
        return {"transactionId": f"txn-{self.begun}"}

    def execute_statement(self, *, sql: str, **_kwargs: object) -> dict:
        self.statements.append(sql)
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError(f"refused: {self.fail_on}")
        if "pg_backend_pid" in sql:
            return {"formattedRecords": json.dumps([{"pid": self.pid, "backend_xmin": "12345"}])}
        return {"formattedRecords": json.dumps([])}

    def rollback_transaction(self, *, transactionId: str, **_kwargs: object) -> dict:
        self.rolled_back.append(transactionId)
        return {}


def _holder(
    client: FakeDataApi,
    role: str = ownership.ROLE_SAFE_A,
    *,
    setup: Sequence[str] = (),
    isolation: str | None = None,
) -> SessionHolder:
    return SessionHolder(
        "friday",
        role,
        client=client,
        keepalive_seconds=3600.0,
        setup=setup,
        isolation=isolation,
    )


# ---------------------------------------------------------------------------
# sessions.py
# ---------------------------------------------------------------------------


def test_a_holder_can_be_described_without_cluster_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Naming five roles must not require an AWS account.

    Regression: settings were resolved in ``__init__``, so ``build_pool()`` raised on
    any machine without the Data API environment - which made the shape of an incident
    undescribable to a test or to the UI.
    """
    for name in ("AURORA_CLUSTER_ARN", "AURORA_SECRET_ARN", "AURORA_DATABASE"):
        monkeypatch.delenv(name, raising=False)
    pool = SessionPool("friday")
    pool.add(ownership.ROLE_PROTECTED, setup=["SELECT 1"])
    assert pool.holders[0].tag == "agenteats:friday:protected-write-path"


def test_a_role_that_is_not_kebab_case_is_refused_at_construction() -> None:
    """The role is interpolated into a SET statement on a live backend."""
    with pytest.raises(ValueError, match="must be lowercase kebab-case"):
        SessionHolder("friday", "safe'; DROP TABLE orders --", client=FakeDataApi())


def test_start_tags_the_backend_then_establishes_the_role_then_reads_the_pid() -> None:
    """Order matters: the tag has to be on the backend before the role's work runs."""
    client = FakeDataApi(pid=777)
    holder = _holder(client, setup=["UPDATE agenteats.orders SET state = 'checkout'"])
    session = holder.start()

    assert (
        client.statements[0] == "SET LOCAL application_name = 'agenteats:friday:safe-candidate-a'"
    )
    assert "UPDATE" in client.statements[1]
    assert "pg_backend_pid" in client.statements[2]
    assert session.pid == 777
    holder.stop()


def test_backend_xmin_is_cast_to_text_because_the_data_api_cannot_serialise_xid() -> None:
    client = FakeDataApi()
    holder = _holder(client)
    holder.start()
    probe = next(sql for sql in client.statements if "pg_backend_pid" in sql)
    assert "backend_xmin::text" in probe
    holder.stop()


def test_a_failed_setup_rolls_the_transaction_back_rather_than_leaving_a_holder() -> None:
    """A half-started holder is an idle backend holding locks, and it wedges the next
    inject and every reset after that.

    Restore first: the same holder with a setup statement that succeeds leaves nothing
    rolled back, which proves the rollback below is caused by the failure.
    """
    ok = FakeDataApi()
    _holder(ok, setup=["SELECT 1"]).start()
    assert ok.rolled_back == []

    failing = FakeDataApi(fail_on="UPDATE")
    holder = _holder(failing, setup=["UPDATE agenteats.orders SET state = 'x'"])
    with pytest.raises(RuntimeError, match="refused"):
        holder.start()
    assert failing.rolled_back == ["txn-1"]
    assert holder.session is None


def test_a_pool_that_cannot_start_every_holder_starts_none_of_them() -> None:
    clients = [FakeDataApi(pid=1), FakeDataApi(pid=2, fail_on="BOOM")]
    pool = SessionPool("friday")
    pool.add(ownership.ROLE_SAFE_A, client=clients[0], setup=["SELECT 1"])
    pool.add(ownership.ROLE_SAFE_B, client=clients[1], setup=["BOOM"])

    with pytest.raises(RuntimeError):
        pool.start()
    # The first holder started successfully and must still have been released.
    assert clients[0].rolled_back == ["txn-1"]
    assert pool.sessions == []


def test_stopping_a_pool_twice_is_not_an_error() -> None:
    """A participant will press reset twice, and a finally block will run after one."""
    client = FakeDataApi()
    pool = SessionPool("friday")
    pool.add(ownership.ROLE_SAFE_A, client=client, setup=["SELECT 1"])
    pool.start()
    pool.stop()
    pool.stop()
    assert client.rolled_back == ["txn-1"]


def test_the_held_context_manager_releases_on_the_way_out_of_an_exception() -> None:
    client = FakeDataApi()
    pool = SessionPool("friday")
    pool.add(ownership.ROLE_SAFE_A, client=client, setup=["SELECT 1"])
    with pytest.raises(ZeroDivisionError), held(pool):
        raise ZeroDivisionError
    assert client.rolled_back == ["txn-1"]


def test_terminability_is_a_property_of_the_role_and_not_of_the_pid() -> None:
    safe = _holder(FakeDataApi(pid=10), ownership.ROLE_SAFE_A).start()
    protected = _holder(FakeDataApi(pid=11), ownership.ROLE_PROTECTED).start()
    assert safe.terminable is True
    assert protected.terminable is False


def test_the_pool_reports_the_runtime_pid_per_role() -> None:
    pool = SessionPool("friday")
    pool.add(ownership.ROLE_SAFE_A, client=FakeDataApi(pid=21), setup=["SELECT 1"])
    pool.add(ownership.ROLE_SAFE_B, client=FakeDataApi(pid=22), setup=["SELECT 1"])
    pool.start()
    assert pool.pids == {ownership.ROLE_SAFE_A: 21, ownership.ROLE_SAFE_B: 22}
    assert pool.by_role(ownership.ROLE_SAFE_B) is not None
    assert pool.by_role(ownership.ROLE_PROTECTED) is None
    pool.stop()


# ---------------------------------------------------------------------------
# scenario_state.py: the mutable slice
# ---------------------------------------------------------------------------


def test_every_table_has_exactly_one_reset_ownership_class() -> None:
    """A table in two classes has ambiguous reset semantics; an unclassified table has none."""
    classes = [
        set(MUTABLE_TABLES),
        set(IMMUTABLE_TABLES),
        set(PERSISTENT_PARTICIPANT_TABLES),
    ]
    assert all(
        left.isdisjoint(right)
        for index, left in enumerate(classes)
        for right in classes[index + 1 :]
    )
    assert set().union(*classes) == set(TABLES)


def test_the_restore_touches_no_immutable_table() -> None:
    """2.3M rows of settled history are why a rerun costs a moment instead of a break."""
    sql = restore_block(get_profile("workshop"))
    for table in IMMUTABLE_TABLES:
        assert f"{SCHEMA}.{table}" not in sql, table


def test_the_restore_covers_every_mutable_table() -> None:
    restored = {statement.table for statement in restore_statements(get_profile("dev"))}
    assert restored == set(MUTABLE_TABLES)


def test_replay_restore_preserves_participant_owned_rows() -> None:
    """Replay repairs scenario residue without deleting the customer's real order."""
    sql = restore_block(get_profile("workshop"))
    for table in PERSISTENT_PARTICIPANT_TABLES:
        assert f"{SCHEMA}.{table}" not in sql


def test_the_orders_restore_is_bounded_to_the_active_cohort() -> None:
    """Recomputing 2M settled orders would defeat the whole separation."""
    profile = get_profile("workshop")
    orders = next(s for s in restore_statements(profile) if s.table == "orders")
    assert f"order_id <= {profile.active_orders}" in orders.sql
    assert profile.active_orders < profile.total_orders


def test_the_status_history_restore_deletes_only_what_a_run_appended() -> None:
    profile = get_profile("workshop")
    high_water = profile.total_orders * profile.status_events_per_order
    history = next(s for s in restore_statements(profile) if s.table == "order_status_history")
    assert f"status_id > {high_water}" in history.sql


def test_the_status_history_restore_also_clears_the_churn_marker() -> None:
    """Deleting appended rows is half a reset, because the marker sits *below* the mark.

    The vacuum lane stamps `note` on rows it churns, and those rows are seeded rows, so the
    id-bounded DELETE never reached them. The marker survived every reset. It read as
    harmless because the churn window is a deterministic 40,000 rows and `churned_rows`
    therefore came out the same either way, which is the actual defect: a count that is
    identical whether or not this run churned anything cannot witness its own injection.
    """
    history = next(
        s for s in restore_statements(get_profile("workshop")) if s.table == "order_status_history"
    )
    assert "SET note = NULL" in history.sql
    assert "note IS NOT NULL" in history.sql


def test_the_churn_marker_restore_is_not_bounded_to_one_events_window() -> None:
    """Bounding it to a constant the vacuum lane happens to use today would reintroduce
    the same class of silent failure the moment that lane changed its window."""
    profile = get_profile("workshop")
    history = next(s for s in restore_statements(profile) if s.table == "order_status_history")
    marker_clause = history.sql.split("SET note = NULL", 1)[1]
    churn_window = profile.total_status_events // 35
    assert str(churn_window) not in marker_clause
    assert "status_id" not in marker_clause


def test_the_restore_block_is_one_atomic_statement() -> None:
    """Five separate calls cost ~1.5s of overhead, and a half-applied reset leaves
    exactly the dirty state the reset exists to clear."""
    profile = get_profile("dev")
    block = restore_block(profile)
    assert block.startswith("DO $restore$")
    for statement in restore_statements(profile):
        assert statement.sql in block


def test_the_mutable_slice_is_a_small_fraction_of_the_population() -> None:
    """The argument for the design, asserted rather than claimed."""
    profile = get_profile("workshop")
    assert mutable_row_estimate(profile) < profile.estimated_rows * 0.05


def test_the_cart_restore_bounds_itself_to_the_rush_it_is_undoing() -> None:
    """The rows half. The statistics half moved to maintenance_statements, after the
    vacuum, because analyzing before reclaiming produced a 2x-wrong baseline."""
    profile = get_profile("workshop")
    cart = next(s for s in restore_statements(profile) if s.table == "cart_items")
    assert f"cart_item_id > {cart_high_water(profile)}" in cart.sql
    assert "ANALYZE" not in cart.sql.upper()


def test_the_reset_reclaims_the_table_nothing_else_will() -> None:
    """The leak this exists to stop, asserted rather than trusted.

    Variant B's rush inserts `cart_rows` lines and its drain deletes them, and `cart_items`
    is the one table with autovacuum disabled - on purpose, so nothing refreshes the stale
    statistics. So nothing reclaimed the dead tuples either. Measured: 235MB -> 239MB ->
    243MB across two consecutive cycles against a fresh size of about 5MB, and the
    known-good plan is a sequential scan of exactly this relation.
    """
    assert any("cart_items" in sql for sql in maintenance_statements())
    assert any(sql.startswith("VACUUM ") for sql in maintenance_statements())


def test_the_statistics_are_analyzed_only_after_the_table_is_reclaimed() -> None:
    """Order is the whole fix, not a detail.

    ANALYZE estimates live rows by sampling pages. Run in the same transaction that just
    deleted 50,000 rush rows, it samples a table still full of dead tuples: measured, the
    planner left every reset believing cart_items held 25,072 rows against a true 50,050,
    a 2x underestimate in the one scenario whose subject is planner estimates. Reclaiming
    first gives reltuples 50,050 exactly.
    """
    statements = maintenance_statements()
    vacuum = next(i for i, sql in enumerate(statements) if sql.startswith("VACUUM "))
    analyze = next(i for i, sql in enumerate(statements) if sql.startswith("ANALYZE "))
    assert vacuum < analyze
    assert "cart_items" in statements[vacuum]
    assert "cart_items" in statements[analyze]


def test_the_reset_still_puts_the_statistics_back() -> None:
    """Moving the ANALYZE must not lose it.

    Variant B's fault *is* the statistics, so a reset that drops the rush rows and leaves
    the statistics describing them hands the next run a live plan regression nobody
    injected - and it would pass every row-count check on the way.
    """
    assert any(sql.startswith(f"ANALYZE {SCHEMA}.cart_items") for sql in maintenance_statements())


def test_maintenance_stays_out_of_the_restore_block() -> None:
    """VACUUM cannot run inside a transaction, and the restore block is one.

    Folding it in would not merely be untidy: the whole reset would raise, so every cycle
    would fail at reset rather than leaking quietly.
    """
    block = restore_block(get_profile("workshop"))
    assert "VACUUM" not in block.upper()
    for sql in maintenance_statements():
        assert sql not in block


def test_the_cart_high_water_mark_is_the_last_id_the_generator_produces() -> None:
    """Off by one here means a reset either keeps a rush row or deletes a seeded one."""
    profile = get_profile("dev")
    inserts = [s for s in seed_statements(profile, seed=8871) if s.table == "cart_items"]
    assert sum(s.rows for s in inserts) == profile.total_cart_rows
    assert cart_high_water(profile) == profile.total_cart_rows


def test_the_promoted_sku_is_held_out_of_the_cart_background() -> None:
    """The regression is a ratio, so the tail count has to be exact.

    A background generator that emitted a few hundred more promoted lines would blur
    the estimate error the readiness assertion measures.
    """
    profile = get_profile("workshop")
    inserts = [s for s in seed_statements(profile, seed=8871) if s.table == "cart_items"]
    hot = [s for s in inserts if f"'{PROMOTED_SKU}'" in s.sql]
    background = [s for s in inserts if f"'{PROMOTED_SKU}'" not in s.sql]
    assert sum(s.rows for s in hot) == profile.cart_hot_rows
    assert sum(s.rows for s in background) == profile.cart_rows
    # SKU-2..SKU-N, so the promoted SKU cannot be generated by the background.
    assert PROMOTED_SKU == "SKU-1"
    for statement in background:
        assert "'SKU-' || (2 + " in statement.sql


def test_the_cart_table_is_the_only_one_with_autovacuum_disabled() -> None:
    """A mechanism about stale statistics cannot have a worker refreshing them, and
    every other table must keep Aurora's defaults."""
    ddl = " ".join(create_statements())
    assert ddl.count("autovacuum_enabled = false") == 2  # the CREATE and the ALTER
    for table in TABLES:
        if table != "cart_items":
            assert f"{SCHEMA}.{table} SET (autovacuum_enabled" not in ddl


def test_cart_items_gets_no_index_beyond_its_primary_key() -> None:
    """Measured: both plans reach `cart_items` by sequential scan, so an index on it
    would not speed either one - it would give the planner a third option and change
    which regression is being taught."""
    assert not any("cart_items" in statement for statement in index_statements())


def test_analyze_covers_the_table_whose_statistics_nothing_else_will_refresh() -> None:
    assert f"ANALYZE {SCHEMA}.cart_items" in analyze_statements()


def test_expected_counts_names_every_table_in_the_schema() -> None:
    """A table added to the schema and forgotten here is a table the verifier does not
    check, and the population would look complete while one of them was empty."""
    assert set(expected_counts(get_profile("dev"))) == set(TABLES)


def test_storefront_orders_are_owned_schema_tables_but_persist_across_replay() -> None:
    ddl = " ".join(create_statements())
    indexes = " ".join(index_statements())
    restore = restore_block(get_profile("workshop"))
    for table in ("storefront_orders", "storefront_order_items", "storefront_order_status"):
        assert f"CREATE TABLE IF NOT EXISTS agenteats.{table}" in ddl
        assert table in PERSISTENT_PARTICIPANT_TABLES
        assert table in TABLES
        assert table not in MUTABLE_TABLES
        assert f"agenteats.{table}" not in restore
    # The timeline's key is unique because the participant backfill upserts on it. A plain
    # index of the same two columns is what a stale cluster had, and it failed every
    # checkout with 42P10, so this asserts the constraint rather than merely an index.
    assert "CREATE UNIQUE INDEX IF NOT EXISTS storefront_order_status_order_stage_uq" in ddl
    assert "(storefront_order_id, stage)" in ddl
    assert expected_indexes()["storefront_order_status_order_stage_uq"] is True
    assert "storefront_order_status_order_idx" not in indexes


def test_the_participant_order_timeline_is_scheduled_rows_not_a_clock() -> None:
    """The storefront tracker reads stages whose `noted_at` has passed. Every stage is a row
    written at checkout, so the table needs the stage order and the scheduled time and
    nothing that would let a client invent one."""
    ddl = next(s for s in create_statements() if "storefront_order_status (" in s)
    for column in ("storefront_order_id", "stage", "state", "noted_at"):
        assert f"{column} " in ddl
    assert "NOT NULL" in ddl.split("noted_at", 1)[1]


def test_workshop_replay_receipts_are_persistent_participant_state() -> None:
    ddl = " ".join(create_statements())
    indexes = " ".join(index_statements())
    for table in ("workshop_replay_runs", "workshop_proof_receipts"):
        assert f"CREATE TABLE IF NOT EXISTS agenteats.{table}" in ddl
        assert table in PERSISTENT_PARTICIPANT_TABLES
        assert f"agenteats.{table}" not in restore_block(get_profile("workshop"))
    assert "workshop_replay_runs_participant_idx" in indexes
    assert "workshop_replay_runs_one_active_participant_idx" in indexes
    assert "WHERE status IN ('queued', 'running')" in indexes
    assert "workshop_proof_receipts_participant_idx" in indexes


def test_workshop_replay_schema_requires_durable_leases_and_recovers_legacy_claims() -> None:
    ddl = " ".join(create_statements())
    for column in ("lease_owner", "lease_expires_at", "heartbeat_at"):
        assert column in ddl
        assert f"ADD COLUMN IF NOT EXISTS {column}" in ddl
    assert "workshop_replay_runs_active_lease_check" in ddl
    assert "status NOT IN ('queued', 'running')" in ddl
    assert "SET status = 'inconclusive'" in ddl
    assert "failure_class = 'interrupted_replay'" in ddl
    assert "lease_owner IS NULL" in ddl
    assert "lease_expires_at IS NULL" in ddl
    assert "heartbeat_at IS NULL" in ddl


def test_the_base_probe_counts_the_immutable_tables_and_nothing_else() -> None:
    probe = base_dataset_probe()
    for table in IMMUTABLE_TABLES:
        assert f"{SCHEMA}.{table}" in probe
    for table in MUTABLE_TABLES + PERSISTENT_PARTICIPANT_TABLES:
        assert f"{SCHEMA}.{table}" not in probe


# ---------------------------------------------------------------------------
# evidence.py
# ---------------------------------------------------------------------------


def _record(identity: str, *, mechanism: str = "connection-storm", max_age: float | None = None):
    return EvidenceRecord(
        scenario="friday",
        variant="A",
        mechanism=mechanism,
        source=EvidenceSource.CATALOG_PROBE,
        identity=identity,
        facts={"n": 1},
        captured_at=1000.0,
        max_age_seconds=max_age,
    )


def test_a_fact_with_no_stated_requirement_does_not_expire_on_its_own() -> None:
    assert _record("plan").fresh(now=1_000_000.0) is True


def test_freshness_is_decided_at_the_boundary_it_states() -> None:
    record = _record("census", max_age=30.0)
    assert record.fresh(now=1030.0) is True
    assert record.fresh(now=1030.1) is False


def test_the_bundle_keeps_source_ownership_rather_than_flattening_it() -> None:
    """A backend_xmin reading is a catalog probe and reader lag is an Aurora metric.
    Merging them would send an attendee to the wrong console."""
    bundle = EvidenceBundle("superbowl")
    bundle.add(_record("horizon-holder", mechanism="vacuum-horizon"))
    bundle.add(
        EvidenceRecord(
            scenario="superbowl",
            variant="C",
            mechanism="reader-staleness",
            source=EvidenceSource.AURORA_METRICS,
            identity="replica-lag",
            facts={"ms": 4200},
        )
    )
    assert bundle.sources == {EvidenceSource.CATALOG_PROBE, EvidenceSource.AURORA_METRICS}


def test_the_bundle_holds_several_records_per_mechanism() -> None:
    """The compound event needs this; a dict keyed by mechanism would lose it."""
    bundle = EvidenceBundle("friday")
    bundle.add(_record("session-census"))
    bundle.add(_record("lock-waiters"))
    bundle.add(_record("top-sql", mechanism="analytic-statement"))
    assert len(bundle.by_mechanism("connection-storm")) == 2
    assert bundle.mechanisms == ["connection-storm", "analytic-statement"]
    assert bundle.by_identity("lock-waiters") is not None
    assert bundle.by_identity("absent") is None


def test_stale_lists_only_the_records_that_stated_a_requirement_and_missed_it() -> None:
    bundle = EvidenceBundle("friday")
    bundle.add(_record("census", max_age=30.0))
    bundle.add(_record("plan"))
    assert [r.identity for r in bundle.stale(now=1100.0)] == ["census"]
    assert bundle.stale(now=1010.0) == []


def test_a_holder_needs_no_data_api_settings_when_a_transport_is_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Held sessions must not be Data-API-only, and this is why.

    The reader-staleness lane is psycopg-only, because the Data API has no reader routing. Held
    sessions were Data-API-only. So the compound event - a pinned snapshot, a stalled counter row
    *and* a saturated replica at once - could not run on any single transport, and the first live
    attempt failed on missing ARNs before lane A had even started.
    """
    for name in ("AURORA_CLUSTER_ARN", "AURORA_SECRET_ARN", "AURORA_DATABASE"):
        monkeypatch.delenv(name, raising=False)

    client = FakeDataApi(pid=909)
    monkeypatch.setattr(sessions, "SESSION_CLIENT_FACTORY", lambda: client)
    holder = SessionHolder("superbowl", ownership.ROLE_HORIZON_HOLDER, setup=["SELECT 1"])
    session = holder.start()
    assert session.pid == 909
    holder.stop()


def test_without_a_transport_a_holder_still_requires_the_data_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The restore half: the default is unchanged, so the participant runtime is untouched."""
    for name in ("AURORA_CLUSTER_ARN", "AURORA_SECRET_ARN", "AURORA_DATABASE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sessions, "SESSION_CLIENT_FACTORY", None)
    holder = SessionHolder("superbowl", ownership.ROLE_HORIZON_HOLDER, setup=["SELECT 1"])
    with pytest.raises(Exception, match="missing required settings"):
        holder.start()
