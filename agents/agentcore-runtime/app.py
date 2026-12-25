"""HTTP/JWT adapter for the unchanged vendored Aurora investigation agent.

Each invocation gets a fresh agent, one configured target and no inherited skills.
The only experimental difference is the supplied scenario skill. The agent is assembled
as the vendored ``build_agent`` assembles it, except that its tools come from the event's
AgentCore Gateway: they are listed over MCP streamable HTTP, SigV4-signed as the Runtime
role, and offered to the model under their upstream names. The Gateway's policy engine
and the diagnostics Lambda enforce read-only access independently of model behavior;
this process has no other path to Aurora or its telemetry.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager
from dataclasses import fields, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import boto3
import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import FastAPI, HTTPException, Request
from mcp.client.streamable_http import streamable_http_client
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict, Field, model_validator
from strands import Agent, ModelRetryStrategy
from strands.handlers.callback_handler import null_callback_handler
from strands.hooks import (
    AfterModelCallEvent,
    AfterToolCallEvent,
    BeforeModelCallEvent,
    BeforeToolCallEvent,
)
from strands.models import BedrockModel, CacheConfig
from strands.tools.executors import SequentialToolExecutor
from strands.tools.mcp import MCPClient
from strands.tools.mcp.mcp_agent_tool import MCPAgentTool

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "mcp-server"))
sys.path.insert(0, str(ROOT / "agents/agenteats-dba-agent/src/environment"))
import apg_investigation_agent as upstream  # noqa: E402
from aurora_pg_guardrails.allowlist import block_reason, read_only_block_reason  # noqa: E402
from workshop_backend import completion_record as completion  # noqa: E402
from workshop_backend.agentcore_auth import access_subject  # noqa: E402
from workshop_backend.observation_format import tool_output, tool_status  # noqa: E402
from workshop_backend.request_size import RequestBodyLimitMiddleware  # noqa: E402

logger = logging.getLogger("agenteats.runtime")
logger.setLevel(logging.INFO)
logger.addHandler(logging.StreamHandler())

SOURCE_REVISION = "69bbd15e6ba8cc4caa224063de00beac4d221236"
GATEWAY_PREFIX = "AgentEatsDiagnostics___"
TARGET_TOOL = "describe_target"
PROXY_TOOLS = frozenset({"describe_db_proxy", "extract_proxy_metric"})
#: The tools that read a time window. Each takes ``start_time`` and, omitted, reads the last 24
#: hours. During a live run this adapter never lets one start before the run (``metrics_floor``);
#: a test holds this set equal to the diagnostics catalog's tools that take ``start_time``.
WINDOWED_TOOLS = frozenset(
    {
        "list_databases",
        "execute_read_only_cwli_query",
        "extract_cw_metric",
        "extract_pi_metric",
        "extract_sql_stats",
        "extract_db_load_with_dimensions",
        "extract_proxy_metric",
    }
)
#: The one sentence this adapter adds to the vendored agent's inputs: the vendored system
#: prompt lists only the seven upstream tools and forbids any other, so without it the
#: Proxy tools would go unused. It is present exactly when the Gateway offers both.
PROXY_SENTENCE = (
    "Your tool list also includes describe_db_proxy and extract_proxy_metric, which read "
    "the event's RDS Proxy. "
)
#: The one sentence added to the investigation request while a live run bounds the metric reads.
#: It holds no time, so the request is the same for both arms and for every run; the vendored
#: system prompt still says an omitted time defaults to the last 24 hours.
WINDOW_SENTENCE = (
    "Metric and log reads in this investigation start when this lab's run started, "
    "not 24 hours back."
)
GATEWAY_HOST = re.compile(
    r"[a-z0-9][a-z0-9-]*\.gateway\.bedrock-agentcore\.(?P<region>[a-z]{2}(?:-[a-z]+)+-\d)"
    r"\.amazonaws\.com"
)
PROMPTS = {
    # No tool reads the services' own pools, so the request carries the error an operator would
    # have in hand. Without it both agents took the Proxy's 10-second borrow timeout for the
    # checkout's 2-second one, on the 23 and 25 December 2026 test events.
    "midweek": (
        "Checkout is timing out in Midweek Munch. The checkout service logs nearly every "
        'failed order with an error from its own HikariCP connection pool: "Connection is not available, '
        'request timed out after 2004ms". Investigate current Aurora and proxy evidence, '
        "explain the cause, and recommend a recovery procedure and closure checks."
    ),
    "friday": "Customers checking out from one restaurant see timeouts during Friday merchant settlement. Investigate the live database, identify the cause, and recommend immediate mitigation, durable repair and closure checks.",
    "superbowl": (
        "Alex K paid for a game-day order and has a confirmation, but the restaurant's kitchen "
        "has no ticket for it. Separately, the on-call operator has an alert: dead tuples in the "
        "session table keep climbing even though autovacuum reports runs. Investigate and "
        "recommend what the operator should do next and how they should decide when the "
        "incident is resolved."
    ),
}


#: The backend and the app retain an answer of at most this many UTF-16 code units.
MAX_ANSWER_UNITS = 100_000
# Include Gateway setup in the deadline, leaving cleanup and response time before the
# backend's 720-second read timeout. Both arms receive the same limits.
INVOCATION_SECONDS = 660
GATEWAY_CLOSE_SECONDS = 15
# Six model attempts with 2, 4, 8, 16 and 30 second delays add at most 60 seconds of backoff:
# long enough to ride out a burst of Bedrock 503s (three in ten minutes on the 22 October 2026
# test event), still a small part of the 660-second budget, which a retry loop cannot exceed.
MODEL_ATTEMPTS = 6
MODEL_RETRY_INITIAL_DELAY = 2
MODEL_RETRY_MAX_DELAY = 30
TRANSIENT_BEDROCK_CODES = frozenset(
    {
        "serviceUnavailableException",
        "internalServerException",
        "modelStreamErrorException",
        "ServiceUnavailableException",
        "InternalServerException",
        "ModelStreamErrorException",
    }
)


def now() -> str:
    return datetime.now(UTC).isoformat()


def bounded_answer(answer: str) -> tuple[str, bool]:
    """Cut the answer to ``MAX_ANSWER_UNITS`` UTF-16 code units, never inside a character.

    Returns:
        The answer, whole or cut, and whether it was cut; a cut answer is not a completed one.
    """
    units = 0
    for index, character in enumerate(answer):
        units += 2 if ord(character) > 0xFFFF else 1
        if units > MAX_ANSWER_UNITS:
            return answer[:index], True
    return answer, False


def workshop_source_revision() -> str | None:
    """Return the first-party source revision this Runtime was deployed from, or None.

    It comes from the Runtime's environment, ``WORKSHOP_SOURCE_REVISION``, which the
    deployment sets to the revision of the source the image was built from; the image build
    itself takes no revision. The backend refuses an answer whose revision differs from its
    own and records an unknown one as ``UNKNOWN``.

    Returns:
        The 40-lowercase-hex commit ID; None when unset or malformed.
    """
    revision = os.environ.get("WORKSHOP_SOURCE_REVISION", "")
    return revision if re.fullmatch(r"[0-9a-f]{40}", revision) else None


def gateway_endpoint() -> tuple[str, str]:
    """Return the event Gateway's MCP URL and the region its host names.

    Without the Gateway the adapter has no tools at all, and it signs only for an AgentCore
    Gateway host, in the region that host names.

    Returns:
        ``AGENTEATS_GATEWAY_URL`` and its signing region.

    Raises:
        RuntimeError: The variable is unset, is not ``https``, names a port, or its host is
            not ``<id>.gateway.bedrock-agentcore.<region>.amazonaws.com``.
    """
    url = os.environ.get("AGENTEATS_GATEWAY_URL", "").strip()
    parts = urlsplit(url)
    host = GATEWAY_HOST.fullmatch(parts.hostname or "")
    if parts.scheme != "https" or parts.port is not None or host is None:
        raise RuntimeError(
            "AGENTEATS_GATEWAY_URL must be the event's https://<id>.gateway.bedrock-agentcore."
            "<region>.amazonaws.com MCP URL; the adapter has no other tool path, so it refuses "
            "to start without one"
        )
    return url, host["region"]


class SigV4HTTPXAuth(httpx.Auth):
    """Sign every MCP request with SigV4 for the AgentCore Gateway.

    Signs the host, the date, the session token and the content type over the exact body.
    Headers added later, such as trace propagation, stay unsigned and cannot break the
    signature. Credentials are frozen per request, so a refreshed role session is used as
    soon as botocore refreshes it.
    """

    requires_request_body = True

    def __init__(self, credentials: Any, region: str, service: str = "bedrock-agentcore"):
        """Bind the signer to one credential source, region and service.

        Args:
            credentials: botocore credentials, refreshable or static.
            region: The Gateway's region.
            service: The SigV4 signing name.
        """
        self.credentials = credentials
        self.region = region
        self.service = service

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        """Add ``Authorization``, ``X-Amz-Date`` and ``X-Amz-Security-Token`` to the request.

        Args:
            request: The outgoing MCP request, with its body already read.

        Yields:
            The signed request.
        """
        signed = AWSRequest(
            method=request.method,
            url=str(request.url),
            data=request.content,
            headers={k: v for k, v in request.headers.items() if k.lower() == "content-type"},
        )
        frozen = self.credentials.get_frozen_credentials()
        SigV4Auth(frozen, self.service, self.region).add_auth(signed)
        for name in ("Authorization", "X-Amz-Date", "X-Amz-Security-Token"):
            if name in signed.headers:
                request.headers[name] = signed.headers[name]
        yield request


@asynccontextmanager
async def gateway_transport(url: str, auth: httpx.Auth) -> AsyncIterator[Any]:
    """Open one MCP streamable-HTTP session to the Gateway over a signing HTTP client."""
    async with httpx.AsyncClient(auth=auth, timeout=httpx.Timeout(30.0, read=300.0)) as client:
        async with streamable_http_client(url, http_client=client) as streams:
            yield streams


def gateway_client(url: str, region: str, session: Any) -> MCPClient:
    """Build an MCP client for the Gateway, signed with the session's credentials.

    Args:
        url: The Gateway's MCP URL.
        region: The Gateway's region.
        session: The boto3 session whose credentials sign each request.

    Returns:
        An unstarted ``MCPClient``.

    Raises:
        RuntimeError: The session has no credentials.
    """
    credentials = session.get_credentials()
    if credentials is None:
        raise RuntimeError("No AWS credentials are available to sign AgentCore Gateway requests")
    auth = SigV4HTTPXAuth(credentials, region)
    return MCPClient(lambda: gateway_transport(url, auth), startup_timeout=30)


def diagnostic_tools(client: Any) -> list[MCPAgentTool]:
    """List the Gateway's diagnostics tools and offer them under their upstream names.

    Every page of ``tools/list`` is read. Only ``AgentEatsDiagnostics___`` tools are kept,
    ``describe_target`` is kept from the model, and each tool still calls the Gateway by
    its prefixed name.

    Args:
        client: A started MCP client for the Gateway.

    Returns:
        The model's tools.

    Raises:
        RuntimeError: The Gateway offered no diagnostics tool.
    """
    listed: list[Any] = []
    token = None
    while True:
        page = client.list_tools_sync(token)
        listed.extend(page)
        token = page.pagination_token
        if token is None:
            break
    offered = [
        MCPAgentTool(item.mcp_tool, client, name_override=item.mcp_tool.name[len(GATEWAY_PREFIX) :])
        for item in listed
        if item.mcp_tool.name.startswith(GATEWAY_PREFIX)
        and item.mcp_tool.name != GATEWAY_PREFIX + TARGET_TOOL
    ]
    if not offered:
        raise RuntimeError("The Gateway offered no diagnostics tools")
    return offered


_TARGET_FIELDS = frozenset(field.name for field in fields(upstream.ResolvedTarget))


def gateway_target(client: Any, databases: tuple[str, ...]) -> upstream.ResolvedTarget:
    """Ask the diagnostics target for the event's resolved database.

    Args:
        client: A started MCP client for the Gateway.
        databases: The logical databases this Runtime is configured for; the target must
            pin exactly these, or its logical-database guard would differ from this one.

    Returns:
        The upstream ``ResolvedTarget``, rebuilt field for field.

    Raises:
        RuntimeError: The call failed, did not return exactly the target's fields, or pins
            other logical databases.
    """
    result = client.call_tool_sync(
        f"describe-target-{uuid.uuid4().hex}", GATEWAY_PREFIX + TARGET_TOOL, {}
    )
    texts = [block["text"] for block in result.get("content", []) if "text" in block]
    try:
        payload = (
            json.loads(texts[0]) if result.get("status") == "success" and len(texts) == 1 else {}
        )
    except json.JSONDecodeError:
        payload = {}
    target = payload.get("result") if isinstance(payload, dict) else None
    if (
        not isinstance(target, dict)
        or set(target) != _TARGET_FIELDS
        or not isinstance(target["logical_databases"], list)
        or tuple(target["logical_databases"]) != databases
    ):
        detail = payload.get("error") if isinstance(payload, dict) else None
        raise RuntimeError(f"describe_target did not return the event's target: {detail or texts}")
    return upstream.ResolvedTarget(
        **{**target, "logical_databases": tuple(target["logical_databases"])}
    )


def error_code(exception: BaseException) -> str:
    """Return a botocore ``ClientError``'s code, or an empty string for any other exception."""
    if isinstance(exception, ClientError):
        return str(exception.response.get("Error", {}).get("Code", ""))
    return ""


class TransientModelRetryStrategy(ModelRetryStrategy):
    """Retry throttling and Bedrock's transient server and stream errors, and log each retry.

    Strands retries only ``ModelThrottledException``. A ``serviceUnavailableException`` raised
    inside the ConverseStream event stream is a ``ClientError`` that botocore's own retries never
    see, so without this class it ends the whole investigation. Validation, access and
    context-window errors keep their codes out of the set and are never retried.
    """

    def is_retryable(self, exception: Exception) -> bool:
        """Accept what Strands accepts plus Bedrock's documented transient error codes."""
        return super().is_retryable(exception) or error_code(exception) in TRANSIENT_BEDROCK_CODES

    async def _handle_after_model_call(self, event: AfterModelCallEvent) -> None:
        """Run the Strands policy, then log a retry or the exhaustion of the attempts."""
        attempt = self._current_attempt
        exception = event.exception
        await super()._handle_after_model_call(event)
        if exception is None or event.stop_response is not None:
            return
        if not self.is_retryable(exception):
            return
        detail = error_code(exception) or type(exception).__name__
        if event.retry:
            logger.warning(
                "Model call failed with %s; retry %d of %d after %d s: %s",
                detail,
                attempt + 1,
                self._max_attempts - 1,
                self._calculate_delay(attempt),
                exception,
            )
        else:
            logger.warning(
                "Model call failed with %s; %d attempts used, not retrying: %s",
                detail,
                self._max_attempts,
                exception,
            )


def assemble(
    config: upstream.AgentConfig, client: Any, session: Any
) -> tuple[Agent, upstream.ResolvedTarget]:
    """Assemble the agent as the vendored ``build_agent`` does, with Gateway tools and caching.

    Input is about 96% of an investigation's tokens, because every turn sends the instructions,
    the skill, the tool definitions and each result so far again
    (``docs/evidence/model-usage-2026-10-06.md``). The ``auto`` strategy puts a Bedrock cache
    point after the newest message, so a turn reads that prefix from the cache. Both runs of a
    comparison are assembled here, so they cache the same way.

    Args:
        config: The workshop configuration, with the condition's skills.
        client: A started MCP client for the Gateway.
        session: The boto3 session for the Bedrock model.

    Returns:
        The agent and the target its system prompt describes.
    """
    target = gateway_target(client, config.databases)
    tools: list[Any] = [*diagnostic_tools(client)]
    model = BedrockModel(
        boto_session=session,
        model_id=config.model_id,
        cache_config=CacheConfig(strategy="auto"),
        boto_client_config=upstream._bedrock_config().merge(
            Config(read_timeout=120, retries={"total_max_attempts": 2, "mode": "standard"})
        ),
    )
    agent = Agent(
        name=config.agent_name,
        model=model,
        tools=tools,
        system_prompt=upstream.render_system_prompt(
            target, config.region, upstream.load_skills(config.skills), config.apply
        ),
        tool_executor=SequentialToolExecutor(),
        plugins=[upstream.ToolSequencePlugin()],
        callback_handler=null_callback_handler,
        retry_strategy=TransientModelRetryStrategy(
            max_attempts=MODEL_ATTEMPTS,
            initial_delay=MODEL_RETRY_INITIAL_DELAY,
            max_delay=MODEL_RETRY_MAX_DELAY,
        ),
    )
    agent.description = upstream._AGENT_DESCRIPTION
    upstream._install_max_tokens_retry(agent)
    return agent, target


def metrics_floor(value: str | None) -> datetime | None:
    """Parse the live run's start, the earliest instant a metric read may begin.

    Args:
        value: An ISO 8601 time with a UTC offset (``Z`` or ``+hh:mm``), or None.

    Returns:
        The instant in UTC, or None when ``value`` is None.

    Raises:
        ValueError: ``value`` is not an ISO 8601 time with an offset.
    """
    if value is None:
        return None
    try:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("metrics_since must be an ISO 8601 time with a UTC offset") from None
    if moment.tzinfo is None:
        raise ValueError("metrics_since must be an ISO 8601 time with a UTC offset")
    return moment.astimezone(UTC)


class Investigation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["midweek", "friday", "superbowl"]
    arm: Literal["baseline", "skill"]
    skill: str = Field(default="", max_length=32000)
    #: The live run's start, sent identically for both arms of a comparison. Absent outside a
    #: live run, and then the agent's metric reads are as the tools define them.
    metrics_since: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def metrics_since_is_a_time(self):
        metrics_floor(self.metrics_since)
        return self

    @model_validator(mode="after")
    def skill_condition(self):
        if (self.arm == "baseline" and self.skill) or (
            self.arm == "skill" and not self.skill.strip()
        ):
            raise ValueError("The baseline loads no skill; the skill condition requires one")
        return self


class InvestigationBudget(RuntimeError):
    pass


def omit_audit_records(*_args: Any, **_kwargs: Any) -> None:
    """The comparison receipt retains answers; this Runtime does not parse audit blocks.

    Disabling the upstream logger alone still runs its synchronous heading regexes after
    generation. Long whitespace runs make that scan block the event loop, so even an
    asyncio deadline cannot interrupt it. Keep the vendored retry/continuation behavior,
    but omit this unused post-processing hook in both arms.
    """


def configure_upstream_logging() -> None:
    upstream.logger.setLevel(logging.ERROR)
    upstream.audit_logger.disabled = True
    upstream.log_audit_records = omit_audit_records


#: Diagnostic calls that may run, refused calls allowed beside them, and model turns: thirty
#: sequential calls need up to 31 turns including the final synthesis, four more allow a retry,
#: and each refused call may cost a turn of its own.
TOOL_CALLS = 30
REFUSED_CALLS = 10
MODEL_TURNS = TOOL_CALLS + 5 + REFUSED_CALLS
#: No new model turn starts after an investigation has run this long, so the answer can still
#: be written inside ``INVOCATION_SECONDS``.
MODEL_TURN_SECONDS = 600
#: The most tokens the model may write in one turn. Opus 5 shares this ceiling between reasoning,
#: tool calls and answer; a 4K ceiling repeatedly truncated tool calls and final recommendations.
AGENT_MAX_TOKENS = 32000
#: How much of a call's arguments its log line keeps: enough for any diagnostic query.
LOGGED_ARGUMENTS = 4000
BUDGET_SPENT = (
    "The diagnostic tool budget is exhausted. Make no further tool calls. "
    "Give your final recommendation from the observations already obtained "
    "and state any remaining evidence gaps."
)


class Observations:
    def __init__(self, config: Any, target: Any, metrics_since: datetime | None = None) -> None:
        self.config, self.target = config, target
        #: No windowed tool starts before this instant (``bound_window``); None leaves them as is.
        self.metrics_since = metrics_since
        self.records: list[dict] = []
        #: Each record's tool-use ID, kept apart so the retained records stay byte-identical.
        self.tool_use_ids: list[str | None] = []
        #: Calls that ran, calls the boundary refused, and every call asked for, in order.
        self.calls = 0
        self.refused = 0
        self.asked = 0
        self.models = 0
        self.started = time.monotonic()

    def before_model(self, event: BeforeModelCallEvent):
        self.models += 1
        logger.info("Model cycle %s; completed tool calls %s", self.models, len(self.records))
        if self.models > MODEL_TURNS or time.monotonic() - self.started > MODEL_TURN_SECONDS:
            raise InvestigationBudget("The bounded investigation budget was exhausted")

    def refusal(self, name: str, args: dict) -> str | None:
        """Why the boundary refuses this call before dispatch, or None. The words name the fix,
        so the agent can correct its next call rather than repeat this one."""
        if name == "execute_read_only_db_query":
            # Text as the diagnostics Lambda reads it: a ``sql`` that is not text is refused as a
            # statement that does not parse, one refused call, not an error in this hook.
            sql = str(args.get("sql", ""))
            reason = block_reason(sql) or read_only_block_reason(sql, plan_only=True)
            if reason:
                return f"Read-only diagnostic boundary: {reason}"
        # Database identifiers (writer, reader, cluster names) are pinned at the boundary,
        # by the diagnostics Lambda and the Cedar statements, from one configured list.
        # A region or logical database that is present must match, as it must there.
        if args.get("region") is not None and args["region"] != self.config.region:
            return (
                "This invocation is restricted to the configured workshop region: "
                f"use region {self.config.region}."
            )
        if args.get("database") is not None and args["database"] not in self.config.databases:
            allowed = ", ".join(self.config.databases)
            return (
                f"This database is outside the configured workshop scope: use database {allowed}. "
                "Each lab's tables are a schema inside it (for example midweek or weekend), "
                "not a database of their own."
            )
        return None

    def bound_window(self, name: str, args: dict) -> str | None:
        """Keep a windowed tool's ``start_time`` at or after the run's start, in place.

        The tools read a missing, empty or falsy time as omitted, so those are treated as
        omitted here too. An omitted or earlier ``start_time`` becomes the run's start, so
        the tool's own 24-hour default and a wider window the model asks for both read from
        the run's start. The change is made on the call's arguments after the model wrote
        them, so the model cannot widen it, and it is the same for both arms.

        Returns:
            Why the call is refused, or None: a time the tool could not read, or an
            ``end_time`` at or before the run's start (an empty window).
        """
        if self.metrics_since is None or name not in WINDOWED_TOOLS:
            return None
        floor = self.metrics_since.isoformat(timespec="seconds").replace("+00:00", "Z")
        try:
            start = self._asked_time(args, "start_time")
            end = self._asked_time(args, "end_time")
        except ValueError as error:
            return str(error)
        if end is not None and end <= self.metrics_since:
            return (
                f"This investigation covers the live run, which started at {floor}. "
                f"Ask for a window that ends after {floor}."
            )
        if start is None or start < self.metrics_since:
            logger.info(
                "Window bound: %s start_time %r becomes %s", name, args.get("start_time"), floor
            )
            args["start_time"] = floor
        return None

    @staticmethod
    def _asked_time(args: dict, field: str) -> datetime | None:
        """The time a call asked for, None when blank as the tools read it, else a refusal."""
        value = args.get(field)
        if not value or (isinstance(value, str) and not value.strip()):
            return None
        if not isinstance(value, str):
            raise ValueError(f"{field}: not a valid ISO-8601 timestamp. Got: {value!r}")
        return upstream._parse_time(value, field_name=field)

    def before_tool(self, event: BeforeToolCallEvent):
        self.asked += 1
        name = event.tool_use["name"]
        args = event.tool_use.get("input", {})
        windowed = self.bound_window(name, args)
        shown = json.dumps(args, sort_keys=True, default=str)[:LOGGED_ARGUMENTS]
        # The arguments go to the Runtime log, beside the trace, so a refused call's SQL is
        # visible too: a call refused here never reaches the Gateway or its spans.
        logger.info("Tool call %s: %s %s", self.asked, name, shown)
        reason = self.refusal(name, args) or windowed
        if reason:
            self.refused += 1
            event.cancel_tool = reason if self.refused <= REFUSED_CALLS else BUDGET_SPENT
            logger.warning("Tool call %s refused: %s", self.asked, event.cancel_tool)
            return
        if self.calls >= TOOL_CALLS:
            event.cancel_tool = BUDGET_SPENT
            logger.warning("Tool call %s refused: %s", self.asked, BUDGET_SPENT)
            return
        self.calls += 1

    def after_tool(self, event: AfterToolCallEvent):
        output = tool_output(event.result)
        if (
            len(output) > 100000
            or sum(len(row["output"]) for row in self.records) + len(output) > 250000
        ):
            raise InvestigationBudget(
                "Tool evidence exceeded the retained-response limit; the attempt is incomplete"
            )
        logger.info("Tool call completed: %s", event.tool_use["name"])
        self.records.append(
            {
                "tool": event.tool_use["name"],
                "observed_at": now(),
                "status": tool_status(event.result),
                "output": output,
            }
        )
        tool_use_id = event.tool_use.get("toolUseId")
        valid = isinstance(tool_use_id, str) and tool_use_id
        self.tool_use_ids.append(tool_use_id if valid else None)


def workshop_config() -> upstream.AgentConfig:
    """Resolve the vendored configuration for one workshop condition, before its skill.

    Returns:
        The configuration with no skills, no query printing and no change-apply mode.
        OpenTelemetry comes from the image's ``opentelemetry-instrument``, not from the
        vendored ``enable_otel`` flag: ``configure_otel`` only sets environment defaults,
        one of them a console span export, so it is not called.

    Raises:
        RuntimeError: The default database, logical databases or region do not describe
            the configured workshop cluster.
    """
    config = replace(
        upstream.build_config(),
        skills=(),
        print_queries=False,
        apply=False,
        agent_name="AgentEats Agent",
    )
    expected_cluster = os.environ["AURORA_CLUSTER_ARN"]
    if (
        not config.db_instance_id
        or not config.databases
        or config.region != expected_cluster.split(":")[3]
    ):
        raise RuntimeError("The workshop target is incomplete")
    return config


def investigation_prompt(
    scenario: str,
    target: upstream.ResolvedTarget,
    config: upstream.AgentConfig,
    tools: set[str],
    bounded: bool = False,
) -> str:
    """Build the one user turn both conditions receive.

    ``bounded`` adds ``WINDOW_SENTENCE``: the metric reads start at the live run.
    """
    proxy = PROXY_SENTENCE if PROXY_TOOLS <= tools else ""
    window = f"{WINDOW_SENTENCE} " if bounded else ""
    return (
        f"{PROMPTS[scenario]}\nTarget: {target.instance_name} in {config.region}; "
        f"logical databases: {', '.join(config.databases)}. Investigate the current incident "
        f"using your live tools. {proxy}{window}State material gaps if the incident is absent or evidence is unavailable. "
        "Use at most 30 diagnostic tool calls, then provide your recommendation from the evidence obtained. "
        "Do not keep retrying access-denied queries; explain the missing evidence and the owner needed. "
        "This is a read-only investigation; no recovery has been executed by this invocation."
    )


async def run_agent(
    agent: Agent, prompt: str, *, timeout: float = INVOCATION_SECONDS
) -> tuple[Any, str | None]:
    """Run the agent within the invocation budget, keeping partial output on failure."""
    try:
        async with asyncio.timeout(timeout):
            return await agent.invoke_async(prompt), None
    except Exception as cause:
        # Preserve partial output and observations; never promote a timeout to a completed answer.
        # A Bedrock error ends with its code, such as serviceUnavailableException, so the
        # backend can tell a transient model error from any other failure.
        names = [type(cause).__name__]
        nested = cause.__cause__
        while nested is not None and len(names) < 3:
            names.append(type(nested).__name__)
            nested = nested.__cause__
        code = next((error_code(item) for item in (cause, cause.__cause__) if error_code(item)), "")
        if code:
            names.append(code)
        return None, ":".join(names)


def prompt_digest(system_prompt: str, user_prompt: str) -> str:
    """SHA-256 of the exact prompt pair the model received.

    The digest covers ``{"system": ..., "user": ...}`` as compact JSON with sorted keys, so
    a report shows whether two arms or two runs saw the same prompts.
    """
    pair = {"system": system_prompt, "user": user_prompt}
    encoded = json.dumps(pair, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def answer_segments(agent: Agent) -> list[str]:
    """Every assistant text segment, in order; reasoning and tool inputs are not the answer."""
    # The upstream agent can continue after a max-token response. str(result) contains
    # only the last continuation, so retain every assistant text segment.
    return [
        block["text"]
        for message in agent.messages
        if message.get("role") == "assistant"
        for block in message.get("content", [])
        if isinstance(block.get("text"), str) and block["text"].strip()
    ]


def public_answer(agent: Agent) -> str:
    """Join every assistant text segment into the answer the judges grade."""
    return "\n\n".join(answer_segments(agent))


def record_completion(
    result: dict, session_id: str | None, agent: Any, observations: Observations
) -> None:
    """Write the completion record on its own span, only when the experiment sets it.

    No workshop Runtime sets ``AGENTEATS_COMPLETION_RECORD``, so this writes nothing there.
    Any failure to build, serialize or write the record is logged with its type and counts
    and swallowed, so the invocation and its response are unchanged. The evaluator is
    designed to treat a missing record as incomplete; see
    docs/superpowers/specs/2026-10-03-managed-evaluation-experiment-design.md, section 6.2.
    """
    if os.environ.get(completion.SETTING) != "1":
        return
    try:
        record = completion.completion_record(
            result,
            session_id=session_id,
            segments=answer_segments(agent),
            tool_use_ids=observations.tool_use_ids,
        )
        serialized = completion.canonical_json(record)
        tracer = trace.get_tracer("agenteats.runtime")
        with tracer.start_as_current_span(completion.SPAN_NAME) as span:
            span.set_attribute(completion.ATTRIBUTE, serialized)
    except Exception as error:
        logger.error(
            "Completion record not written: %s (%d tool-use IDs, %d observations)",
            type(error).__name__,
            len(observations.tool_use_ids),
            len(observations.records),
        )


async def investigate(payload: Investigation, session_id: str | None = None) -> dict:
    started_at, started = now(), time.monotonic()
    config = workshop_config()
    url, gateway_region = gateway_endpoint()
    session = boto3.Session(region_name=config.region)
    client = gateway_client(url, gateway_region, session)
    async with asyncio.timeout(30):
        await asyncio.to_thread(client.start)
    try:
        # A unique temporary file avoids any skill or conversation state crossing invocations.
        with tempfile.TemporaryDirectory(prefix="agenteats-skill-") as directory:
            if payload.arm == "skill":
                path = Path(directory) / "SKILL.md"
                path.write_text(payload.skill)
                config = replace(config, skills=(str(path),))
            # Answers are retained in receipts, so the vendored audit log stays off. The
            # exported Strands spans carry no prompts, skills or answers, but their tool spans
            # carry each call's arguments and results; that is what makes each arm's trace
            # show the queries it ran.
            configure_upstream_logging()
            logger.info("Assembling the %s condition from the Gateway", payload.arm)
            async with asyncio.timeout(90):
                agent, target = await asyncio.to_thread(assemble, config, client, session)
            if target.cluster_arn != os.environ["AURORA_CLUSTER_ARN"]:
                raise RuntimeError(
                    "The Gateway's target differs from the configured workshop cluster"
                )
            agent.model.update_config(max_tokens=AGENT_MAX_TOKENS)
            observations = Observations(config, target, metrics_floor(payload.metrics_since))
            agent.hooks.add_callback(BeforeModelCallEvent, observations.before_model)
            agent.hooks.add_callback(BeforeToolCallEvent, observations.before_tool)
            agent.hooks.add_callback(AfterToolCallEvent, observations.after_tool)
            tools = sorted(agent.tool_names)
            prompt = investigation_prompt(
                payload.scenario, target, config, set(tools), observations.metrics_since is not None
            )
            digest = prompt_digest(str(agent.system_prompt), prompt)
            result, error = await run_agent(
                agent, prompt, timeout=max(0, INVOCATION_SECONDS - (time.monotonic() - started))
            )
            logger.info("Investigation returned: %s", error or "completed")
            answer, cut = bounded_answer(public_answer(agent))
    finally:
        logger.info("Closing the Gateway session")
        try:
            async with asyncio.timeout(GATEWAY_CLOSE_SECONDS):
                await asyncio.to_thread(client.stop, None, None, None)
            logger.info("Gateway session closed")
        except Exception as cleanup_error:
            # Do not discard a retained answer or observations because closing MCP stalled.
            logger.warning("Gateway cleanup failed: %s", type(cleanup_error).__name__)
    live = [row for row in observations.records if row["status"] == "success"]
    result_body = {
        "agent": "agenteats-dba-agent",
        "agent_source_revision": SOURCE_REVISION,
        "source_revision": workshop_source_revision(),
        "cluster_arn": target.cluster_arn,
        "model_id": config.model_id,
        "tools": tools,
        "prompt_sha256": digest,
        "status": "COMPLETED" if result is not None and live and not cut else "ERROR",
        "error_type": error
        or ("AnswerTooLong" if cut else None)
        or (None if live else "NoLiveObservations"),
        "answer": answer,
        "answer_sha256": hashlib.sha256(answer.encode()).hexdigest() if answer else None,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "usage": dict(result.metrics.accumulated_usage) if result is not None else {},
        "invocation": {
            "started_at": started_at,
            "completed_at": now(),
            "observations": observations.records,
        },
    }
    record_completion(result_body, session_id, agent, observations)
    return result_body


def current_trace_id() -> str | None:
    """Return the sampled trace's ID as 32 lowercase hex; None when no trace is recorded."""
    context = trace.get_current_span().get_span_context()
    if not context.is_valid or not context.trace_flags.sampled:
        return None
    return format(context.trace_id, "032x")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Fail closed at startup: without the Gateway URL the Runtime never becomes healthy."""
    gateway_endpoint()
    yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(RequestBodyLimitMiddleware)
active = asyncio.Lock()


@app.get("/ping")
async def ping():
    return {"status": "HealthyBusy" if active.locked() else "Healthy"}


@app.post("/invocations")
async def invoke(payload: Investigation, request: Request):
    authorization = request.headers.get("authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Cognito access token required")
    try:
        await asyncio.to_thread(
            access_subject,
            authorization[7:],
            os.environ["COGNITO_ISSUER"],
            os.environ["COGNITO_CLIENT_ID"],
        )
    except Exception:
        raise HTTPException(401, "Cognito access token rejected") from None
    if active.locked():
        raise HTTPException(409, "An investigation is already active in this runtime session")
    async with active:
        logger.info("Authenticated invocation accepted: %s/%s", payload.scenario, payload.arm)
        try:
            session_id = request.headers.get("x-amzn-bedrock-agentcore-runtime-session-id")
            return {**await investigate(payload, session_id), "trace_id": current_trace_id()}
        except Exception as error:
            logger.error("Invocation failed: %s", type(error).__name__)
            raise HTTPException(500, "The investigation could not complete") from None
