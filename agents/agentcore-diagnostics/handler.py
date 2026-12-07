"""AgentEats diagnostics: the Gateway target that runs the DBA agent's read-only tools.

The vendored investigation module is imported unchanged, and its seven tools are built
with ``build_config()`` and a ``TargetResolver`` exactly as ``build_agent`` builds them,
so names, schemas and behaviour match what the agent was built with. Three first-party
tools join them: ``describe_db_proxy``, ``extract_proxy_metric`` and ``describe_target``.

Every call passes the tool-boundary guards before any AWS call: the workshop's parsed SQL
allowlist, the event's region, database identifiers and proxy, and the tool's own
argument names. A database or Logs Insights result larger than 100 KB returns its leading rows,
cut to 20,000 bytes, with ``truncated: true`` and the row counts; any other tool's oversize
result is refused. When the Data API cannot return a column's type, one plain SELECT is
retried once with every column read as JSON text. The Lambda never raises: success is ``{"result": ...}`` and every refusal or
failure is ``{"error": "..."}``, both plain JSON.
"""

from __future__ import annotations

import json
import os
import re
import traceback
from dataclasses import dataclass
from typing import Any

import apg_investigation_agent as upstream
import boto3
import botocore.session
import proxy_tools
import target_tools
from aurora_pg_guardrails.allowlist import ast, block_reason, parse_sql, read_only_block_reason
from botocore import UNSIGNED
from botocore.config import Config

#: Verbatim copy of ``workshop/live/diagnostics_policies.py``; this file ships without it
#: and a parity test pins the two.
TARGET_NAME = "AgentEatsDiagnostics"
PREFIX = f"{TARGET_NAME}___"
#: The arguments pinned to the event, here and in the Cedar statements.
PINNED_ARGUMENTS = ("region", "database_identifier", "proxy_name")
RESULT_LIMIT_BYTES = 100_000
#: The size a result above ``RESULT_LIMIT_BYTES`` is cut to, note included. It is far below the
#: limit because the Runtime ends an investigation as incomplete when one tool output exceeds
#: 100,000 characters or all retained outputs exceed 250,000, so a cut result must leave room
#: for several more calls after the Gateway envelope.
TRUNCATED_RESULT_BYTES = 20_000
#: The tools whose list results are cut to their leading rows instead of refused when too large.
TRUNCATABLE_TOOLS = frozenset({"execute_read_only_db_query", "execute_read_only_cwli_query"})
NARROW_ADVICE = "Narrow the query, the columns or the time window."
TEXT_RETRY_NOTE = (
    "The Data API cannot return some column types, so this statement was run again with every "
    "row read as JSON text: values such as intervals came back as text, and a repeated column "
    "name keeps only its last value."
)
#: Verbatim copy of ``diagnostics_policies.RDS_NAME``: the names the Cedar statements accept.
IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9-]{0,62}")
_SCHEMA_KEYS = ("type", "description")
#: Properties the Gateway schema must declare although the Strands spec cannot: upstream
#: ``extract_cw_metric`` takes ``dict[str, str]`` dimensions and, given none it recognises,
#: substitutes the writer instance. Declaring the two identifier dimensions keeps a Gateway
#: that drops undeclared keys from silently reading the wrong resource.
_DECLARED_PROPERTIES = {
    ("extract_cw_metric", "dimensions"): {
        "DBInstanceIdentifier": {
            "type": "string",
            "description": "The in-scope instance name, for an instance-level metric.",
        },
        "DBClusterIdentifier": {
            "type": "string",
            "description": "The in-scope cluster name, for a cluster-level metric.",
        },
    }
}


@dataclass(frozen=True)
class Scope:
    """The event's pinned identity and the tools that act within it."""

    region: str
    database_identifiers: frozenset[str]
    proxy_name: str | None
    tools: dict[str, Any]


def database_identifiers(value: str | None) -> frozenset[str]:
    """Parse ``AGENTEATS_DATABASE_IDENTIFIERS``: the writer, reader and cluster names.

    Args:
        value: The comma-separated names, the same list the Cedar statements render.

    Returns:
        The names in scope.

    Raises:
        ValueError: The list is empty or holds something other than an RDS name.
    """
    names = [item.strip() for item in (value or "").split(",") if item.strip()]
    if not names:
        raise ValueError("AGENTEATS_DATABASE_IDENTIFIERS must name the writer, reader and cluster")
    malformed = [name for name in names if not IDENTIFIER.fullmatch(name)]
    if malformed:
        raise ValueError(
            f"AGENTEATS_DATABASE_IDENTIFIERS holds a malformed identifier: {malformed}"
        )
    return frozenset(names)


def build_scope(session: Any = None) -> Scope:
    """Build the tools and the event scope from the Lambda's environment.

    Args:
        session: A boto3 session; a new one for the configured region when None.

    Returns:
        The scope: region, in-scope database identifiers
        (``AGENTEATS_DATABASE_IDENTIFIERS``), the proxy (``AGENTEATS_PROXY_NAME``) and
        every tool by name.

    Raises:
        ValueError: A pin is missing, so the Lambda would fail open: no ``APG_SECRET_ARN``,
            ``APG_DATABASES``, ``APG_DB_INSTANCE_ID`` or database identifiers.
    """
    config = upstream.build_config()
    if not config.databases:
        raise ValueError("APG_DATABASES must name the logical databases in scope")
    if not config.db_instance_id:
        raise ValueError("APG_DB_INSTANCE_ID must name the event's writer instance")
    identifiers = database_identifiers(os.environ.get("AGENTEATS_DATABASE_IDENTIFIERS"))
    session = session or boto3.Session(region_name=config.region)
    upstream.set_print_queries(config.print_queries)
    resolver = upstream.TargetResolver(
        session,
        default_region=config.region,
        secret_arn=config.secret_arn,
        default_database_id=config.db_instance_id,
        logical_databases=config.databases,
        account_id=config.account_id,
    )
    proxy = os.environ.get("AGENTEATS_PROXY_NAME", "").strip() or None
    tools = [
        *upstream.build_tools(resolver),
        *proxy_tools.build_proxy_tools(session, config.region, proxy),
        *target_tools.build_target_tools(resolver, config),
    ]
    return Scope(
        region=config.region,
        database_identifiers=identifiers,
        proxy_name=proxy,
        tools={tool.tool_name: tool for tool in tools},
    )


_SCOPE: Scope | None = None


def scope() -> Scope:
    """Return the scope for this Lambda container, building it on the first call."""
    global _SCOPE
    if _SCOPE is None:
        _SCOPE = build_scope()
    return _SCOPE


def _pin_refusal(scope: Scope, arguments: dict[str, Any]) -> str | None:
    # A pinned argument that is present must match, exactly as the Cedar statements
    # require; "" is present, so it is refused rather than read as the default.
    if "region" in arguments and arguments["region"] != scope.region:
        return f"This target is restricted to the workshop region {scope.region!r}."
    identifier = arguments.get("database_identifier")
    if "database_identifier" in arguments and identifier not in scope.database_identifiers:
        return f"This target is restricted to the workshop cluster; {identifier!r} is not in scope."
    proxy = arguments.get("proxy_name")
    if "proxy_name" in arguments and proxy != scope.proxy_name:
        return f"This target is restricted to the workshop proxy; {proxy!r} is not in scope."
    return None


def refusal(scope: Scope, name: str, arguments: dict[str, Any]) -> str | None:
    """Name the first guard the call fails, before any AWS call.

    Args:
        scope: The event scope.
        name: The unprefixed tool name, already known to be in ``scope.tools``.
        arguments: The call's arguments with null values removed.

    Returns:
        The refusal reason, or None when every guard passes.
    """
    properties = scope.tools[name].tool_spec["inputSchema"]["json"].get("properties", {})
    unknown = sorted(set(arguments) - set(properties))
    if unknown:
        return f"Unknown argument for {name}: {', '.join(unknown)}"
    pinned = _pin_refusal(scope, arguments)
    if pinned:
        return pinned
    if name == "execute_read_only_db_query":
        sql = str(arguments.get("sql", ""))
        reason = block_reason(sql) or read_only_block_reason(sql, plan_only=True)
        if reason:
            return f"Read-only diagnostic boundary: {reason}"
    return None


def _encoded_size(payload: dict[str, Any]) -> int:
    # ASCII escaping is the largest form of the text, so no later re-serialization can grow it.
    return len(json.dumps(payload, default=str, ensure_ascii=True).encode())


def _truncated_payload(rows: list[Any], notes: tuple[str, ...]) -> dict[str, Any] | None:
    """Keep the most leading rows whose whole payload, notes included, fits the cut size."""
    total = len(rows)

    def build(count: int) -> dict[str, Any]:
        note = " ".join(
            [
                *notes,
                f"The result was above the {RESULT_LIMIT_BYTES}-byte limit, so only the first "
                f"{count} of {total} rows are shown (cut to at most {TRUNCATED_RESULT_BYTES} "
                f"bytes). {NARROW_ADVICE}",
            ]
        )
        return {
            "result": rows[:count],
            "truncated": True,
            "rows_returned": count,
            "total_rows": total,
            "note": note,
        }

    low, high = 0, total - 1
    if _encoded_size(build(0)) > TRUNCATED_RESULT_BYTES:
        return None
    while low < high:
        middle = (low + high + 1) // 2
        if _encoded_size(build(middle)) <= TRUNCATED_RESULT_BYTES:
            low = middle
        else:
            high = middle - 1
    return build(low)


def bounded(
    result: Any, *, truncatable: bool = False, notes: tuple[str, ...] = ()
) -> dict[str, Any]:
    """Wrap a tool result as plain JSON, bounding it by the size limit.

    Args:
        result: The tool's return value; values JSON cannot encode become strings.
        truncatable: Whether a list result may be cut to its leading rows when too large.
        notes: Short sentences for the model, joined into a ``note`` field.

    Returns:
        ``{"result": result}`` as plain JSON types, with a ``note`` when notes are given.
        An oversize list that may be cut returns the most leading rows that fit in
        ``TRUNCATED_RESULT_BYTES``, note included, with ``truncated: true``, ``rows_returned``,
        ``total_rows`` and the advice to narrow the query. Any other oversize result is an error naming the size.
    """
    payload: dict[str, Any] = {"result": result}
    if notes:
        payload["note"] = " ".join(notes)
    text = json.dumps(payload, default=str, ensure_ascii=False)
    size = len(text.encode())
    if size > RESULT_LIMIT_BYTES:
        cut = None
        if truncatable and isinstance(result, list):
            cut = _truncated_payload(json.loads(text)["result"], notes)
        if cut is None:
            return {
                "error": f"The result is {size} bytes, above the {RESULT_LIMIT_BYTES}-byte "
                f"limit. {NARROW_ADVICE}"
            }
        return cut
    decoded: dict[str, Any] = json.loads(text)
    return decoded


#: The next step for the database errors an investigation meets most, added to the error the
#: model reads so it changes its query instead of repeating it. The login is statistics-only by
#: design (``scripts/provision-live-agent-reader.py``), and the Data API returns no INTERVAL,
#: xid8 or pg_snapshot value.
DATABASE_HINTS = (
    (
        "UnsupportedResultException",
        "Cast that column to text or a number in the select list, for example "
        "(now() - xact_start)::text, EXTRACT(EPOCH FROM now() - xact_start) or "
        "pg_snapshot_xmin(pg_current_snapshot())::text.",
    ),
    (
        "permission denied for",
        "This login reads PostgreSQL statistics only, never application tables: ask "
        "pg_stat_activity, pg_stat_user_tables, pg_locks, pg_replication_slots and the other "
        "statistics views instead.",
    ),
)


def hinted(message: str) -> str:
    """Add the next step to a database error the model can recover from, if one applies."""
    for marker, hint in DATABASE_HINTS:
        if marker in message:
            return f"{message} {hint}"
    return message


def _single_select(sql: str) -> str | None:
    """The text of ``sql``'s one SELECT (a WITH ... SELECT included), or None.

    PostgreSQL's own parser gives the statement's extent, without its terminating
    semicolon and anything after it, so a trailing ``-- comment`` or ``/* comment */`` after
    the semicolon is left out. EXPLAIN, SHOW, several statements or an unparseable text is None.
    """
    try:
        statements = parse_sql(sql)
    except Exception:  # an unparseable statement is never retried
        return None
    if len(statements) != 1 or not isinstance(statements[0].stmt, ast.SelectStmt):
        return None
    # The guard's parse_sql gives the extent in characters of ``sql`` (libpg_query counts bytes);
    # a length of 0 runs to the end.
    start, length = statements[0].stmt_location or 0, statements[0].stmt_len or 0
    return sql[start : start + length if length else len(sql)].strip() or None


def text_wrapped(sql: str) -> str | None:
    """Wrap one SELECT so the Data API receives each row as a single JSON text value.

    Args:
        sql: The statement the guard already admitted.

    Returns:
        ``SELECT to_jsonb(q.*)::text FROM (<sql>) AS q``, or None when ``sql`` is not a single
        SELECT. The statement is cut to its own extent, without its semicolon or a comment
        after it, and sits on its own lines so a ``--`` comment inside it cannot swallow the
        closing parenthesis.
    """
    inner = _single_select(sql)
    if inner is None:
        return None
    # The inner statement is the one the guard already admitted, and the wrapped text is
    # checked by the same guard again before it runs. ``q.*`` is the whole row even when the
    # statement names a column q, where a bare ``q`` would be that column.
    return f"SELECT to_jsonb(q.*)::text FROM (\n{inner}\n) AS q"  # noqa: S608


def _rows_from_text(rows: Any) -> list[dict[str, Any]] | None:
    """Decode the wrapped statement's one-column rows back into column-named rows."""
    decoded = []
    for row in rows:
        if not isinstance(row, dict) or len(row) != 1:
            return None
        try:
            value = json.loads(str(next(iter(row.values()))))
        except ValueError:
            return None
        if not isinstance(value, dict):
            return None
        decoded.append(value)
    return decoded


def _retry_as_text(scope: Scope, arguments: dict[str, Any]) -> dict[str, Any] | None:
    """Run a statement the Data API could not return once more, every row read as JSON text.

    Returns:
        The success payload, or None when the statement is not a single SELECT, the wrapped
        statement fails the same guards, or the retry fails. The caller then reports the
        original error.
    """
    name = "execute_read_only_db_query"
    wrapped = text_wrapped(str(arguments.get("sql", "")))
    if wrapped is None:
        return None
    retried = {**arguments, "sql": wrapped}
    if refusal(scope, name, retried):
        return None
    try:
        rows = _rows_from_text(scope.tools[name](**retried))
    except Exception:  # the original error is the one the model should read
        return None
    if rows is None:
        return None
    return bounded(rows, truncatable=True, notes=(TEXT_RETRY_NOTE,))


def dispatch(scope: Scope, qualified_name: str, event: dict[str, Any]) -> dict[str, Any]:
    """Run one Gateway tool call through the guards.

    Args:
        scope: The event scope.
        qualified_name: The Gateway's ``AgentEatsDiagnostics___<tool>`` name.
        event: The tool arguments; every value is a caller claim.

    Returns:
        ``{"result": ...}`` or ``{"error": ...}``.
    """
    name = qualified_name.removeprefix(PREFIX)
    if not qualified_name.startswith(PREFIX) or name not in scope.tools:
        return {"error": f"{qualified_name!r} is not a diagnostics tool."}
    arguments = {key: value for key, value in event.items() if value is not None}
    reason = refusal(scope, name, arguments)
    if reason:
        return {"error": reason}
    try:
        return bounded(scope.tools[name](**arguments), truncatable=name in TRUNCATABLE_TOOLS)
    except Exception as error:  # the tool's own refusals and AWS failures reach the model
        message = f"{type(error).__name__}: {error}"
        if name == "execute_read_only_db_query" and "UnsupportedResultException" in message:
            retried = _retry_as_text(scope, arguments)
            if retried is not None:
                return retried
        return {"error": hinted(message)}


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Gateway entry point. It never raises; a failure is an error payload.

    Args:
        event: The tool arguments the Gateway forwards.
        context: The Lambda context; ``client_context.custom["bedrockAgentCoreToolName"]``
            names the target-qualified tool.

    Returns:
        ``{"result": ...}`` or ``{"error": ...}``.
    """
    try:
        name = context.client_context.custom["bedrockAgentCoreToolName"]
        return dispatch(scope(), name, event)
    except Exception as error:  # broad on purpose: a Lambda failure must read as an error
        traceback.print_exc()
        return {"error": f"{type(error).__name__}: {error}"}


def gateway_schema(schema: dict[str, Any], tool: str) -> dict[str, Any]:
    """Reduce a Strands JSON schema to the Gateway's SchemaDefinition.

    The Gateway accepts only ``type``, ``description``, ``properties``, ``required`` and
    ``items``. A ``default`` is dropped (the function's own default applies when the
    argument is omitted); any construct without a single ``type`` is refused.

    Args:
        schema: One Strands schema node.
        tool: The tool name, for the error message.

    Returns:
        The Gateway schema node.

    Raises:
        ValueError: The node has no single string ``type``, such as an ``anyOf`` union.
    """
    if not isinstance(schema.get("type"), str):
        raise ValueError(f"{tool}: the Gateway cannot express schema {sorted(schema)}")
    converted = {key: schema[key] for key in _SCHEMA_KEYS if key in schema}
    if "properties" in schema:
        converted["properties"] = {
            name: gateway_schema(node, tool) for name, node in schema["properties"].items()
        }
    if schema.get("required"):
        converted["required"] = list(schema["required"])
    if "items" in schema:
        converted["items"] = gateway_schema(schema["items"], tool)
    return converted


def tool_catalog() -> list[dict[str, Any]]:
    """Derive the GatewayTarget's inline tool schema from the tools' own Strands specs.

    Building the tools makes no AWS call, so the catalog needs no environment.

    Returns:
        One ToolDefinition per tool, sorted by name, with unprefixed names.
    """
    resolver = upstream.TargetResolver(
        None,
        default_region="",
        secret_arn="",
        default_database_id=None,
        logical_databases=(),
        account_id=None,
    )
    config = upstream.AgentConfig(
        region="",
        model_id="",
        db_instance_id=None,
        secret_arn="",
        log_level="WARNING",
        databases=(),
        cluster_id=None,
        account_id=None,
        skills=(),
        enable_otel=False,
        agent_name="",
        print_queries=False,
        apply=False,
    )
    # Unsigned clients need no keys and never search the credential chain (no IMDS probe). The
    # session default merges into each tool's own client config, so it covers them all.
    core = botocore.session.get_session()
    core.set_default_client_config(Config(signature_version=UNSIGNED))
    session = boto3.Session(botocore_session=core, region_name="us-east-1")
    tools = [
        *upstream.build_tools(resolver),
        *proxy_tools.build_proxy_tools(session, "us-east-1", None),
        *target_tools.build_target_tools(resolver, config),
    ]
    catalog = []
    for spec in sorted((tool.tool_spec for tool in tools), key=lambda spec: spec["name"]):
        schema = gateway_schema(spec["inputSchema"]["json"], spec["name"])
        for (tool, argument), properties in _DECLARED_PROPERTIES.items():
            if tool == spec["name"]:
                schema["properties"][argument]["properties"] = properties
        catalog.append(
            {"name": spec["name"], "description": spec["description"], "inputSchema": schema}
        )
    return catalog
