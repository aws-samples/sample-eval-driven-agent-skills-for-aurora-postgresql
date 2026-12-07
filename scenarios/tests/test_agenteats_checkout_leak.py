"""The checkout-leak mechanism, tested for the properties that keep it honest.

These are the offline guards. The live proof is in
``docs/evidence/friday-connection-storm-proof-2026-09-05.json``; what is checked here is the set
of things that could silently stop being true and would turn a measured incident back into a
story.
"""

from __future__ import annotations

import ast
import inspect

import pytest
from aurora_pg_scenarios.agenteats import checkout_leak as leak
from aurora_pg_scenarios.agenteats import checkout_telemetry as telem
from aurora_pg_scenarios.agenteats import ownership


def _docstrings(tree: ast.AST) -> set[int]:
    """Ids of the Constant nodes that are docstrings, so prose can be excluded from code checks."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            body = getattr(node, "body", [])
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                out.add(id(body[0].value))
    return out


def code_strings(module) -> list[str]:
    """Every string literal the module actually uses, excluding docstrings.

    Docstrings have to be excluded or these checks match their own warnings. Both of the first two
    tests in this file failed that way: the module docstring names ``pg_sleep()`` as the thing it must
    never do, and a comment names ``pool_saturated`` for the same reason.
    """
    tree = ast.parse(inspect.getsource(module))
    skip = _docstrings(tree)
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip
    ]


def identifiers(module) -> set[str]:
    """Names the module defines or references. Comments and docstrings cannot reach this."""
    tree = ast.parse(inspect.getsource(module))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.keyword) and node.arg:
            names.add(node.arg)
    return names


class TestTheWaitIsClientSide:
    """The diagnosis rests on the backend waiting for its client, not for the database.

    ``pg_sleep()`` would make the backend *active* on a timer. That is a different incident with a
    different fix, it would show ``wait_event_type='Timeout'``, and a participant taught to look for
    it would learn the wrong thing.
    """

    def test_no_module_in_the_mechanism_asks_the_server_to_sleep(self):
        for module in (leak, telem):
            offenders = [s for s in code_strings(module) if "pg_sleep" in s.lower()]
            assert offenders == [], f"{module.__name__} must not park a backend server-side"

    def test_the_held_transaction_does_real_work_before_it_waits(self):
        """A transaction that only ran BEGIN holds no lock and is assigned no xid, so terminating it
        would abort nothing and the whole legitimate-versus-leaked distinction would collapse."""
        source = inspect.getsource(leak.CheckoutLeak._open)
        assert "UPDATE" in source and "inventory_reservations" in source
        assert "pg_backend_pid" in source, "the runtime pid has to be read back, never assumed"


class TestSaturationIsServerEnforced:
    def test_the_budget_is_read_from_the_catalog_not_from_configuration(self):
        sql = leak.role_budget_sql()
        assert "pg_roles" in sql and "rolconnlimit" in sql
        assert "pg_stat_activity" in sql, "the limit and its usage must come from one statement"

    def test_the_harness_never_answers_the_saturation_question(self):
        """No module here may expose a saturation verdict. The specialist has to read the limit, count
        the sessions, and try a connection.

        Checked against identifiers and string literals rather than raw source, because a comment
        naming the forbidden thing is the module explaining itself, not doing it.
        """
        banned = ("pool_saturated", "is_saturated", "saturated", "connection_leak_detected")
        for module in (leak, telem):
            names = {n.lower() for n in identifiers(module)}
            literals = {s.lower() for s in code_strings(module)}
            for word in banned:
                assert not any(word in n for n in names), (
                    f"{module.__name__} defines {word!r}, which hands over the conclusion"
                )
                assert not any(word in s for s in literals), (
                    f"{module.__name__} emits {word!r}, which hands over the conclusion"
                )

    def test_a_refusal_is_matched_on_the_servers_own_wording(self):
        """ "the cluster is unreachable" and "this role is at its limit" are different incidents."""
        budget = leak.AdmissionOutcome(
            admitted=False,
            elapsed_ms=16.0,
            error='OperationalError: FATAL:  too many connections for role "agenteats_checkout"',
        )
        network = leak.AdmissionOutcome(
            admitted=False, elapsed_ms=10000.0, error="OperationalError: timeout expired"
        )
        assert budget.refused_for_budget is True
        assert network.refused_for_budget is False, (
            "a network failure is not a successful injection"
        )

    def test_an_admitted_connection_is_never_a_budget_refusal(self):
        assert leak.AdmissionOutcome(admitted=True, elapsed_ms=17.0).refused_for_budget is False


class TestTheCensusReadsWhatDecidesTheDiagnosis:
    @pytest.mark.parametrize(
        "column",
        [
            "state",
            "wait_event_type",
            "wait_event",
            "backend_start",
            "xact_start",
            "backend_xid",
            "state_change",
            "xact_age",
        ],
    )
    def test_the_census_selects_it(self, column):
        assert column in leak.session_census_sql()

    def test_ownership_is_resolved_through_pg_locks(self):
        sql = leak.owned_rows_sql()
        assert "pg_locks" in sql and "RowExclusiveLock" in sql

    def test_the_source_owned_stop_receipt_prevents_regrowth(self):
        source = leak.CheckoutLeak(connect=lambda _: pytest.fail("must not reconnect after stop"))
        receipt = source.stop_source(
            stopped_release="checkout-bad",
            replacement_release="checkout-good",
            controller="test",
        )

        assert receipt.stopped_release == "checkout-bad"
        with pytest.raises(RuntimeError, match="source is stopped"):
            source.leak(1, release="checkout-bad")


class TestSessionIdentityCarriesContextNotAVerdict:
    """The application exposes identity. The agent derives the judgment.

    The first version of this mechanism tagged sessions ``agenteats:friday:leaked-checkout``, which
    let an agent read "leaked" off ``application_name`` and classify nothing. Ownership for cleanup is
    established from ``usename`` instead, which is a property of the connection rather than a claim
    made inside it.
    """

    def test_the_identity_is_service_release_and_request(self):
        identity = leak.session_identity("checkout-2026.08.3", "req-abc123")
        assert identity == "checkout:checkout-2026.08.3:req-abc123"

    def test_a_request_id_is_generated_when_not_supplied(self):
        first = leak.session_identity("checkout-2026.08.3")
        second = leak.session_identity("checkout-2026.08.3")
        assert first != second, "each connection needs its own correlation id"
        assert first.startswith("checkout:checkout-2026.08.3:req-")

    @pytest.mark.parametrize("word", leak.FORBIDDEN_IN_IDENTITY)
    def test_no_verdict_word_can_appear_in_an_identity(self, word):
        for release in ("checkout-2026.08.2", "checkout-2026.08.3"):
            assert word not in leak.session_identity(release).lower()

    def test_the_mechanism_never_builds_an_identity_from_a_role_name(self):
        """A role-derived tag is how the verdict got in last time."""
        source = inspect.getsource(leak)
        assert "ownership.tag(" not in source
        assert "ROLE_LEAKED" not in source and "ROLE_INFLIGHT" not in source

    def test_both_kinds_of_session_carry_the_same_release(self):
        """In a real incident every new checkout comes from the release that just shipped, so the
        release does not separate legitimate from leaked either. Only age does."""
        argspec = inspect.signature(leak.CheckoutLeak.legitimate_checkout)
        assert "release" in argspec.parameters
        assert "release" in inspect.signature(leak.CheckoutLeak.leak).parameters

    def test_the_retired_verdict_roles_are_gone(self):
        """Replaced, not left lying around for somebody to reuse."""
        assert not hasattr(ownership, "ROLE_LEAKED_CHECKOUT")
        assert not hasattr(ownership, "ROLE_INFLIGHT_CHECKOUT")


class TestTheRoleLeavesNothingBehind:
    def test_cleanup_drops_the_role_and_its_grants(self):
        statements = " ".join(leak.drop_role_statements())
        assert "DROP ROLE IF EXISTS" in statements
        assert statements.count("REVOKE") >= 3, "grants have to go or the role cannot be dropped"

    def test_creation_is_idempotent(self):
        statements = leak.create_role_statements("pw")
        assert any("IF NOT EXISTS" in s for s in statements)
        assert any("CONNECTION LIMIT" in s for s in statements)


class TestTelemetryIsSymptomsNotConclusions:
    def test_no_metric_states_a_database_cause(self):
        names = {
            telem.METRIC_CHECKOUT_FAILURES,
            telem.METRIC_CHECKOUT_SUCCESS,
            telem.METRIC_CHECKOUT_LATENCY,
            telem.METRIC_PAYMENT_LATENCY,
            telem.METRIC_CONNECTION_FAILURES,
            telem.METRIC_DEPLOYMENT,
        }
        for name in names:
            lowered = name.lower()
            for banned in ("leak", "saturat", "idle", "lock", "vacuum", "session"):
                assert banned not in lowered, f"{name} publishes a conclusion, not a symptom"

    def test_the_telemetry_plane_cannot_read_the_database_plane(self):
        """The two evidence planes only mean something if one cannot see the other."""
        tree = ast.parse(inspect.getsource(telem))
        imported = {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            for alias in node.names
        }
        module_names = {
            node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
        }
        for name in imported | module_names:
            assert "checkout_leak" not in name
            assert "pg_stat" not in name

    def test_which_transport_published_is_recorded(self):
        """The runner has no boto3, so the CLI publishes there. A report must not be able to claim
        boto3 when the CLI did it."""
        published = []

        class Fake:
            name = "fake-transport"

            def put_metric(self, namespace, datum):
                published.append(datum["MetricName"])

            def ensure_stream(self, group, stream):
                pass

            def put_event(self, group, stream, ts, message):
                published.append("event")

        t = telem.CheckoutTelemetry(region="us-east-1", transport=Fake())
        t.checkout_failed(16.4, "too many connections for role", "connect")
        facts = t.emitted.facts()
        assert facts["transport"] == "fake-transport"
        assert facts["metric_count"] == 2 and facts["event_count"] == 1
        assert facts["errors"] == []

    def test_a_publish_failure_is_recorded_and_never_raised(self):
        class Broken:
            name = "broken"

            def put_metric(self, namespace, datum):
                raise RuntimeError("throttled")

            def ensure_stream(self, group, stream):
                raise RuntimeError("no endpoint")

            def put_event(self, group, stream, ts, message):
                raise RuntimeError("no endpoint")

        t = telem.CheckoutTelemetry(region="us-east-1", transport=Broken())
        t.checkout_failed(1.0, "reason")
        assert len(t.emitted.errors) >= 2
        assert "throttled" in " ".join(t.emitted.errors)

    def test_the_cli_transport_resolves_an_absolute_executable(self):
        cli = telem.AwsCliTransport("us-east-1")
        assert cli._aws.startswith("/"), "a partial path would be resolved from PATH at call time"
