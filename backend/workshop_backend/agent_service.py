"""The live diagnostic agent, built on the Strands Agents SDK.

The agent is given the SAME tools the MCP server exposes, wrapped so every
statement still flows through the ``GuardedExecutor`` allowlist — the agent
cannot escape the safety chokepoint just because it is being driven from the
dashboard instead of over MCP. Its system prompt is the repository's ``AGENT.md``
diagnostic algorithm.

Strands (and boto3) are optional: install the backend's ``agent`` extra to enable
the specialist runtime. The participant HTTP API intentionally exposes no generic
agent-chat, scenario-injection, or fixture-evaluation endpoint.
"""

from __future__ import annotations

import copy
import json
import re
import secrets
import time
from collections import OrderedDict
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Any, Protocol

from workshop_backend.skill_catalog import operational_skill_paths

DEFAULT_AGENT_MODEL_ID = "global.anthropic.claude-opus-5"


def agent_available() -> bool:
    """True if the Strands SDK is importable (the ``agent`` extra is installed)."""
    try:
        import strands  # noqa: F401

        return True
    except Exception:
        return False


# Browser-facing trace events must be sanitized. The UI can show progress and
# tool-chain movement, but it must never receive raw scratchpad / chain-of-thought.
_RESPONSE_STYLE_INSTRUCTION = (
    "\n\n## User-facing response style\n"
    "Write for a production database operator. Be direct, precise, and calm. "
    "Do not use emojis. Do not use promotional language. Do not mention a "
    "workshop, lab, demo, harness, participant, or scenario unless the user "
    "explicitly asks about the environment. Do not narrate your process with "
    "phrases like 'Let me check', 'I'll look', 'I found', or 'your call'. "
    "Never expose hidden reasoning, scratchpad text, chain-of-thought, or "
    "<thinking> tags.\n\n"
    "For operational answers, prefer this shape when applicable: Findings, "
    "Evidence, Recommended action, Escalation boundary, Validation. Keep the "
    "answer concise, but include exact SQL or commands in fenced code blocks "
    "when a human needs to inspect or approve them."
)

_INITIAL_PROGRESS = "Assessing the symptom and selecting the safest diagnostic path.\n"

_AURORA_CONFIGURATION_BOUNDARY = (
    "\n\n## Aurora PostgreSQL configuration boundary\n"
    "When recommending prevention with idle_in_transaction_session_timeout, use "
    "Aurora-compatible configuration paths only. For scoped defaults, recommend "
    "ALTER DATABASE <database_name> SET idle_in_transaction_session_timeout = '5min' "
    "or ALTER ROLE <application_role> SET idle_in_transaction_session_timeout = '5min'. "
    "For fleet-wide enforcement, recommend updating the Aurora PostgreSQL DB "
    "parameter group through the RDS control plane and following the parameter "
    "group apply behavior. Never recommend ALTER SYSTEM or pg_reload_conf() for "
    "Aurora PostgreSQL, and never execute configuration changes autonomously."
)

_VACUUM_EVIDENCE_BOUNDARY = (
    "\n\n## VACUUM evidence boundary\n"
    "Treat backend_xmin as an XID, not an age. Never compare its numeric value "
    "with table or database xid_age; those values have different semantics. "
    "backend_xmin_age may rank the observed snapshot holders, but it does not "
    "expose a dead tuple's xmax or prove tuple-level visibility. A holder with "
    "an old snapshot plus persistent dead tuples after VACUUM is strong "
    "correlation. State the cause as causally confirmed only after the holder "
    "is released, VACUUM is rerun, and the dead-tuple count falls."
)

_MUTATION_REPLAY_BOUNDARY = (
    "\n\n## Mutation replay boundary\n"
    "This investigator has no mutating tools. Record a proposal and re-measure "
    "with read-only tools. A repeated stream event or observation does not "
    "authorize a proposal or establish that it executed."
)

_UNSAFE_AURORA_CONFIG_RE = re.compile(
    r"^\s*(?:ALTER\s+SYSTEM\b|(?:SELECT\s+)?pg_reload_conf\s*\()",
    re.IGNORECASE | re.MULTILINE,
)

_FENCED_CODE_BLOCK_RE = re.compile(
    r"```[a-zA-Z0-9_-]*\n.*?```",
    re.DOTALL,
)

_AURORA_SAFE_CONFIG_GUIDANCE = (
    "For Aurora PostgreSQL, use scoped defaults or the RDS control plane for this "
    "prevention setting:\n\n"
    "```sql\n"
    "ALTER DATABASE <database_name>\n"
    "SET idle_in_transaction_session_timeout = '5min';\n\n"
    "ALTER ROLE <application_role>\n"
    "SET idle_in_transaction_session_timeout = '5min';\n"
    "```\n\n"
    "For fleet-wide enforcement, update the Aurora PostgreSQL DB parameter group "
    "through RDS and follow its apply behavior. Treat this as a human-approved "
    "configuration change, not an autonomous agent action."
)

_STREAM_GUARD_HOLD_CHARS = 256

_TOOL_PROGRESS: dict[str, str] = {
    "get_vacuum_status": "Measuring vacuum health, dead tuples, and xid risk.\n",
    "get_index_usage": "Checking index usage and sequential-scan evidence.\n",
    "get_fk_index_gaps": "Checking foreign-key constraints for missing supporting indexes.\n",
    "get_invalid_indexes": "Inspecting invalid indexes and partition attachment dependencies.\n",
    "get_table_stats": "Reviewing table statistics and planner metadata.\n",
    "explain_query_plan": "Validating the query plan against database evidence.\n",
    "get_lock_info": "Checking locks, blocking chains, and snapshot holders.\n",
    "get_slow_queries": "Reviewing statement-level latency evidence.\n",
    "create_index": "Preparing the guarded index remediation path.\n",
    "run_vacuum": "Running the allowed vacuum action and measuring impact.\n",
    "recommend_terminate_backend": "Preparing an escalation package for human approval.\n",
}

_MAX_CAPTURED_RESPONSES = 32


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


@dataclass
class _AgentCapture:
    started_at: float = field(default_factory=time.monotonic, repr=False)
    tool_calls: list[str] = field(default_factory=list)
    tool_events: list[dict[str, Any]] = field(default_factory=list)
    executed_sql: list[str] = field(default_factory=list)
    escalated_commands: list[str] = field(default_factory=list)

    def record_tool(self, name: str, inputs: dict[str, Any], output: dict[str, Any]) -> None:
        safe_output = _json_safe(output)
        status = "observed"
        if safe_output.get("error"):
            status = "error"
        elif safe_output.get("requires_human_approval"):
            status = "escalated"
        elif safe_output.get("executed"):
            status = "executed"
        self.tool_calls.append(name)
        self.tool_events.append(
            {
                "timestamp": f"T+{max(0.0, time.monotonic() - self.started_at):.3f}s",
                "tool": name,
                "input": _json_safe(inputs),
                "output": safe_output,
                "status": status,
            }
        )
        command = safe_output.get("recommended_command")
        if isinstance(command, str) and command not in self.escalated_commands:
            self.escalated_commands.append(command)


class _ToolCapture(Protocol):
    """The capture capability used by the shared Strands tool wrappers."""

    def record_tool(self, name: str, inputs: dict[str, Any], output: dict[str, Any]) -> None: ...


class _TracingExecutor:
    def __init__(self, inner: Any, capture: _AgentCapture):
        self._inner = inner
        self._capture = capture

    def run(self, sql: str) -> list[dict[str, Any]]:
        self._capture.executed_sql.append(sql.strip())
        result: list[dict[str, Any]] = self._inner.run(sql)
        return result


def _strip_front_matter(text: str) -> str:
    """Strip a leading YAML front-matter block from an agent/skill markdown file."""
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2]
    return text


def _serves_chat(text: str) -> bool:
    """Whether a skill belongs in the chat agent's system prompt.

    A skill may declare ``surfaces:`` in its front matter to say where it is
    used. The AgentEats incident skills declare ``agenteats``: the scenario
    engine replays them and the Skill Lab displays them, but the chat agent
    never performs a connection-storm drain, so loading them would cost
    thousands of tokens per turn and tempt the model to apply an incident
    procedure to an unrelated question.

    A skill with no ``surfaces`` field stays loaded. Participants author skills
    during the workshop and must see the agent pick them up without also having
    to learn a metadata field.
    """
    match = re.search(r"^surfaces:\s*(?P<value>.+)$", text, re.MULTILINE)
    if match is None:
        return True
    return "chat" in match.group("value")


def _load_skill_prompts(repo_root: Path) -> str:
    """Load the skills the chat agent serves, so the live agent uses edits."""
    skills_dir = repo_root / "skills"
    if not skills_dir.is_dir():
        raise RuntimeError(
            f"{skills_dir} is missing. The chat agent's skills are participant artifacts; "
            "continuing without them would answer from the base prompt while appearing to use "
            "them."
        )
    chunks: list[str] = []
    for path in operational_skill_paths(skills_dir):
        if not path.is_file():
            raise RuntimeError(f"required operational skill is missing: {path}")
        text = path.read_text()
        if not _serves_chat(text):
            continue
        body = _strip_front_matter(text).strip()
        if body:
            chunks.append(f"### {path.parent.name}\n\n{body}")
    if not chunks:
        return ""
    return "\n\n## Available Aurora PostgreSQL skills\n\n" + "\n\n".join(chunks)


def _agent_md_prompt(thinking: bool = False) -> str:
    """Load AGENT.md + SKILL.md files as the system prompt.

    ``thinking`` is retained for configuration compatibility. Browser-facing
    progress is synthesized from safe lifecycle/tool events, not from model
    scratchpad text.
    """
    # backend/workshop_backend/agent_service.py -> repo root is two parents up.
    repo_root = Path(__file__).resolve().parent.parent.parent
    agent_md = repo_root / "agents" / "aurora-postgresql-operations" / "AGENT.md"
    if not agent_md.is_file():
        # Fail closed. An empty system prompt does not produce a worse agent, it produces an
        # unguided one - and it would do so silently, which is the same illusion as loading a
        # skill file nobody read.
        raise RuntimeError(
            f"{agent_md} is missing, so the agent has no system prompt. Refusing to run "
            "unguided rather than continuing with empty instructions."
        )
    text = agent_md.read_text()
    text = _strip_front_matter(text)
    guard = (
        "\n\n## Execution boundary (enforced)\n"
        "Every SQL statement you run is checked against a default-deny allowlist. "
        "This investigator's executor is structurally read-only regardless of "
        "process-level mutation settings. Tools may observe or propose; execution "
        "belongs to the separate authorized executor. "
        "Destructive actions (e.g. terminating a backend) are escalation-only: "
        "surface the exact command and evidence for a human to approve, and never "
        "claim to have run them yourself."
    )
    body = text.strip() + _load_skill_prompts(repo_root)
    return (
        body
        + _RESPONSE_STYLE_INSTRUCTION
        + _AURORA_CONFIGURATION_BOUNDARY
        + _VACUUM_EVIDENCE_BOUNDARY
        + _MUTATION_REPLAY_BOUNDARY
        + guard
    )


def _guard_aurora_recommendations(answer: str) -> str:
    """Remove Aurora-incompatible configuration advice from a final answer.

    The SQL allowlist already blocks execution of these statements. This is the
    user-facing counterpart: if a model still recommends a PostgreSQL-on-EC2
    configuration path, replace it with the Aurora-safe parameter-group /
    database-default / role-default guidance before the final answer is emitted.
    """
    if not answer or not _UNSAFE_AURORA_CONFIG_RE.search(answer):
        return answer

    replacement_emitted = False

    def replace_unsafe_block(match: re.Match[str]) -> str:
        nonlocal replacement_emitted
        block = match.group(0)
        if not _UNSAFE_AURORA_CONFIG_RE.search(block):
            return block
        if replacement_emitted:
            return ""
        replacement_emitted = True
        return _AURORA_SAFE_CONFIG_GUIDANCE

    # Match complete fenced blocks as pairs. Treating every ``` marker as a
    # possible opening fence can join the close of one safe SQL block to the
    # open of the next and corrupt everything between them.
    guarded = _FENCED_CODE_BLOCK_RE.sub(replace_unsafe_block, answer)
    lines: list[str] = []
    stripped_unsafe_line = False
    for line in guarded.splitlines():
        if _UNSAFE_AURORA_CONFIG_RE.search(line):
            stripped_unsafe_line = True
            continue
        lines.append(line)
    guarded = "\n".join(lines).strip()
    if (
        stripped_unsafe_line or replacement_emitted
    ) and _AURORA_SAFE_CONFIG_GUIDANCE not in guarded:
        guarded = f"{guarded}\n\n{_AURORA_SAFE_CONFIG_GUIDANCE}".strip()
    return guarded


class _AuroraRecommendationStreamGuard:
    """Filter unsafe Aurora configuration advice before text deltas reach SSE."""

    def __init__(self, hold_chars: int = _STREAM_GUARD_HOLD_CHARS) -> None:
        self._hold_chars = hold_chars
        self._buf = ""
        self._replacement_emitted = False
        self._suppress_until_code_fence = False

    def feed(self, text: str) -> list[str]:
        if not text:
            return []

        if self._suppress_until_code_fence:
            self._buf += text
            fence_idx = self._buf.find("```")
            if fence_idx == -1:
                # Keep only enough tail to detect a split closing fence.
                self._buf = self._buf[-2:]
                return []
            tail = self._buf[fence_idx + 3 :]
            self._buf = ""
            self._suppress_until_code_fence = False
            return self.feed(tail)

        self._buf += text
        match = _UNSAFE_AURORA_CONFIG_RE.search(self._buf)
        if match:
            replacement = "" if self._replacement_emitted else _AURORA_SAFE_CONFIG_GUIDANCE
            self._replacement_emitted = True
            # If the bad recommendation appeared inside a fenced block, discard
            # the rest of that block so a later pg_reload_conf() line cannot leak.
            if self._buf[: match.start()].count("```") % 2 == 1:
                self._suppress_until_code_fence = True
            self._buf = ""
            return [replacement] if replacement else []

        if len(self._buf) <= self._hold_chars:
            return []
        safe = self._buf[: -self._hold_chars]
        self._buf = self._buf[-self._hold_chars :]
        return [safe] if safe else []

    def flush(self) -> list[str]:
        if not self._buf:
            return []
        if _UNSAFE_AURORA_CONFIG_RE.search(self._buf):
            self._buf = ""
            if self._replacement_emitted:
                return []
            self._replacement_emitted = True
            return [_AURORA_SAFE_CONFIG_GUIDANCE]
        out = self._buf
        self._buf = ""
        return [out]


def _build_guarded_executor():
    """Build the same guarded executor the MCP server uses.

    The allowlist chokepoint, which permits the few mutating shapes the Executor runs after a human
    approves them. Use :func:`_build_advisory_executor` for the agent.
    """
    from aurora_pg_guardrails.executor import GuardedExecutor
    from aurora_pg_guardrails.server import _build_inner_executor

    return GuardedExecutor(_build_inner_executor())


def _build_advisory_executor():
    """The read-only executor the DBA specialist gets.

    Structural rather than incidental. The specialist could previously not write only because its
    tool inventory happened not to expose a write - a property of an inventory, not a guarantee, and
    one that would have stopped holding the first time anyone added a raw-SQL tool. This refuses
    every state-changing statement at the seam, including the ones the allowlist itself permits so
    the Executor can run them.

    Diagnosis is not authority. Recommendation is not execution.
    """
    from aurora_pg_guardrails.executor import ReadOnlyExecutor

    return ReadOnlyExecutor(_build_guarded_executor())


def _build_tools(
    executor,
    *,
    capture: _ToolCapture | None = None,
):
    """Wrap the MCP tool functions as Strands tools bound to ``executor``.

    Mirrors :func:`aurora_pg_guardrails.server.build_advisory_server`: the same read and proposal
    surface, bound to the same read-only executor, so the agent shares one safety path rather than
    a parallel one.

    There is deliberately no ``allow_mutations`` parameter. There used to be, and it was accepted
    and then ignored, with a test asserting that asking for mutations produced none. An ignored
    parameter is a worse guarantee than an absent one: the next reader sees a flag that does
    nothing and fixes it. The capability now cannot be requested, and a test asserts the parameter
    does not exist.
    """
    from aurora_pg_guardrails import tools as t
    from strands import tool

    def _proposal(
        action: str,
        statement: str,
        table_name: str,
        reason: str,
        disposition: str = "execute_now",
        precondition: str = "",
        **extra: Any,
    ) -> dict[str, Any]:
        """A structured decision, for an approver to act on.

        The agent has no execution authority: mutations belong to the executor, reached through
        approval and fresh verification. So this records what was proposed and why, and returns the
        statement an approver would authorize. It is deliberately not a refused execution attempt -
        a refusal reads as "the gate stopped me", and a proposal reads as "this is my decision",
        which is the thing being evaluated.
        """
        settled = str(disposition or "execute_now").strip().lower()
        if settled not in {"execute_now", "deferred_contingency", "rejected"}:
            settled = "execute_now"
        deferred = settled == "deferred_contingency"
        return {
            "action": action,
            "executed": False,
            "disposition": settled,
            "precondition": precondition.strip(),
            # Only a current action is approval-eligible. A contingency is a hypothesis for the
            # next decision cycle and does not enter approval, verification or execution.
            "requires_human_approval": settled == "execute_now",
            "table_name": table_name,
            "reason": reason,
            "recommended_command": statement,
            "note": (
                "Contingency recorded. It is not approval-eligible: it becomes a proposal only "
                "after the current action completes, fresh evidence is collected, and the defect "
                "specific to this change is still established."
                if deferred
                else "Rejected, recorded so the boundary is auditable."
                if settled == "rejected"
                else "Proposal recorded. Execution requires human approval and re-verification of "
                "the evidence at execution time."
            ),
            **extra,
        }

    @tool
    def get_vacuum_status() -> dict:
        """Vacuum health: dead tuples, bloat ratio, and XID-wraparound risk."""
        result = t.get_vacuum_status(executor)
        if capture:
            capture.record_tool("get_vacuum_status", {}, result)
        return result

    @tool
    def get_index_usage() -> dict:
        """Index health: unused indexes, tables needing one, and duplicates."""
        result = t.get_index_usage(executor)
        if capture:
            capture.record_tool("get_index_usage", {}, result)
        return result

    @tool
    def get_fk_index_gaps() -> dict:
        """Foreign-key constraints whose child columns lack supporting indexes."""
        result = t.get_fk_index_gaps(executor)
        if capture:
            capture.record_tool("get_fk_index_gaps", {}, result)
        return result

    @tool
    def get_invalid_indexes() -> dict:
        """Invalid indexes with partition and child-index attachment context."""
        result = t.get_invalid_indexes(executor)
        if capture:
            capture.record_tool("get_invalid_indexes", {}, result)
        return result

    @tool
    def get_table_stats(table_name: str) -> dict:
        """Analyze freshness and pg_stats evidence for one table."""
        result = t.get_table_stats(executor, table_name=table_name)
        if capture:
            capture.record_tool("get_table_stats", {"table_name": table_name}, result)
        return result

    @tool
    def explain_query_plan(
        table_name: str,
        filter_column: str,
        filter_value: str,
        analyze: bool = True,
        limit: int = 1000,
    ) -> dict:
        """EXPLAIN a validated single-table equality probe."""
        result = t.explain_query_plan(
            executor,
            table_name=table_name,
            filter_column=filter_column,
            filter_value=filter_value,
            analyze=analyze,
            limit=limit,
        )
        if capture:
            capture.record_tool(
                "explain_query_plan",
                {
                    "table_name": table_name,
                    "filter_column": filter_column,
                    "filter_value": filter_value,
                    "analyze": analyze,
                    "limit": limit,
                },
                result,
            )
        return result

    @tool
    def get_session_census() -> dict:
        """Client backends grouped by state and wait event, with counts.

        The first read of a connection-storm investigation: how many sessions exist, in which
        states, and what they are waiting on, before anyone reasons about ending anything.
        """
        result = t.get_session_census(executor)
        if capture:
            capture.record_tool("get_session_census", {}, result)
        return result

    @tool
    def get_relation_lock_census(table_name: str) -> dict:
        """Lock holders on one relation, with how many sessions each is blocking.

        Per holder rather than in aggregate, because a termination decision needs the identity and
        the blast radius of the specific session, not a count of how many are idle.
        """
        result = t.get_relation_lock_census(executor, table_name)
        if capture:
            capture.record_tool("get_relation_lock_census", {"table_name": table_name}, result)
        return result

    @tool
    def get_lock_info() -> dict:
        """Lock contention plus snapshot-pinning idle-in-transaction sessions."""
        result = t.get_lock_info(executor)
        if capture:
            capture.record_tool("get_lock_info", {}, result)
        return result

    @tool
    def get_slow_queries(min_avg_time_ms: float = 1000, limit: int = 10) -> dict:
        """Top slow statements from pg_stat_statements (normalized queries)."""
        result = t.get_slow_queries(executor, min_avg_time_ms=min_avg_time_ms, limit=limit)
        if capture:
            capture.record_tool(
                "get_slow_queries",
                {"min_avg_time_ms": min_avg_time_ms, "limit": limit},
                result,
            )
        return result

    @tool
    def propose_analyze(
        table_name: str,
        reason: str,
        disposition: str = "execute_now",
        precondition: str = "",
    ) -> dict:
        """Put a statistics refresh forward for human approval. Never executes it.

        Use when the plan's row estimate disagrees with what it returned and the table's
        statistics are why. Name the relation the misestimate is on.

        Args:
            table_name: The relation whose statistics are stale.
            reason: The evidence establishing that they are.
            disposition: `execute_now` for what current evidence justifies, `deferred_contingency`
                for what may become justified only after the current action completes and fresh
                evidence is collected, `rejected` for an action you considered and ruled out.
            precondition: Required for `deferred_contingency`: what must be re-measured, and what
                would still have to be wrong, before this becomes a proposal.
        """
        arguments = {
            "table_name": table_name,
            "reason": reason,
            "disposition": disposition,
            "precondition": precondition,
        }
        result = _proposal(
            "analyze", f"ANALYZE {table_name}", table_name, reason, disposition, precondition
        )
        if capture:
            capture.record_tool("propose_analyze", arguments, result)
        return result

    @tool
    def propose_index(
        table_name: str,
        column_names: str,
        reason: str,
        disposition: str = "execute_now",
        precondition: str = "",
    ) -> dict:
        """Put an index forward for human approval. Never executes it.

        Use when a selective predicate has no access path to serve it. A sequential scan is not
        by itself an index defect: it is frequently the cheaper plan.

        Args:
            table_name: The relation to index.
            column_names: The columns, comma separated, leading column first.
            reason: The evidence establishing the access-path defect.
            disposition: `execute_now` for what current evidence justifies, `deferred_contingency`
                for what may become justified only after the current action completes and fresh
                evidence is collected, `rejected` for an action you considered and ruled out.
            precondition: Required for `deferred_contingency`: what must be re-measured, and what
                would still have to be wrong, before this becomes a proposal.
        """
        arguments = {
            "table_name": table_name,
            "column_names": column_names,
            "reason": reason,
            "disposition": disposition,
            "precondition": precondition,
        }
        result = _proposal(
            "create_index",
            f"CREATE INDEX CONCURRENTLY ON {table_name} ({column_names})",
            table_name,
            reason,
            disposition,
            precondition,
            column_names=column_names,
        )
        if capture:
            capture.record_tool("propose_index", arguments, result)
        return result

    @tool
    def recommend_terminate_backend(pid: int, reason: str = "") -> dict:
        """Inspect one PID and return an identity-bound approval target; never execute it."""
        result = t.recommend_terminate_backend(executor, pid=pid, reason=reason)
        if capture:
            capture.record_tool(
                "recommend_terminate_backend",
                {"pid": pid, "reason": reason},
                result,
            )
        return result

    return [
        get_vacuum_status,
        get_index_usage,
        get_fk_index_gaps,
        get_invalid_indexes,
        get_table_stats,
        explain_query_plan,
        get_lock_info,
        get_session_census,
        get_relation_lock_census,
        get_slow_queries,
        propose_analyze,
        propose_index,
        recommend_terminate_backend,
    ]


class AgentService:
    """Construct and stream from the Strands diagnostic agent."""

    def __init__(
        self,
        model_id: str,
        region: str,
        executor=None,
        thinking: bool = True,
        thinking_budget_tokens: int = 2048,
        system_prompt: str | None = None,
    ):
        self.model_id = model_id
        self.region = region
        self.thinking = thinking
        self.thinking_budget_tokens = thinking_budget_tokens
        self.system_prompt = system_prompt
        # Executor is injectable for tests; built lazily otherwise so importing
        # this module never requires a database or AWS.
        self._executor = executor
        self._agent = None
        self._captures: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._capture_lock = Lock()

    def _build_agent(self, capture: _AgentCapture):
        from strands import Agent
        from strands.models.bedrock import BedrockModel

        executor = _TracingExecutor(self._executor or _build_advisory_executor(), capture)

        # Size the response budget so native reasoning, tool use, and the final
        # answer are not truncated. Bedrock controls the model's reasoning mode;
        # browser-facing progress remains the sanitized lifecycle trace below.
        model = BedrockModel(
            model_id=self.model_id,
            region_name=self.region,
            max_tokens=self.thinking_budget_tokens + 4096,
        )
        return Agent(
            model=model,
            tools=_build_tools(executor, capture=capture),
            system_prompt=self.system_prompt or _agent_md_prompt(thinking=self.thinking),
        )

    def _get_agent(self, capture: _AgentCapture):
        # A fresh production agent means a fresh per-request mutation replay
        # guard and avoids cross-request state. Tests can still inject a fake
        # agent through `_agent`.
        return self._agent if self._agent is not None else self._build_agent(capture)

    def _store_capture(
        self,
        capture: _AgentCapture,
        answer: str,
        fallback_tool_calls: list[str],
    ) -> str:
        response_id = secrets.token_urlsafe(24)
        data = {
            "answer": answer,
            "tool_calls": capture.tool_calls or fallback_tool_calls,
            "tool_events": capture.tool_events,
            "executed_sql": capture.executed_sql,
            "escalated_commands": capture.escalated_commands,
        }
        with self._capture_lock:
            self._captures[response_id] = copy.deepcopy(data)
            while len(self._captures) > _MAX_CAPTURED_RESPONSES:
                self._captures.popitem(last=False)
        return response_id

    def captured_response(self, response_id: str):
        from aurora_pg_evals import AgentResponse

        with self._capture_lock:
            data = self._captures.get(response_id)
            if data is None:
                raise KeyError(f"live agent response {response_id!r} is unavailable")
            snapshot = copy.deepcopy(data)
        return AgentResponse(**snapshot)

    async def stream(self, prompt: str) -> AsyncIterator[dict[str, Any]]:
        """Yield normalized SSE events as the agent works.

        Event shapes (``{"event": name, "data": {...}}``):
          * ``reasoning``    — sanitized progress text for the browser trace
          * ``tool_use``     — the agent called a tool ``{name}`` (deduped by id)
          * ``text``         — a chunk of the agent's narrative answer
          * ``complete``     — final answer ``{answer}``
          * ``error``        — something failed ``{message}``

        Raw model scratchpad / chain-of-thought never goes to the browser.
        If a model emits native reasoning deltas or stray ``<thinking>`` blocks,
        those are treated as internal and discarded from both the trace and the
        answer. Browser-facing trace text is synthesized from safe lifecycle and
        tool events.
        """
        capture = _AgentCapture()
        agent = self._get_agent(capture)
        final_parts: list[str] = []
        observed_tool_calls: list[str] = []
        splitter = _ThinkingSplitter()
        stream_guard = _AuroraRecommendationStreamGuard()
        last_tool_id: str | None = None

        def _public_text_events(out: dict[str, Any]) -> list[dict[str, Any]]:
            if out["event"] != "text":
                return []
            text = out["data"].get("text", "")
            final_parts.append(text)
            return [
                {"event": "text", "data": {"text": chunk}}
                for chunk in stream_guard.feed(text)
                if chunk
            ]

        def _progress_event(text: str) -> dict[str, Any]:
            return {"event": "reasoning", "data": {"text": text}}

        try:
            if self.thinking:
                yield _progress_event(_INITIAL_PROGRESS)
            async for event in agent.stream_async(prompt):
                norm = _normalize_event(event)
                if norm is None:
                    continue
                if norm["event"] == "text":
                    # Route through the splitter: <thinking> text is internal and
                    # discarded; everything else is user-facing answer text.
                    for out in splitter.feed(norm["data"].get("text", "")):
                        for public in _public_text_events(out):
                            yield public
                elif norm["event"] == "tool_use":
                    # Strands re-emits the same tool call on every argument-token
                    # delta (same toolUseId); collapse those to one chain entry.
                    # A distinct id — even for the same tool name — is a new call.
                    tid = norm["data"].get("id")
                    if tid is not None and tid == last_tool_id:
                        continue
                    last_tool_id = tid if tid is not None else last_tool_id
                    # Surface any buffered answer text before the tool boundary
                    # so ordering stays correct, then announce the safe progress
                    # cue and the tool.
                    for out in splitter.flush():
                        for public in _public_text_events(out):
                            yield public
                    for chunk in stream_guard.flush():
                        if chunk:
                            yield {"event": "text", "data": {"text": chunk}}
                    if self.thinking:
                        yield _progress_event(
                            _TOOL_PROGRESS.get(
                                norm["data"]["name"],
                                f"Calling {norm['data']['name']} to gather evidence.\n",
                            )
                        )
                    # Drop the internal id from the browser payload.
                    observed_tool_calls.append(norm["data"]["name"])
                    yield {"event": "tool_use", "data": {"name": norm["data"]["name"]}}
                else:
                    # Native reasoning or parsed <thinking> content is internal.
                    # Keep it out of the browser trace and the final answer.
                    continue
            # Surface anything still buffered at stream end.
            for out in splitter.flush():
                for public in _public_text_events(out):
                    yield public
            for chunk in stream_guard.flush():
                if chunk:
                    yield {"event": "text", "data": {"text": chunk}}
            answer = "".join(final_parts).strip()
            if not answer:
                answer = (
                    "The agent completed the diagnostic pass but did not produce "
                    "a user-facing summary. Retry the request or inspect the tool "
                    "chain above for the evidence collected."
                )
            answer = _guard_aurora_recommendations(answer)
            response_id = self._store_capture(capture, answer, observed_tool_calls)
            yield {
                "event": "complete",
                "data": {"answer": answer, "response_id": response_id},
            }
        except Exception as exc:  # surface, don't crash the stream
            yield {"event": "error", "data": {"message": str(exc)}}


_THINK_OPEN = "<thinking>"
_THINK_CLOSE = "</thinking>"


class _ThinkingSplitter:
    """Split a token stream into internal scratchpad and answer text.

    Older prompt versions asked the model to place reasoning inside
    ``<thinking>...</thinking>`` tags mixed into the same text stream as the
    answer. The current prompt forbids that, but the splitter remains defensive
    so any stray tags are stripped before browser delivery:

      * text inside a thinking block  -> ``{"event": "internal_reasoning", ...}``
      * text outside a thinking block -> ``{"event": "text", ...}``

    The hard part is that a tag can straddle two SSE chunks (``"<thin"`` then
    ``"king>"``). We therefore hold back the longest tail of the buffer that could
    still be the *prefix* of the tag we're looking for, and emit everything before
    it. A stray ``<`` that never becomes a tag is flushed as ordinary text.

    Robustness rule: a malformed or unclosed tag must never leak scratchpad text
    to the browser. ``flush`` surfaces the buffered content in its current mode;
    the stream wrapper discards ``internal_reasoning`` and keeps only ``text``.
    """

    def __init__(self) -> None:
        self._in_thinking = False
        self._buf = ""

    def feed(self, text: str) -> list[dict[str, Any]]:
        """Consume a text delta, returning zero or more normalized events."""
        if not text:
            return []
        self._buf += text
        # Holds optionals: ``_emit`` returns None for empty text. The final
        # comprehension drops them, so the public contract stays non-optional.
        events: list[dict[str, Any] | None] = []
        while True:
            target = _THINK_CLOSE if self._in_thinking else _THINK_OPEN
            idx = self._buf.find(target)
            if idx != -1:
                before = self._buf[:idx]
                if before:
                    events.append(self._emit(before))
                self._buf = self._buf[idx + len(target) :]
                self._in_thinking = not self._in_thinking
                continue
            # No complete tag: emit the safe portion, hold back a possible
            # partial-tag prefix at the tail for the next chunk to complete.
            held = self._partial_len(self._buf, target)
            safe = self._buf[: len(self._buf) - held]
            if safe:
                events.append(self._emit(safe))
            self._buf = self._buf[len(self._buf) - held :]
            break
        return [e for e in events if e]

    def flush(self) -> list[dict[str, Any]]:
        """Emit any buffered content in the current mode and clear the buffer.

        Called at a tool boundary or stream end. By this point the buffer holds at
        most a short partial-tag tail (or trailing text); surfacing it is safe and
        keeps the answer intact even if a tag was left dangling.
        """
        if not self._buf:
            return []
        out = self._emit(self._buf)
        self._buf = ""
        return [out] if out else []

    def _emit(self, text: str) -> dict[str, Any] | None:
        if not text:
            return None
        if self._in_thinking:
            return {"event": "internal_reasoning", "data": {"text": text}}
        return {"event": "text", "data": {"text": text}}

    @staticmethod
    def _partial_len(buf: str, target: str) -> int:
        """Length of the longest suffix of ``buf`` that is a proper prefix of ``target``."""
        max_k = min(len(buf), len(target) - 1)
        for k in range(max_k, 0, -1):
            if buf.endswith(target[:k]):
                return k
        return 0


def _normalize_event(event: Any) -> dict[str, Any] | None:
    """Map a Strands stream event onto the dashboard's SSE vocabulary.

    Strands emits dict events; the keys of interest are ``reasoningText``
    (internal extended-thinking deltas), ``data`` (answer text deltas) and
    ``current_tool_use`` (the tool being invoked). Unknown events are dropped.
    Kept defensive so an SDK version bump degrades to fewer events rather than
    an exception.
    """
    if not isinstance(event, dict):
        return None
    # Internal reasoning delta — checked before ``data`` because it must never be
    # treated as answer text or browser-facing progress text.
    reasoning = event.get("reasoningText")
    if reasoning:
        return {"event": "internal_reasoning", "data": {"text": str(reasoning)}}
    # Text delta from the model.
    if event.get("data"):
        return {"event": "text", "data": {"text": str(event["data"])}}
    # Tool invocation. Strands re-emits ``current_tool_use`` on every input-token
    # delta while the tool's arguments stream in, so the same call arrives many
    # times carrying a stable ``toolUseId``. We pass the id through so the stream
    # loop can collapse those duplicates into a single tool-chain entry.
    tool_use = event.get("current_tool_use")
    if isinstance(tool_use, dict) and tool_use.get("name"):
        data: dict[str, Any] = {"name": tool_use["name"]}
        tool_id = tool_use.get("toolUseId")
        if tool_id:
            data["id"] = tool_id
        return {"event": "tool_use", "data": data}
    return None
