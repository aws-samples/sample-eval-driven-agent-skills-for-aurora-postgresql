"""Tests for environment-backed backend configuration."""

import pytest
from workshop_backend.config import Settings


def _clear_auth_environment(monkeypatch) -> None:
    for name in (
        "WORKSHOP_AUTH_REQUIRED",
        "WORKSHOP_API_KEY",
        "WORKSHOP_HOST",
        "DASHBOARD_ORIGINS",
    ):
        monkeypatch.delenv(name, raising=False)


def test_local_loopback_authentication_requires_supported_entrypoint(monkeypatch):
    _clear_auth_environment(monkeypatch)
    with pytest.raises(RuntimeError, match="WORKSHOP_API_KEY"):
        Settings.from_env().validate_authentication(host="127.0.0.1")


def test_supported_local_entrypoint_authentication_remains_open(monkeypatch):
    _clear_auth_environment(monkeypatch)
    Settings.from_env().validate_authentication(
        host="127.0.0.1",
        allow_local_entrypoint=True,
    )


@pytest.mark.parametrize("value", ["1", "true", "YES"])
def test_explicit_hosted_auth_requires_an_api_key(monkeypatch, value):
    _clear_auth_environment(monkeypatch)
    monkeypatch.setenv("WORKSHOP_AUTH_REQUIRED", value)
    with pytest.raises(RuntimeError, match="WORKSHOP_API_KEY"):
        Settings.from_env().validate_authentication(host="127.0.0.1")


@pytest.mark.parametrize(
    "host",
    [
        "0.0.0.0",  # noqa: S104 - the unsafe external bind is the subject of the test
        "::",
        "192.0.2.10",
        "backend.internal",
    ],
)
def test_non_loopback_bind_requires_an_api_key(monkeypatch, host):
    _clear_auth_environment(monkeypatch)
    with pytest.raises(RuntimeError, match="WORKSHOP_API_KEY"):
        Settings.from_env().validate_authentication(host=host)


def test_non_loopback_dashboard_origin_requires_an_api_key(monkeypatch):
    _clear_auth_environment(monkeypatch)
    monkeypatch.setenv("DASHBOARD_ORIGINS", "https://workshop.example")
    with pytest.raises(RuntimeError, match="WORKSHOP_API_KEY"):
        Settings.from_env().validate_authentication(host="127.0.0.1")


def test_complete_backend_auth_allows_external_binding(monkeypatch):
    _clear_auth_environment(monkeypatch)
    monkeypatch.setenv("WORKSHOP_AUTH_REQUIRED", "1")
    monkeypatch.setenv("WORKSHOP_API_KEY", "server-secret")
    monkeypatch.setenv("DASHBOARD_ORIGINS", "https://workshop.example")
    Settings.from_env().validate_authentication(
        host="0.0.0.0"  # noqa: S104 - proves the key makes an external bind valid
    )


def test_whitespace_is_not_an_api_key(monkeypatch):
    _clear_auth_environment(monkeypatch)
    monkeypatch.setenv("WORKSHOP_AUTH_REQUIRED", "1")
    monkeypatch.setenv("WORKSHOP_API_KEY", "   ")
    with pytest.raises(RuntimeError, match="WORKSHOP_API_KEY"):
        Settings.from_env().validate_authentication(host="127.0.0.1")


def test_agent_model_defaults_to_opus_5_and_accepts_override(monkeypatch):
    monkeypatch.delenv("WORKSHOP_AGENT_MODEL_ID", raising=False)
    assert Settings.from_env().bedrock_model_id == "global.anthropic.claude-opus-5"

    monkeypatch.setenv("WORKSHOP_AGENT_MODEL_ID", "custom.agent-model")
    assert Settings.from_env().bedrock_model_id == "custom.agent-model"


def test_aws_region_prefers_primary_then_default_region(monkeypatch):
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-west-2")
    assert Settings.from_env().aws_region == "us-west-2"

    monkeypatch.setenv("AWS_REGION", "us-east-2")
    assert Settings.from_env().aws_region == "us-east-2"


def test_thinking_budget_defaults_and_accepts_valid_override(monkeypatch):
    monkeypatch.delenv("WORKSHOP_THINKING_BUDGET_TOKENS", raising=False)
    assert Settings.from_env().thinking_budget_tokens == 2048

    monkeypatch.setenv("WORKSHOP_THINKING_BUDGET_TOKENS", "4096")
    assert Settings.from_env().thinking_budget_tokens == 4096


@pytest.mark.parametrize("value", ["not-an-int", "0", "-1", "32769"])
def test_invalid_thinking_budget_is_rejected(monkeypatch, value):
    monkeypatch.setenv("WORKSHOP_THINKING_BUDGET_TOKENS", value)
    with pytest.raises(ValueError, match="WORKSHOP_THINKING_BUDGET_TOKENS"):
        Settings.from_env()


def test_current_request_limits_default_and_accept_overrides(monkeypatch):
    for name in (
        "STOREFRONT_MAX_CONCURRENT",
        "STOREFRONT_RATE_LIMIT",
        "STOREFRONT_CALLER_MAX_CONCURRENT",
        "STOREFRONT_CALLER_RATE_LIMIT",
        "STOREFRONT_READ_MAX_CONCURRENT",
        "STOREFRONT_READ_RATE_LIMIT",
        "AGENTEATS_RUN_MAX_CONCURRENT",
        "AGENTEATS_RUN_RATE_LIMIT",
        "AGENTEATS_DIAGNOSTICS_MAX_CONCURRENT",
        "AGENTEATS_DIAGNOSTICS_RATE_LIMIT",
        "AGENTEATS_MAX_RETAINED_RUNS",
        "AGENTEATS_SSE_MAX_CONCURRENT",
        "AGENTEATS_SSE_RATE_LIMIT",
        "WORKSHOP_REPLAY_MAX_PENDING",
    ):
        monkeypatch.delenv(name, raising=False)
    defaults = Settings.from_env()
    assert (
        defaults.checkout_max_concurrent,
        defaults.checkout_rate_limit,
        defaults.checkout_caller_max_concurrent,
        defaults.checkout_caller_rate_limit,
        defaults.storefront_read_max_concurrent,
        defaults.storefront_read_rate_limit,
        defaults.agenteats_run_max_concurrent,
        defaults.agenteats_run_rate_limit,
        defaults.agenteats_diagnostics_max_concurrent,
        defaults.agenteats_diagnostics_rate_limit,
        defaults.agenteats_max_retained_runs,
        defaults.agenteats_sse_max_concurrent,
        defaults.agenteats_sse_rate_limit,
        defaults.workshop_replay_max_pending,
    ) == (4, 120, 2, 30, 8, 180, 2, 12, 2, 12, 12, 8, 30, 4)

    monkeypatch.setenv("STOREFRONT_MAX_CONCURRENT", "2")
    monkeypatch.setenv("STOREFRONT_RATE_LIMIT", "48")
    monkeypatch.setenv("STOREFRONT_CALLER_MAX_CONCURRENT", "1")
    monkeypatch.setenv("STOREFRONT_CALLER_RATE_LIMIT", "12")
    monkeypatch.setenv("STOREFRONT_READ_MAX_CONCURRENT", "4")
    monkeypatch.setenv("STOREFRONT_READ_RATE_LIMIT", "90")
    monkeypatch.setenv("AGENTEATS_RUN_MAX_CONCURRENT", "1")
    monkeypatch.setenv("AGENTEATS_RUN_RATE_LIMIT", "6")
    monkeypatch.setenv("AGENTEATS_DIAGNOSTICS_MAX_CONCURRENT", "1")
    monkeypatch.setenv("AGENTEATS_DIAGNOSTICS_RATE_LIMIT", "3")
    monkeypatch.setenv("AGENTEATS_MAX_RETAINED_RUNS", "4")
    monkeypatch.setenv("AGENTEATS_SSE_MAX_CONCURRENT", "3")
    monkeypatch.setenv("AGENTEATS_SSE_RATE_LIMIT", "15")
    monkeypatch.setenv("WORKSHOP_REPLAY_MAX_PENDING", "2")
    configured = Settings.from_env()
    assert (
        configured.checkout_max_concurrent,
        configured.checkout_rate_limit,
        configured.checkout_caller_max_concurrent,
        configured.checkout_caller_rate_limit,
        configured.storefront_read_max_concurrent,
        configured.storefront_read_rate_limit,
        configured.agenteats_run_max_concurrent,
        configured.agenteats_run_rate_limit,
        configured.agenteats_diagnostics_max_concurrent,
        configured.agenteats_diagnostics_rate_limit,
        configured.agenteats_max_retained_runs,
        configured.agenteats_sse_max_concurrent,
        configured.agenteats_sse_rate_limit,
        configured.workshop_replay_max_pending,
    ) == (2, 48, 1, 12, 4, 90, 1, 6, 1, 3, 4, 3, 15, 2)


@pytest.mark.parametrize(
    "name",
    [
        "STOREFRONT_MAX_CONCURRENT",
        "STOREFRONT_RATE_LIMIT",
        "STOREFRONT_CALLER_MAX_CONCURRENT",
        "STOREFRONT_CALLER_RATE_LIMIT",
        "STOREFRONT_READ_MAX_CONCURRENT",
        "STOREFRONT_READ_RATE_LIMIT",
        "AGENTEATS_RUN_MAX_CONCURRENT",
        "AGENTEATS_RUN_RATE_LIMIT",
        "AGENTEATS_DIAGNOSTICS_MAX_CONCURRENT",
        "AGENTEATS_DIAGNOSTICS_RATE_LIMIT",
        "AGENTEATS_SSE_MAX_CONCURRENT",
        "AGENTEATS_SSE_RATE_LIMIT",
    ],
)
@pytest.mark.parametrize("value", ["-1", "not-an-int"])
def test_invalid_request_limits_are_rejected(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        Settings.from_env()


@pytest.mark.parametrize("value", ["-1", "0", "not-an-int"])
def test_retained_run_limit_must_be_positive(monkeypatch, value):
    monkeypatch.setenv("AGENTEATS_MAX_RETAINED_RUNS", value)
    with pytest.raises(ValueError, match="AGENTEATS_MAX_RETAINED_RUNS"):
        Settings.from_env()


@pytest.mark.parametrize("value", ["-1", "0", "not-an-int"])
def test_replay_pending_limit_must_be_positive(monkeypatch, value):
    monkeypatch.setenv("WORKSHOP_REPLAY_MAX_PENDING", value)
    with pytest.raises(ValueError, match="WORKSHOP_REPLAY_MAX_PENDING"):
        Settings.from_env()


def test_agenteats_telemetry_mode_defaults_to_mock_and_accepts_live(monkeypatch):
    monkeypatch.delenv("AGENTEATS_TELEMETRY_MODE", raising=False)
    assert Settings.from_env().agenteats_telemetry_mode == "mock"

    monkeypatch.setenv("AGENTEATS_TELEMETRY_MODE", "LIVE")
    assert Settings.from_env().agenteats_telemetry_mode == "live"


def test_invalid_agenteats_telemetry_mode_is_rejected(monkeypatch):
    monkeypatch.setenv("AGENTEATS_TELEMETRY_MODE", "automatic")
    with pytest.raises(ValueError, match="AGENTEATS_TELEMETRY_MODE"):
        Settings.from_env()


def test_agenteats_routes_mode_defaults_to_mock_and_accepts_live(monkeypatch):
    monkeypatch.delenv("AGENTEATS_ROUTES_MODE", raising=False)
    assert Settings.from_env().agenteats_routes_mode == "mock"

    monkeypatch.setenv("AGENTEATS_ROUTES_MODE", "LIVE")
    assert Settings.from_env().agenteats_routes_mode == "live"


def test_invalid_agenteats_routes_mode_is_rejected(monkeypatch):
    monkeypatch.setenv("AGENTEATS_ROUTES_MODE", "automatic")
    with pytest.raises(ValueError, match="AGENTEATS_ROUTES_MODE"):
        Settings.from_env()


def test_participant_evidence_is_live_and_replay_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("AGENTEATS_EVIDENCE_MODE", raising=False)
    monkeypatch.delenv("AGENTEATS_ENABLE_REPLAY", raising=False)
    settings = Settings.from_env()
    assert settings.agenteats_evidence_mode == "live"
    assert settings.agenteats_enable_replay is False

    monkeypatch.setenv("AGENTEATS_ENABLE_REPLAY", "1")
    assert Settings.from_env().agenteats_enable_replay is True
