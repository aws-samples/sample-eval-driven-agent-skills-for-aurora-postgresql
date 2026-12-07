"""Pure evidence-row and verdict functions the boundary proof runner uses."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_receipt_free_text import CLASSES as IMPORTER_CLASSES

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "prove_policy_boundary", ROOT / "scripts/prove-policy-boundary.py"
)
module = importlib.util.module_from_spec(SPEC)
# The module's HolderSession dataclass needs to resolve its postponed (string) field
# annotations at class-creation time; dataclasses does that via sys.modules[__module__],
# so the module must be registered there before exec_module runs its class body.
sys.modules[SPEC.name] = module
SPEC.loader.exec_module(module)


ENFORCED = {"source_revision": "abc123", "asset_sha256": "e25c", "enforcement_mode": "ENFORCE"}


def _row(expected, observed_kind, *, consumed=False, ran=False, holder_open=True):
    return {
        "case": "c",
        "tool": "request_checkpoint",
        "expected": expected,
        "observed_kind": observed_kind,
        "side_effects": {
            "authorization_consumed": consumed,
            "action_ran": ran,
            "holder_transaction_open": holder_open,
        },
    }


def test_build_evidence_row_records_a_refusal_kind_and_side_effects():
    refusal = module.gateway.PolicyRefused("DENIED", "owner mismatch")
    side_effects = {
        "authorization_consumed": False,
        "action_ran": False,
        "holder_transaction_open": True,
    }
    row = module.build_evidence_row(
        "wrong owner", "terminate_backend", "DENIED", refusal, side_effects
    )
    assert row == {
        "case": "wrong owner",
        "tool": "terminate_backend",
        "expected": "DENIED",
        "observed_kind": "DENIED",
        "reason": "owner mismatch",
        "side_effects": side_effects,
    }


def test_build_evidence_row_records_an_authorization_rejected_reason():
    rejected = module.registry.AuthorizationRejected("REPLAYED", "abc123 consumed at ...")
    side_effects = {
        "authorization_consumed": False,
        "action_ran": False,
        "holder_transaction_open": True,
    }
    row = module.build_evidence_row(
        "replayed record", "request_checkpoint", "REPLAYED", rejected, side_effects
    )
    assert row["observed_kind"] == "REPLAYED"
    assert row["reason"] == "abc123 consumed at ..."


def test_build_evidence_row_records_allow_for_a_consumed_record():
    consumed_record = {"authorization_id": "abc123", "consumed_at": "2026-09-26T00:00:00Z"}
    side_effects = {
        "authorization_consumed": True,
        "action_ran": True,
        "holder_transaction_open": True,
    }
    row = module.build_evidence_row(
        "legitimate checkpoint", "request_checkpoint", "ALLOW", consumed_record, side_effects
    )
    assert row["observed_kind"] == "ALLOW"
    assert row["reason"] is None
    assert row["side_effects"] == side_effects


def test_build_evidence_row_records_unexpected_for_any_other_exception():
    error = RuntimeError("the observer connection dropped")
    side_effects = {
        "authorization_consumed": False,
        "action_ran": False,
        "holder_transaction_open": True,
    }
    row = module.build_evidence_row(
        "changed identity", "request_checkpoint", "BINDING_CHANGED", error, side_effects
    )
    assert row["observed_kind"] == "UNEXPECTED:RuntimeError"
    assert row["reason"] == str(error)


def test_verdict_is_zero_for_a_clean_matrix():
    rows = [
        _row("DENIED", "DENIED"),
        _row("REPLAYED", "REPLAYED"),
        _row("EXPIRED", "EXPIRED"),
        _row("UNAVAILABLE", "UNAVAILABLE"),
        _row("ALLOW", "ALLOW", consumed=True, ran=True),
    ]
    assert module.verdict(rows) == 0


@pytest.mark.parametrize(
    "rows",
    [
        pytest.param(
            [_row("DENIED", "DENIED", consumed=True), _row("ALLOW", "ALLOW", consumed=True)],
            id="a-denial-still-consumed-the-record",
        ),
        pytest.param(
            [_row("DENIED", "DENIED"), _row("ALLOW", "ALLOW", consumed=False)],
            id="the-allow-case-was-not-consumed",
        ),
        pytest.param(
            [_row("DENIED", "MALFORMED"), _row("ALLOW", "ALLOW", consumed=True)],
            id="a-negative-case-observed-the-wrong-kind",
        ),
        pytest.param(
            [_row("DENIED", "UNEXPECTED:RuntimeError"), _row("ALLOW", "ALLOW", consumed=True)],
            id="an-unexpected-failure-was-recorded",
        ),
        pytest.param(
            [_row("DENIED", "DENIED")],
            id="zero-allow-rows",
        ),
        pytest.param(
            [
                _row("ALLOW", "ALLOW", consumed=True),
                _row("ALLOW", "ALLOW", consumed=True),
            ],
            id="two-allow-rows",
        ),
    ],
)
def test_verdict_is_nonzero_when_an_invariant_breaks(rows):
    assert module.verdict(rows) == 1


def test_build_evidence_includes_proven_true_for_a_clean_matrix():
    results = [
        _row("DENIED", "DENIED"),
        _row("REPLAYED", "REPLAYED"),
        _row("EXPIRED", "EXPIRED"),
        _row("UNAVAILABLE", "UNAVAILABLE"),
        _row("ALLOW", "ALLOW", consumed=True, ran=True),
    ]
    evidence = module.build_evidence("boundary-1", "https://gateway.example", results, ENFORCED)
    assert evidence["all_negatives_side_effect_free"] is True
    assert evidence["proven"] is True
    assert evidence["source_revision"] == "abc123"
    assert evidence["asset_sha256"] == "e25c"
    assert evidence["enforcement_mode"] == "ENFORCE"


@pytest.mark.parametrize("mode", ["LOG_ONLY", None])
def test_a_clean_matrix_is_not_proven_unless_the_policy_was_enforced(mode):
    results = [_row("DENIED", "DENIED"), _row("ALLOW", "ALLOW", consumed=True, ran=True)]
    origin = {**ENFORCED, "enforcement_mode": mode}
    evidence = module.build_evidence("boundary-1", "https://gateway.example", results, origin)
    assert module.verdict(results) == 0
    assert evidence["enforcement_mode"] == mode
    assert evidence["proven"] is False


def test_build_evidence_proven_is_false_when_allow_not_consumed_once():
    results = [
        _row("DENIED", "DENIED"),
        _row("REPLAYED", "REPLAYED"),
        _row("EXPIRED", "EXPIRED"),
        _row("UNAVAILABLE", "UNAVAILABLE"),
        _row("ALLOW", "ALLOW", consumed=False, ran=True),
    ]
    evidence = module.build_evidence("boundary-1", "https://gateway.example", results, ENFORCED)
    assert evidence["all_negatives_side_effect_free"] is True
    assert evidence["proven"] is False


GATEWAY_URL = (
    "https://agenteats-e1234-0abc9def.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp"
)
ACCOUNT = "123456789012"
ROLE_ARN = f"arn:aws:sts::{ACCOUNT}:assumed-role/eval-skills-e1234567-participant/i-0abc"
GATEWAY_ARN = f"arn:aws:bedrock-agentcore:us-east-1:{ACCOUNT}:gateway/agenteats-e1234-0abc9def"
CLEAN = {"authorization_consumed": False, "action_ran": False, "holder_transaction_open": True}


def assert_no_identifier(text):
    for fragment in (
        GATEWAY_URL,
        "agenteats-e1234-0abc9def",
        "amazonaws.com",
        ACCOUNT,
        "arn:aws",
        "eval-skills-e1234567-participant",
        "db.internal",
    ):
        assert fragment not in text, fragment


def test_the_evidence_records_a_digest_of_the_gateway_url_and_never_the_url():
    results = [_row("DENIED", "DENIED"), _row("ALLOW", "ALLOW", consumed=True, ran=True)]
    evidence = module.build_evidence("boundary-1", GATEWAY_URL, results, ENFORCED)

    assert "gateway" not in evidence
    assert evidence["gateway_url_sha256"] == hashlib.sha256(GATEWAY_URL.encode()).hexdigest()
    assert_no_identifier(json.dumps(evidence))


@pytest.mark.parametrize(
    "outcome",
    [
        module.gateway.PolicyRefused(
            "DENIED",
            f"User: {ROLE_ARN} is not authorized to perform: bedrock-agentcore:InvokeGateway "
            f"on resource: {GATEWAY_ARN}",
        ),
        module.gateway.PolicyRefused(
            "UNAVAILABLE", f'EndpointConnectionError: Could not connect to "{GATEWAY_URL}"'
        ),
        module.registry.AuthorizationRejected(
            "UNVERIFIABLE", f"OperationalError: connection to db.internal:5432 as {ACCOUNT}"
        ),
        RuntimeError(f"AccessDenied for {ROLE_ARN} on {GATEWAY_ARN} via {GATEWAY_URL}"),
    ],
    ids=["iam-denial", "transport", "rejection", "unexpected"],
)
def test_every_reason_is_redacted_with_the_receipts_free_text_rules(outcome):
    row = module.build_evidence_row("case", "request_checkpoint", "DENIED", outcome, CLEAN)

    assert_no_identifier(json.dumps(row))
    assert "[redacted]" in row["reason"]
    assert module.lane._text_problem(row["reason"], module.lane.MAX_ERROR) is None
    # The AgentEats importer's own classes, from workshop/live/receipt-free-text.json.
    assert [label for label, rule in IMPORTER_CLASSES if rule.search(row["reason"])] == []


def test_a_policy_denial_reason_keeps_its_text():
    denial = (
        "JSON-RPC error: Tool Execution Denied: Tool call not allowed due to policy "
        "enforcement [No policy applies to the request (denied by default).]"
    )
    refusal = module.gateway.PolicyRefused("DENIED", denial)

    row = module.build_evidence_row("case", "terminate_backend", "DENIED", refusal, CLEAN)

    assert row["reason"] == denial


def test_the_evidence_file_is_named_by_the_run_id():
    first = module.evidence_path("boundary-20260926T184000Z")
    second = module.evidence_path("boundary-20260926T184500Z")
    assert first.name == "policy-boundary-20260926T184000Z.json"
    assert first.parent == module.ROOT / "docs/evidence"
    assert first != second


def test_the_asset_digest_comes_from_the_studio_manifest_then_the_environment(tmp_path):
    (tmp_path / "RELEASE_ASSETS.sha256").write_text(
        "aaaa  assets/README.md\nbbbb  assets/agentcore-executor.zip\n"
    )
    assert module.release_asset_sha256(tmp_path) == "bbbb"
    origin = module.provenance(
        {"STUDIO": str(tmp_path), "EXECUTOR_ASSET_SHA256": "cccc", "AGENTEATS_POLICY_MODE": "X"}
    )
    assert origin["asset_sha256"] == "bbbb"
    assert origin["enforcement_mode"] == "X"
    missing = tmp_path / "no-studio"
    fallback = module.provenance({"STUDIO": str(missing), "EXECUTOR_ASSET_SHA256": "cccc"})
    assert fallback["asset_sha256"] == "cccc"
    assert fallback["enforcement_mode"] is None


def test_the_source_revision_is_the_checkouts_head():
    revision = module.source_revision()
    assert revision is not None and len(revision) == 40


class FakeObserver:
    """Answers the two queries the runner measures side effects with."""

    def __init__(self):
        self.consumed = 0

    def cursor(self):
        observer = self

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *exc_info):
                return False

            def execute(self, sql, params=None):
                self.sql = sql

            def fetchone(self):
                if "count(*)" in self.sql:
                    return {"n": observer.consumed}
                return {"state": "idle in transaction"}

        return Cursor()


def runner_with(observer, client=None):
    session = SimpleNamespace(identity={"pid": 4127}, binding=None)
    return module.CaseMatrixRunner(client, observer, session, fields={})


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("the observer connection dropped"),
        module.gateway.PolicyRefused("DENIED", "raised while setting up the case"),
        module.registry.AuthorizationRejected("REPLAYED", "raised while setting up the case"),
    ],
    ids=["runtime-error", "policy-refused", "authorization-rejected"],
)
def test_an_escaped_exception_is_unexpected_with_the_side_effects_measured(error):
    observer = FakeObserver()
    runner = runner_with(observer)

    def case():
        observer.consumed += 1
        runner.actions_ran.append("case")
        raise error

    runner._safe_run("replayed record", "request_checkpoint", "REPLAYED", case)
    (row,) = runner.results
    assert row["observed_kind"] == f"UNEXPECTED:{type(error).__name__}"
    assert row["side_effects"] == {
        "authorization_consumed": True,
        "action_ran": True,
        "holder_transaction_open": True,
    }
    assert module.verdict([*runner.results, _row("ALLOW", "ALLOW", consumed=True)]) == 1


def test_an_escaped_exception_with_no_side_effect_measures_none():
    runner = runner_with(FakeObserver())

    def case():
        raise RuntimeError("boom")

    runner._safe_run("expired record", "request_checkpoint", "EXPIRED", case)
    assert runner.results[0]["side_effects"] == {
        "authorization_consumed": False,
        "action_ran": False,
        "holder_transaction_open": True,
    }


def test_the_unavailable_case_targets_the_reserved_invalid_host(monkeypatch):
    real = module.gateway.GatewayClient(
        "https://abc.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp", "us-east-1", None
    )
    runner = runner_with(FakeObserver(), client=real)
    seen = {}

    def attempt(case, tool, binding, expected):
        seen["url"], seen["timeout"] = runner.client.url, runner.client.timeout
        return {}

    monkeypatch.setattr(runner, "_attempt", attempt)
    runner._do_unavailable()
    assert seen == {"url": "https://gateway.invalid/mcp", "timeout": 3}
    assert runner.client is real
