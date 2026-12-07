"""Backend configuration, read from the environment.

The backend reuses the same ``AURORA_*`` variables the MCP server and scenario
runner read (see ``.env.example``), so a single ``.env`` configures the whole
workshop. Hosted use also supplies the shared ``WORKSHOP_API_KEY``.
"""

from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass, field
from urllib.parse import urlparse


def _origins() -> list[str]:
    """Explicit dashboard origins for CORS (never ``*`` with credentials)."""
    raw = os.environ.get(
        "DASHBOARD_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    )
    return [o.strip() for o in raw.split(",") if o.strip()]


def _thinking_budget_tokens() -> int:
    raw = os.environ.get("WORKSHOP_THINKING_BUDGET_TOKENS", "2048")
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError("WORKSHOP_THINKING_BUDGET_TOKENS must be an integer") from exc
    if not 1 <= value <= 32_768:
        raise ValueError("WORKSHOP_THINKING_BUDGET_TOKENS must be between 1 and 32768")
    return value


def _non_negative_int(name: str, default: int) -> int:
    raw = os.environ.get(name, str(default))
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a non-negative integer") from exc
    if value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _positive_int(name: str, default: int) -> int:
    value = _non_negative_int(name, default)
    if value == 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _boolean(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes"}:
        return True
    if normalized in {"0", "false", "no"}:
        return False
    raise ValueError(f"{name} must be one of 1, true, yes, 0, false, or no")


def _is_loopback_host(host: str) -> bool:
    normalized = host.strip().strip("[]").rstrip(".").lower()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _origin_is_loopback(origin: str) -> bool:
    try:
        parsed = urlparse(origin)
    except ValueError:
        return False
    return bool(parsed.scheme and parsed.hostname and _is_loopback_host(parsed.hostname))


def _agenteats_telemetry_mode() -> str:
    mode = os.environ.get("AGENTEATS_TELEMETRY_MODE", "mock").strip().lower()
    if mode not in {"mock", "live"}:
        raise ValueError("AGENTEATS_TELEMETRY_MODE must be either 'mock' or 'live'")
    return mode


def _agenteats_routes_mode() -> str:
    mode = os.environ.get("AGENTEATS_ROUTES_MODE", "mock").strip().lower()
    if mode not in {"mock", "live"}:
        raise ValueError("AGENTEATS_ROUTES_MODE must be either 'mock' or 'live'")
    return mode


def _agenteats_evidence_mode() -> str:
    """Participant evidence is live by default; replay must be explicit."""
    mode = os.environ.get("AGENTEATS_EVIDENCE_MODE", "live").strip().lower()
    if mode not in {"replay", "live"}:
        raise ValueError(f"AGENTEATS_EVIDENCE_MODE must be 'replay' or 'live', got {mode!r}")
    return mode


@dataclass
class Settings:
    # A shared API key. It may be unset only for the keyless loopback
    # development path validated by `validate_authentication`.
    api_key: str = ""
    auth_required: bool = False
    dashboard_origins: list[str] = field(default_factory=_origins)
    # Agent model + region for the Strands specialist runtime. The agent does
    # the sophisticated multi-step reasoning (read pg_stat_*, correlate, decide
    # escalation vs. execution), so it defaults to Claude Opus 5. Override with
    # WORKSHOP_AGENT_MODEL_ID if that model isn't enabled in your account.
    bedrock_model_id: str = "global.anthropic.claude-opus-5"
    aws_region: str = "us-east-1"
    # Raw model scratchpad / chain-of-thought is never surfaced. The thinking
    # budget still sizes multi-step specialist runs.
    agent_thinking: bool = True
    thinking_budget_tokens: int = 2048
    # Checkout has a per-caller budget nested inside a separate process-wide
    # ceiling. The legacy STOREFRONT_* variables retain their global meanings.
    checkout_max_concurrent: int = 4
    checkout_rate_limit: int = 120
    checkout_caller_max_concurrent: int = 2
    checkout_caller_rate_limit: int = 30
    storefront_read_max_concurrent: int = 8
    storefront_read_rate_limit: int = 180
    storefront_read_caller_max_concurrent: int = 4
    storefront_read_caller_rate_limit: int = 90
    agenteats_run_max_concurrent: int = 2
    agenteats_run_rate_limit: int = 12
    agenteats_diagnostics_max_concurrent: int = 2
    agenteats_diagnostics_rate_limit: int = 12
    agenteats_max_retained_runs: int = 12
    agenteats_sse_max_concurrent: int = 8
    agenteats_sse_rate_limit: int = 30
    workshop_replay_max_pending: int = 4
    agenteats_enable_replay: bool = False
    # AgentEats scenario values remain deterministic for replay. This selects
    # the adapter source exposed in its read-only diagnostics surface.
    agenteats_telemetry_mode: str = "mock"
    agenteats_routes_mode: str = "mock"
    # Participant evidence fails closed against the live adapter. Replay evidence
    # is available only when the separate developer replay surface is enabled.
    agenteats_evidence_mode: str = "live"
    aurora_writer_instance_id: str = ""
    aurora_writer_dbi_resource_id: str = ""

    def validate_authentication(
        self,
        *,
        host: str,
        allow_local_entrypoint: bool = False,
    ) -> None:
        """Refuse a keyless backend that could serve a hosted or remote caller."""
        key_configured = bool(self.api_key.strip())
        whitespace_key = bool(self.api_key) and not key_configured
        safe_local_runtime = (
            not self.auth_required
            and _is_loopback_host(host)
            and all(_origin_is_loopback(origin) for origin in self.dashboard_origins)
        )
        if whitespace_key or (
            not key_configured and not (safe_local_runtime and allow_local_entrypoint)
        ):
            raise RuntimeError(
                "WORKSHOP_API_KEY is required unless the supported local launcher "
                "supplies its exact loopback bind with only loopback DASHBOARD_ORIGINS."
            )

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            api_key=os.environ.get("WORKSHOP_API_KEY", ""),
            auth_required=_boolean("WORKSHOP_AUTH_REQUIRED"),
            dashboard_origins=_origins(),
            bedrock_model_id=os.environ.get(
                "WORKSHOP_AGENT_MODEL_ID",
                "global.anthropic.claude-opus-5",
            ),
            aws_region=(
                os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"
            ),
            agent_thinking=os.environ.get("WORKSHOP_AGENT_THINKING", "1").lower()
            not in ("0", "false", "no"),
            thinking_budget_tokens=_thinking_budget_tokens(),
            checkout_max_concurrent=_non_negative_int("STOREFRONT_MAX_CONCURRENT", 4),
            checkout_rate_limit=_non_negative_int("STOREFRONT_RATE_LIMIT", 120),
            checkout_caller_max_concurrent=_non_negative_int("STOREFRONT_CALLER_MAX_CONCURRENT", 2),
            checkout_caller_rate_limit=_non_negative_int("STOREFRONT_CALLER_RATE_LIMIT", 30),
            storefront_read_max_concurrent=_non_negative_int("STOREFRONT_READ_MAX_CONCURRENT", 8),
            storefront_read_rate_limit=_non_negative_int("STOREFRONT_READ_RATE_LIMIT", 180),
            storefront_read_caller_max_concurrent=_non_negative_int(
                "STOREFRONT_READ_CALLER_MAX_CONCURRENT", 4
            ),
            storefront_read_caller_rate_limit=_non_negative_int(
                "STOREFRONT_READ_CALLER_RATE_LIMIT", 90
            ),
            agenteats_run_max_concurrent=_non_negative_int("AGENTEATS_RUN_MAX_CONCURRENT", 2),
            agenteats_run_rate_limit=_non_negative_int("AGENTEATS_RUN_RATE_LIMIT", 12),
            agenteats_diagnostics_max_concurrent=_non_negative_int(
                "AGENTEATS_DIAGNOSTICS_MAX_CONCURRENT", 2
            ),
            agenteats_diagnostics_rate_limit=_non_negative_int(
                "AGENTEATS_DIAGNOSTICS_RATE_LIMIT", 12
            ),
            agenteats_max_retained_runs=_positive_int("AGENTEATS_MAX_RETAINED_RUNS", 12),
            agenteats_sse_max_concurrent=_non_negative_int("AGENTEATS_SSE_MAX_CONCURRENT", 8),
            agenteats_sse_rate_limit=_non_negative_int("AGENTEATS_SSE_RATE_LIMIT", 30),
            workshop_replay_max_pending=_positive_int("WORKSHOP_REPLAY_MAX_PENDING", 4),
            agenteats_enable_replay=_boolean("AGENTEATS_ENABLE_REPLAY"),
            agenteats_telemetry_mode=_agenteats_telemetry_mode(),
            agenteats_routes_mode=_agenteats_routes_mode(),
            agenteats_evidence_mode=_agenteats_evidence_mode(),
            aurora_writer_instance_id=os.environ.get("AURORA_WRITER_INSTANCE_ID", ""),
            aurora_writer_dbi_resource_id=os.environ.get("AURORA_WRITER_DBI_RESOURCE_ID", ""),
        )
