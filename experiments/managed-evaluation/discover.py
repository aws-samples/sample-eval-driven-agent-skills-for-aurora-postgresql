"""Capture discovery: what the experiment Runtime exported for one comparison, and where.

For each arm it collects every log record that carries the arm's trace or session ID from
the experiment Runtime's log group and from ``aws/spans``. It archives them privately and
writes a summary without content. The summary records:

- which span names, attributes and events appear, and in which log group;
- where the answer, the skill, the system prompt and the user prompt appear, if anywhere;
- whether the completion record arrived and names the arm's session;
- bytes per session, against the evaluator's 6 MB input limit;
- secret-pattern counts and secret-key counts, never the matches or the values;
- which message-content and tool I/O fields appear, by log group, and an isolation verdict;
- what the echo evaluator stored, and one on-demand ``Evaluate`` call with it.

Isolation is structural, not marker-based. Message content is any of the OTel GenAI
attributes in ``MESSAGE_ATTRIBUTES``, an event named in ``MESSAGE_EVENTS``, or, inside a
log-record ``body`` at any nesting (stringified JSON included), a ``messages``, ``content``
or ``message`` field with a non-empty string or list, or a ``role`` of system, user or
assistant. Tool I/O is ``gen_ai.tool.call.arguments`` and ``gen_ai.tool.call.result``, a
``gen_ai.tool.message`` event, and a body ``role`` of ``tool``. Only two contexts turn a
content field into tool I/O:

- A tool-execution record: its ``gen_ai.operation.name`` is ``execute_tool`` or, only when it
  has no operation, its span name starts with ``execute_tool ``. There the fields where Strands
  puts the tool's arguments and result (``TOOL_RECORD_FIELDS``: ``gen_ai.choice``, and
  ``gen_ai.input.messages`` and ``gen_ai.output.messages``) are tool I/O; any other content
  field is still content.
- A tool scope: an entry of an ``events`` list named ``gen_ai.tool.message``, or a body entry
  with role ``tool``. There the body content keys are tool I/O, until a nested system, user or
  assistant role, or a message event, opens content again.

Tool I/O is reported under ``tool_io_in_shared_groups``, not treated as a violation, because
the rehearsal Runtime's tool spans carry the calls' arguments and results by design
(``docs/agent-platform-status.md``, *Content*).

Per arm, ``isolation`` is ``violation`` when a message-content field or one of the markers
appears in a ``spans`` or ``other`` record. A marker found there only inside tool I/O fields
is still a violation; the HALT reason labels it ``marker_in_tool_io_only:<name>`` instead of
``marker:<name>``. Otherwise the verdict is ``isolated`` only with positive evidence:

- the arm's status is COMPLETED, ERROR or INTERRUPTED, and it was queried by its trace and
  session IDs;
- no window was truncated, and every row had a ``@ptr``;
- every ``spans`` and ``other`` record parsed, and was walked within ``WALK_DEPTH`` and
  ``JSON_DEPTH``;
- at least one ``spans`` record carries the arm's trace ID as its top-level ``traceId``;
- the arm has a runtime record if it completed.

Anything less is ``unverified``. The run's verdict is the worst arm's. A comparison that names
an arm twice is refused before any query.

Each arm is judged before its records are archived. The first arm found in violation writes
``phase0/HALT`` (created exclusively, 0600) before its own archive upload, before any later
arm is queried and before any on-demand ``Evaluate`` call. The run then skips those calls,
prints the instruction to disable the online configuration, and exits non-zero. It prints the
instruction even when a later step fails, and says so when HALT already existed. The script
refuses to start while that file exists.

Log groups appear only as the labels ``runtime``, ``spans`` and ``other``, because the
Runtime's group name carries its ID. Names are kept only when they are plain and hold none of
the known identifiers (Runtime ID, its random suffix, account ID; see ``Scrub``); the rest are
counted under ``<other>``. Attribute keys and event names follow a two-tier policy: names
under a known prefix appear as they are, other namespaced names are reduced to their first
segment, and everything else is counted. Service names are never echoed; the summary says
whether they equal the experiment's.

When an arm's ``truncated`` is true (a window still filled the row limit, or the query
budget ran out), its counts and bytes are lower bounds.

The trace ID is the Runtime's 32-hex OpenTelemetry ID, the only form the backend records.
``aws/spans`` keeps each span's trace as top-level ``traceId``; AgentCore's code-based evaluator
guide reads it that way from the session spans it downloads from that group. ``query`` itself
accepts any plain ID. If ``aws/spans`` stored the trace in another form, no record would carry
the arm's trace, and the arm would be ``unverified``, never ``isolated``.

Usage: ``.venv/bin/python experiments/managed-evaluation/discover.py <request_id>``
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "backend")]
import guards  # noqa: E402
from drive import SKILLS  # noqa: E402
from workshop_backend import completion_record  # noqa: E402

STATE = ROOT / ".local/managed-evaluation"
ADAPTER = ROOT / "agents/agentcore-runtime/app.py"
SYSTEM_PROMPT_MARKER = "Default database (used when the question names none)"
LIMIT_BYTES = 6 * 1024 * 1024
QUERY_LIMIT = 10000
#: A query that fills the row limit is split in halves this many times before giving up.
MAX_SPLIT_DEPTH = 8
QUERY_WAIT_SECONDS = 600
LOOKBACK = timedelta(minutes=10)
MIN_LINE = 20
#: Trace and session IDs go into a Logs Insights query string, so they must be plain.
SAFE_ID = re.compile(r"[A-Za-z0-9_.-]{8,128}")
LOG_PREFIX = re.compile(r"\d{12}:")
SENSITIVE = re.compile(r"(?i)arn:[a-z0-9-]+:[^\s\"',]*|(?<!\d)\d{12}(?!\d)")
SAFE_NAME = re.compile(r"[A-Za-z0-9_.:/-]{1,80}")
OTHER = "<other>"
#: The experiment's fixed Runtime name is not secret; its service name is ``<name>.DEFAULT``.
EXPERIMENT_SERVICE_NAME = "agenteats_mee.DEFAULT"
#: Attribute keys and events are reported only in this shape.
NAMESPACED = re.compile(r"[a-z][a-z0-9_]*(\.[a-z0-9_]+)+")
KNOWN_PREFIXES = (
    "gen_ai.", "aws.", "session.", "agenteats.", "http.", "otel.", "service.", "telemetry.",
    "cloud.", "rpc.", "url.", "exception.",
)  # fmt: skip
MAX_SPAN_NAMES = 50
LABEL = re.compile(r"[A-Z_]{1,32}")
ERROR_CODE = re.compile(r"[A-Za-z]{1,64}")
#: The statuses a comparison row can carry (``live_comparison.py``).
STATUSES = frozenset({"COMPLETED", "ERROR", "NOT_RUN", "INTERRUPTED"})
#: Only an arm with one of these statuses can be judged ``isolated``.
JUDGED_STATUSES = frozenset({"COMPLETED", "ERROR", "INTERRUPTED"})
#: The statuses of a completion record (``completion_record.py``, set by the adapter).
RECORD_STATUSES = frozenset({"COMPLETED", "ERROR"})
EVALUATION_LEVELS = frozenset({"TRACE", "TOOL_CALL", "SESSION"})
ARMS = frozenset({"baseline", "skill"})
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
#: ``<name>-<10 random characters>``, as AgentCore names a Runtime.
RUNTIME_ID = re.compile(r"agenteats_mee-(?P<suffix>[A-Za-z0-9]{10})")
LOG_GROUP_PREFIX = "/aws/bedrock-agentcore/runtimes/"
#: One arm's query budget: whichever of the two runs out first ends the retrieval.
QUERY_BUDGET = 64
TIME_BUDGET_SECONDS = 20 * 60
WALK_DEPTH = 8
#: How many times a string leaf that holds JSON is decoded again.
JSON_DEPTH = 4
#: Counts, never matches. ``password_assignment`` also counts benign text such as
#: ``password=`` in SQL or documentation; the counts are investigated by hand. The
#: assignment patterns allow one closing quote so that a JSON key in unparsed text matches,
#: and a prefix, so ``PGPASSWORD=``, ``WORKER_PASSWORD=`` and ``COGNITO_CLIENT_SECRET=`` count.
SECRET_PATTERNS = {
    "aws_access_key_id": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "aws_secret_key_assignment": re.compile(r"(?i)aws_secret_access_key[\"']?\s*[=:]"),
    "session_token_header": re.compile(r"(?i)x-amz-security-token"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    "password_assignment": re.compile(r"(?i)\b[a-z0-9_]*passw(?:or)?d[\"']?\s*[=:]\s*\S+"),
    "client_secret_assignment": re.compile(r"(?i)\b[a-z0-9_]*client_secret[\"']?\s*[=:]\s*\S+"),
    "bearer_token": re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    "authorization_header": re.compile(r"(?i)\bauthorization[\"'\\]*\s*[:=]"),
    "session_token_assignment": re.compile(r"(?i)aws_session_token"),
    "aws_session_token": re.compile(r"\b(?:FwoGZXIvYXdz|IQoJb3JpZ2lu)[A-Za-z0-9+/=]{20,}"),
}
#: Key-aware scanning: a decoded object's key is split at camelCase boundaries
#: (``SecretAccessKey``, ``AWSSecretAccessKey``), lower-cased, and has runs of ``-`` and
#: whitespace turned into ``_``. It matches when it is in ``SECRET_KEYS`` whole or by its last
#: dotted segment, or when that segment ends with one of ``SECRET_SUFFIXES``. A hit counts under
#: its category when the value is a non-empty string, a number or a non-empty object.
SECRET_KEYS = {
    "password": "password",
    "passwd": "password",
    "secret": "secret",
    "secret_string": "secret",
    "secret_access_key": "secret_access_key",
    "aws_secret_access_key": "secret_access_key",
    "secret_key": "secret_access_key",
    "session_token": "session_token",
    "aws_session_token": "session_token",
    "security_token": "session_token",
    "api_key": "api_key",
    "apikey": "api_key",
    "access_token": "access_token",
    "refresh_token": "refresh_token",
    "id_token": "id_token",
    "auth_token": "auth_token",
    "token": "token",
    "authorization": "authorization",
    "private_key": "private_key",
    "client_secret": "client_secret",
    "credential": "credentials",
    "credentials": "credentials",
}
#: Longest first, so ``_client_secret`` wins over ``_secret``. ``password`` and ``passwd``
#: need no separator, so ``PGPASSWORD`` matches. There is deliberately no bare ``_token``:
#: ``next_token`` and ``continuation_token`` are pagination cursors, and usage counters
#: (``gen_ai.usage.input_tokens``, ``max_tokens``, ``token_count``) end otherwise.
SECRET_SUFFIXES = (
    ("_secret_access_key", "secret_access_key"),
    ("_security_token", "session_token"),
    ("_session_token", "session_token"),
    ("_client_secret", "client_secret"),
    ("_access_token", "access_token"),
    ("_private_key", "private_key"),
    ("_secret_key", "secret_access_key"),
    ("_auth_token", "auth_token"),
    ("_api_key", "api_key"),
    ("password", "password"),
    ("_secret", "secret"),
    ("passwd", "password"),
)
KEY_SEPARATORS = re.compile(r"[\s-]+")
CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
#: A record that executes a tool: Strands names such spans ``execute_tool <tool>`` and sets
#: this operation. The operation decides when present; the span name only when it is absent.
TOOL_OPERATION = "execute_tool"
TOOL_SPAN_PREFIX = "execute_tool "
#: Message content and tool I/O, classified by structure (see the module docstring).
MESSAGE_ATTRIBUTES = frozenset(
    {
        "gen_ai.input.messages",
        "gen_ai.output.messages",
        "gen_ai.system_instructions",
        "gen_ai.prompt",
        "gen_ai.completion",
    }
)
TOOL_ATTRIBUTES = frozenset({"gen_ai.tool.call.arguments", "gen_ai.tool.call.result"})
MESSAGE_EVENTS = frozenset(
    {"gen_ai.system.message", "gen_ai.user.message", "gen_ai.assistant.message", "gen_ai.choice"}
)
TOOL_EVENTS = frozenset({"gen_ai.tool.message"})
EVENT_NAME_KEYS = ("name", "event.name")
BODY_CONTENT_KEYS = frozenset({"messages", "content", "message"})
MESSAGE_ROLES = frozenset({"system", "user", "assistant"})
TOOL_ROLE = "tool"
#: Where Strands puts a tool's arguments and result in a tool-execution record: the
#: ``gen_ai.choice`` event (legacy conventions) or the message attributes (latest).
TOOL_RECORD_FIELDS = frozenset(
    {"gen_ai.input.messages", "gen_ai.output.messages", "event:gen_ai.choice"}
)
#: The fields a tool scope holds as tool I/O: the body content keys.
TOOL_SCOPE_FIELDS = frozenset(f"body.{key}" for key in BODY_CONTENT_KEYS)
#: Records in these groups are visible beyond the experiment Runtime's own log group.
SHARED_GROUPS = ("spans", "other")
ISOLATION_ORDER = ("violation", "unverified", "isolated")
QUERY = "fields @timestamp, @log, @message | filter {filter} | sort @timestamp asc | limit {limit}"


@dataclass(frozen=True)
class Scrub:
    """Identifiers that must never appear in a summary, matched case-insensitively."""

    identifiers: tuple[str, ...] = ()

    @classmethod
    def for_runtime(cls, outputs: dict, account_id: str) -> Scrub:
        """The Runtime ID, its random suffix and the account ID.

        Args:
            outputs: The deploy script's ``runtime-outputs.json``.
            account_id: The caller's account ID.

        Raises:
            ValueError: ``RuntimeId`` or ``RuntimeLogGroup`` is missing or malformed, or the
                group is not the Runtime's own.
        """
        runtime_id = outputs.get("RuntimeId")
        match = RUNTIME_ID.fullmatch(runtime_id) if isinstance(runtime_id, str) else None
        if match is None:
            raise ValueError("runtime-outputs.json RuntimeId must match agenteats_mee-<10 chars>")
        if outputs.get("RuntimeLogGroup") != f"{LOG_GROUP_PREFIX}{runtime_id}-DEFAULT":
            raise ValueError("runtime-outputs.json RuntimeLogGroup is not this Runtime's group")
        known = (runtime_id, match["suffix"], account_id)
        return cls(tuple(dict.fromkeys(i.lower() for i in known if i)))

    def leaks(self, text: str) -> bool:
        """``text`` holds an ARN, a 12-digit number or one of the identifiers."""
        lowered = text.lower()
        return bool(SENSITIVE.search(text)) or any(i in lowered for i in self.identifiers)


NO_SCRUB = Scrub()


def _plain(text: object, scrub: Scrub = NO_SCRUB) -> str:
    """Return ``text`` if it is a plain name without identifiers, else ``<other>``."""
    if isinstance(text, str) and SAFE_NAME.fullmatch(text) and not scrub.leaks(text):
        return text
    return OTHER


def _name(text: object, tally: dict[str, Counter], scrub: Scrub = NO_SCRUB) -> str:
    """A plain name, unless a secret pattern matches it; those are counted, not kept."""
    plain = _plain(text, scrub)
    hits = [n for n, pattern in SECRET_PATTERNS.items() if pattern.search(plain)]
    tally["secrets_in_names"].update(hits)
    return OTHER if hits else plain


def _namespaced(text: object, tally: dict[str, Counter], scrub: Scrub) -> str:
    """A key or event name: known prefixes as-is, other namespaces reduced, the rest counted."""
    plain = _name(text, tally, scrub)
    if plain == OTHER or not NAMESPACED.fullmatch(plain):
        return OTHER
    if plain.startswith(KNOWN_PREFIXES):
        return plain
    return plain.partition(".")[0] + ".*"


def _enum(text: object, allowed: frozenset[str]) -> str:
    """``text`` if it is one of ``allowed``, else ``<other>``."""
    return text if isinstance(text, str) and text in allowed else OTHER


def _status(text: object) -> str:
    """A comparison row status, or ``<other>``."""
    return _enum(text, STATUSES)


def markers(answer: str, skill: str, user_prompt: str) -> dict[str, str]:
    """Short, distinctive text from each source, to find where it was exported.

    A source with no usable line gets an empty marker, which never matches.
    """
    body = skill
    if skill.startswith("---"):
        body = skill.partition("\n---")[2]
    skill_lines = [line.strip() for line in body.splitlines()]
    skill_line = next((x for x in skill_lines if len(x) >= 40 and not x.startswith("#")), "")
    answer_lines = [line.strip() for line in (answer or "").splitlines() if line.strip()]
    answer_line = next((x for x in answer_lines if len(x) >= MIN_LINE), None)
    if answer_line is None and answer_lines:
        answer_line = answer_lines[0]
    return {
        "answer": (answer_line or "")[:80],
        "skill": skill_line[:80],
        "system_prompt": SYSTEM_PROMPT_MARKER,
        "user_prompt": user_prompt[:60],
    }


def _variants(text: str) -> tuple[str, ...]:
    """The marker as written in a JSON string: raw, escaped, and escaped without ASCII."""
    return (text, json.dumps(text)[1:-1], json.dumps(text, ensure_ascii=False)[1:-1])


def _parse(message: str) -> dict | None:
    try:
        value = json.loads(message)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _walk(value: object, depth: int = 0) -> Iterator[dict]:
    """Every dictionary inside ``value``, to a bounded depth."""
    if depth > WALK_DEPTH:
        return
    if isinstance(value, dict):
        yield value
        children = list(value.values())
    elif isinstance(value, list):
        children = value
    else:
        return
    for child in children:
        yield from _walk(child, depth + 1)


def _json_container(text: str) -> object | None:
    """The object or list a string leaf holds as JSON, or ``None``."""
    stripped = text.lstrip()
    if stripped[:1] not in ("{", "["):
        return None
    try:
        inner: object = json.loads(stripped)
    except (ValueError, RecursionError):
        return None
    return inner


def _strings(value: object, depth: int = 0, nested: int = 0) -> Iterator[tuple[str, bool]]:
    """Every string leaf of ``value``, decoding leaves that hold JSON, to bounded depths.

    Yields ``(text, was_decoded)``. ``was_decoded`` marks a leaf whose own JSON content is
    yielded after it, so secret counts skip it and do not count that content twice.
    """
    if isinstance(value, str):
        inner = _json_container(value) if nested < JSON_DEPTH else None
        yield value, inner is not None
        if inner is not None:
            yield from _strings(inner, 0, nested + 1)
        return
    if depth > WALK_DEPTH:
        return
    if isinstance(value, dict):
        children = list(value.values())
    elif isinstance(value, list):
        children = value
    else:
        return
    for child in children:
        yield from _strings(child, depth + 1, nested)


def _completion(attributes: dict, session_id: str, scrub: Scrub) -> dict:
    """Describe one completion record by its session, status and counts.

    A record that does not parse is reported with ``None`` counts, never raised.
    """
    try:
        value = json.loads(attributes[completion_record.ATTRIBUTE])
        answer, observations = value["answer"], value["observations"]
        return {
            "session_matches": value.get("session_id") == session_id,
            "status": _enum(value.get("status"), RECORD_STATUSES),
            "segments": len(answer["segment_sha256"]),
            "observations": len(observations["items"]),
        }
    except (ValueError, TypeError, KeyError, RecursionError):
        return {"session_matches": False, "status": None, "segments": None, "observations": None}


def _shape(value: dict, tally: dict[str, Counter], scrub: Scrub) -> None:
    """Count the names, services, attribute keys and events of one parsed record."""
    if isinstance(value.get("name"), str):
        tally["span_names"][_name(value["name"], tally, scrub)] += 1
    attributes = found if isinstance(found := value.get("attributes"), dict) else {}
    tally["attribute_keys"].update(_namespaced(key, tally, scrub) for key in attributes)
    resource = found if isinstance(found := value.get("resource"), dict) else {}
    attributes_ = resource.get("attributes")
    service = attributes_.get("service.name") if isinstance(attributes_, dict) else None
    if isinstance(service, str):
        tally["service_names"][service] += 1
    events = found if isinstance(found := value.get("events"), list) else []
    for event in (e for e in events if isinstance(e, dict)):
        tally["event_names"][_namespaced(event.get("name", ""), tally, scrub)] += 1
    if "body" in value:
        tally["log_record_bodies"][type(value["body"]).__name__] += 1


def _group_label(item: dict, runtime_group: str | None) -> str:
    """``runtime``, ``spans`` or ``other``: group names carry the Runtime ID."""
    group = LOG_PREFIX.sub("", str(item.get("@log", "")), count=1)
    if runtime_group and group == runtime_group:
        return "runtime"
    return "spans" if group == "aws/spans" else "other"


def _marker_hit(text: str, message: str, leaves: list[tuple[str, bool]]) -> bool:
    """The marker appears raw, JSON-escaped, or in a decoded string leaf."""
    if not text:
        return False
    return any(v in message for v in _variants(text)) or any(text in t for t, _ in leaves)


def _count_secrets(message: str, leaves: list[tuple[str, bool]], tally: dict[str, Counter]):
    """Count each pattern in the raw text and in decoded leaves; keep the larger count."""
    for name, pattern in SECRET_PATTERNS.items():
        decoded = sum(len(pattern.findall(t)) for t, was_decoded in leaves if not was_decoded)
        tally["secrets"][name] += max(len(pattern.findall(message)), decoded)


def _secret_category(key: object) -> str | None:
    """The credential category of a key, by the rule above ``SECRET_KEYS``, or ``None``."""
    if not isinstance(key, str):
        return None
    normalized = KEY_SEPARATORS.sub("_", CAMEL_BOUNDARY.sub("_", key.strip()).lower())
    last = normalized.rpartition(".")[2]
    category = SECRET_KEYS.get(normalized) or SECRET_KEYS.get(last)
    return category or next((c for suffix, c in SECRET_SUFFIXES if last.endswith(suffix)), None)


def _secret_value(value: object) -> bool:
    """A non-empty string, a number (not a boolean) or a non-empty object."""
    if isinstance(value, bool):
        return False
    return (isinstance(value, (str, dict)) and bool(value)) or isinstance(value, (int, float))


def _count_secret_keys(objects: list[dict], tally: dict[str, Counter]) -> None:
    """Count credential-named keys with a value, in every decoded object, by category."""
    for obj in objects:
        for key, item in obj.items():
            category = _secret_category(key)
            if category and _secret_value(item):
                tally["secret_keys"][category] += 1


def _present(value: object) -> bool:
    """A non-empty string, list or object: a content field with something in it."""
    return isinstance(value, (str, list, dict)) and bool(value)


def _attribute_pair(key: object, item: object) -> tuple[str, str] | None:
    """A message or tool attribute, or an event named by ``name`` or ``event.name``."""
    if key in MESSAGE_ATTRIBUTES and _present(item):
        return "content", str(key)
    if key in TOOL_ATTRIBUTES and _present(item):
        return "tool", str(key)
    if key not in EVENT_NAME_KEYS or not isinstance(item, str):
        return None
    if item in MESSAGE_EVENTS:
        return "content", f"event:{item}"
    if item in TOOL_EVENTS:
        return "tool", f"event:{item}"
    return None


def _body_pair(key: object, item: object) -> tuple[str, str] | None:
    """A message field of a log-record body: a content key or the role."""
    if key in BODY_CONTENT_KEYS and isinstance(item, (str, list)) and item:
        return "content", f"body.{key}"
    if key != "role" or not isinstance(item, str):
        return None
    if item in MESSAGE_ROLES:
        return "content", f"body.role:{item}"
    if item == TOOL_ROLE:
        return "tool", f"body.role:{item}"
    return None


def _classify_pair(key: object, item: object, under_body: bool) -> tuple[str, str] | None:
    """``(kind, field)`` for one key of one decoded object, before tool context, or ``None``."""
    hit = _attribute_pair(key, item)
    if hit is None and under_body:
        hit = _body_pair(key, item)
    return hit


def _text(obj: dict, key: str) -> str:
    """``obj[key]`` when it is a string, else an empty string."""
    value = obj.get(key)
    return value if isinstance(value, str) else ""


def _tool_record(value: dict) -> bool:
    """The record executes a tool, by its ``gen_ai.operation.name`` or else its span name.

    An operation that is present decides alone, so a span named ``execute_tool <x>`` whose
    operation is ``chat`` is not a tool record.
    """
    attributes = value.get("attributes")
    if isinstance(attributes, dict) and "gen_ai.operation.name" in attributes:
        return bool(attributes["gen_ai.operation.name"] == TOOL_OPERATION)
    return _text(value, "name").startswith(TOOL_SPAN_PREFIX)


@dataclass(frozen=True)
class _Place:
    """Where a value sits in a record, for the rules in the module docstring.

    ``under_body``: below a ``body`` key. ``in_events``: an entry of an ``events`` list.
    ``tool_scope``: inside a tool scope that no message role or event has closed.
    ``in_tool_io``: the nearest enclosing classified field or event is tool I/O.
    """

    under_body: bool = False
    in_events: bool = False
    tool_scope: bool = False
    in_tool_io: bool = False


def _scope_kind(obj: dict, place: _Place) -> str | None:
    """``content`` or ``tool`` when the whole dictionary is one message or tool scope.

    A message event (by ``name`` or ``event.name``) or a body entry with role system, user or
    assistant is ``content``, and closes any tool scope around it. An entry of an ``events``
    list named ``gen_ai.tool.message``, or a body entry with role ``tool``, is ``tool``.
    Content wins when a dictionary is both. Anything else is ``None``.
    """
    role = _text(obj, "role") if place.under_body else ""
    if role in MESSAGE_ROLES or any(_text(obj, key) in MESSAGE_EVENTS for key in EVENT_NAME_KEYS):
        return "content"
    if role == TOOL_ROLE or (place.in_events and _text(obj, "name") in TOOL_EVENTS):
        return "tool"
    return None


def _event(obj: dict) -> tuple[str, str] | None:
    """The message or tool event a dictionary names by ``name`` or ``event.name``, or ``None``."""
    hits = (_attribute_pair(key, obj[key]) for key in EVENT_NAME_KEYS if key in obj)
    return next((hit for hit in hits if hit is not None), None)


@dataclass
class _Scan:
    """One parsed record, walked once by the rules in the module docstring.

    ``fields`` counts message-content and tool I/O fields by label, which is fixed vocabulary,
    never record text. ``leaves`` holds every key and string leaf with whether it lies in tool
    I/O. ``objects`` holds every decoded dictionary. ``bounded`` is set when a dictionary or
    list lay past ``WALK_DEPTH``, or a string leaf held JSON past ``JSON_DEPTH``.
    """

    tool_record: bool
    fields: dict[str, Counter] = field(
        default_factory=lambda: {"content": Counter(), "tool": Counter()}
    )
    leaves: list[tuple[str, bool]] = field(default_factory=list)
    objects: list[dict] = field(default_factory=list)
    bounded: bool = False

    @classmethod
    def of(cls, value: dict) -> _Scan:
        """Walk one parsed record."""
        scan = cls(_tool_record(value))
        scan._walk(value, 0, 0, _Place())
        return scan

    def _kind(self, hit: tuple[str, str], place: _Place) -> str:
        """``tool`` for tool I/O, by the field itself or by its context, else ``content``."""
        kind, label = hit
        if kind == "tool" or (place.tool_scope and label in TOOL_SCOPE_FIELDS):
            return "tool"
        return "tool" if self.tool_record and label in TOOL_RECORD_FIELDS else "content"

    def _walk(self, value: object, depth: int, nested: int, place: _Place) -> None:
        if isinstance(value, str):
            self._string(value, nested, place)
        elif isinstance(value, (dict, list)) and depth > WALK_DEPTH:
            self.bounded = True
        elif isinstance(value, list):
            for child in value:
                self._walk(child, depth + 1, nested, place)
        elif isinstance(value, dict):
            self._dict(value, depth, nested, place)

    def _string(self, text: str, nested: int, place: _Place) -> None:
        self.leaves.append((text, place.in_tool_io))
        inner = _json_container(text)
        if inner is not None and nested >= JSON_DEPTH:
            self.bounded = True
        elif inner is not None:
            self._walk(inner, 0, nested + 1, place)

    def _enter(self, obj: dict, place: _Place) -> _Place:
        """The place inside ``obj``: its tool scope, and whether it lies in tool I/O."""
        scope = _scope_kind(obj, place)
        inside = replace(
            place,
            tool_scope=place.tool_scope if scope is None else scope == "tool",
            in_tool_io=place.in_tool_io and scope != "content",
        )
        event = _event(obj)
        if event is not None:
            inside = replace(inside, in_tool_io=self._kind(event, inside) == "tool")
        return inside

    def _dict(self, obj: dict, depth: int, nested: int, place: _Place) -> None:
        self.objects.append(obj)
        inside = self._enter(obj, place)
        for key, child in obj.items():
            if isinstance(key, str):
                self.leaves.append((key, inside.in_tool_io))
            in_tool_io = inside.in_tool_io
            hit = _classify_pair(key, child, inside.under_body)
            if hit is not None:
                kind = self._kind(hit, inside)
                self.fields[kind][hit[1]] += 1
                in_tool_io = kind == "tool"
            below = replace(
                inside,
                under_body=inside.under_body or key == "body",
                in_events=key == "events",
                in_tool_io=in_tool_io,
            )
            self._walk(child, depth + 1, nested, below)


def _found(text: str, leaves: list[str]) -> bool:
    return bool(text) and any(text in leaf for leaf in leaves)


def _outside_tool_io(
    scan: _Scan, markers: dict[str, str], hits: dict[str, bool]
) -> dict[str, bool]:
    """For each marker, whether a hit in this parsed record lies outside its tool I/O.

    A hit lies inside tool I/O only when the marker is in a tool I/O leaf and in no other key or
    leaf. Anything else counts as outside, and so does every hit in a record that a depth bound
    cut short, because the part that was not walked could hold the marker anywhere.
    """
    if scan.bounded:
        return hits
    tool = [text for text, in_tool_io in scan.leaves if in_tool_io]
    rest = [text for text, in_tool_io in scan.leaves if not in_tool_io]
    return {
        name: hit and (_found(markers[name], rest) or not _found(markers[name], tool))
        for name, hit in hits.items()
    }


def _by_group(fields: dict[str, Counter]) -> dict[str, dict[str, int]]:
    return {group: dict(counts) for group, counts in fields.items() if counts}


def _nonzero(found: dict[str, Counter]) -> dict[str, dict[str, int]]:
    """Each marker's records by group, without the groups where it was not found."""
    return {name: {g: c for g, c in counts.items() if c} for name, counts in found.items()}


def _shared(fields: dict[str, Counter]) -> dict[str, int]:
    total: Counter = Counter()
    for group in SHARED_GROUPS:
        total.update(fields.get(group, Counter()))
    return dict(total)


def _cap_names(names: Counter) -> dict[str, int]:
    """At most ``MAX_SPAN_NAMES`` distinct names, most frequent first; the rest are counted."""
    ranked = sorted(((n, c) for n, c in names.items() if n != OTHER), key=lambda x: (-x[1], x[0]))
    kept = dict(ranked[:MAX_SPAN_NAMES])
    other = names.get(OTHER, 0) + sum(c for _, c in ranked[MAX_SPAN_NAMES:])
    if other:
        kept[OTHER] = other
    return kept


def summarize(
    records: list[dict],
    markers: dict[str, str],
    session_id: str,
    runtime_group: str | None = None,
    scrub: Scrub = NO_SCRUB,
    *,
    trace_id: str | None = None,
) -> dict:
    """Describe exported records by shape, location and size, never by content.

    Log groups appear as ``runtime`` (``runtime_group``), ``spans`` or ``other``. Service
    names are not echoed: the summary holds their number and whether they are exactly the
    experiment's. ``scrub`` rejects names that hold the known identifiers.
    ``spans_records_with_trace`` counts the parsed ``spans`` records whose top-level
    ``traceId`` is ``trace_id``; it is 0 without one. ``depth_bounded_by_group`` counts the
    parsed records that a depth bound cut short.
    """
    names = (
        "records_by_group bytes_by_group span_names service_names attribute_keys event_names "
        "log_record_bodies secrets secrets_in_names secret_keys"
    ).split()
    tally: dict[str, Counter] = {name: Counter() for name in names}
    found: dict[str, Counter] = {name: Counter() for name in markers}
    outside: dict[str, Counter] = {name: Counter() for name in markers}
    fields: dict[str, dict[str, Counter]] = {"content": {}, "tool": {}}
    unparsed: Counter = Counter()
    bounded: Counter = Counter()
    session_records, traced, completions = 0, 0, []
    for item in records:
        group = _group_label(item, runtime_group)
        message = str(item.get("@message", ""))
        tally["records_by_group"][group] += 1
        tally["bytes_by_group"][group] += len(message.encode(errors="replace"))
        value = _parse(message)
        leaves = list(_strings(value)) if value is not None else []
        hits = {name: _marker_hit(text, message, leaves) for name, text in markers.items()}
        scan = _Scan.of(value) if value is not None else None
        hits_outside = hits if scan is None else _outside_tool_io(scan, markers, hits)
        for name in markers:
            found[name][group] += int(hits[name])
            outside[name][group] += int(hits_outside[name])
        _count_secrets(message, leaves, tally)
        if value is None or scan is None:
            unparsed[group] += 1
            continue
        if scan.bounded:
            bounded[group] += 1
        _count_secret_keys(scan.objects, tally)
        for kind, counts in scan.fields.items():
            fields[kind].setdefault(group, Counter()).update(counts)
        _shape(value, tally, scrub)
        trace_matches = trace_id is not None and value.get("traceId") == trace_id
        traced += int(group == "spans" and trace_matches)
        nested = list(_walk(value))
        session_records += int(any(d.get("session.id") == session_id for d in nested))
        completions += [
            _completion(d, session_id, scrub) for d in nested if completion_record.ATTRIBUTE in d
        ]
    total = sum(tally["bytes_by_group"].values())
    return {
        "records_by_group": dict(tally["records_by_group"]),
        "bytes_by_group": dict(tally["bytes_by_group"]),
        "total_bytes": total,
        "within_evaluator_limit": total <= LIMIT_BYTES,
        "span_names": _cap_names(tally["span_names"]),
        "service_name_count": len(tally["service_names"]),
        "service_name_matches_experiment": set(tally["service_names"]) == {EXPERIMENT_SERVICE_NAME},
        "records_with_session_attribute": session_records,
        "attribute_keys": dict(tally["attribute_keys"]),
        "event_names": dict(tally["event_names"]),
        "log_record_bodies": dict(tally["log_record_bodies"]),
        "markers": _nonzero(found),
        "markers_outside_tool_io": _nonzero(outside),
        "completion_records": completions,
        "secrets": dict(tally["secrets"]),
        "secrets_in_names": dict(tally["secrets_in_names"]),
        "secret_keys": dict(tally["secret_keys"]),
        "content_fields_by_group": _by_group(fields["content"]),
        "tool_io_by_group": _by_group(fields["tool"]),
        "content_in_shared_groups": _shared(fields["content"]),
        "tool_io_in_shared_groups": _shared(fields["tool"]),
        "unparsed_records": sum(unparsed.values()),
        "unparsed_by_group": dict(unparsed),
        "depth_bounded_by_group": dict(bounded),
        "spans_records_with_trace": traced,
    }


@dataclass
class Retrieved:
    """Rows from a split query, and the time windows (seconds) not fully retrieved.

    A window is listed when it still hit the row limit or the arm's budget ran out first.
    ``ptr_missing`` is set when a real result row had no ``@ptr``.
    """

    rows: list[dict] = field(default_factory=list)
    truncated: list[tuple[int, int]] = field(default_factory=list)
    queries: int = 0
    deadline: float = 0.0
    ptr_missing: bool = False

    def exhausted(self) -> bool:
        """The query count or the elapsed time has reached the arm's budget."""
        return self.queries >= QUERY_BUDGET or time.monotonic() >= self.deadline


def _run_query(logs, groups: list[str], string: str, window: tuple[int, int]) -> list[dict]:
    """Run one Logs Insights query over ``window`` and return its rows, ``@ptr`` included.

    Raises:
        RuntimeError: The query failed, or was stopped after the polling deadline.
    """
    started = logs.start_query(
        logGroupNames=groups,
        startTime=window[0],
        endTime=window[1],
        queryString=string,
        limit=QUERY_LIMIT,
    )
    deadline = time.monotonic() + QUERY_WAIT_SECONDS
    while True:
        time.sleep(2)
        result = logs.get_query_results(queryId=started["queryId"])
        if result["status"] in {"Complete", "Failed", "Cancelled", "Timeout"}:
            break
        if time.monotonic() > deadline:
            try:
                logs.stop_query(queryId=started["queryId"])
            except (ClientError, BotoCoreError) as error:
                raise RuntimeError(
                    "Logs Insights query timed out and could not be stopped"
                ) from error
            raise RuntimeError("Logs Insights query did not finish in time and was stopped")
    if result["status"] != "Complete":
        raise RuntimeError(f"Logs Insights query {result['status']}")
    return [{column["field"]: column["value"] for column in row} for row in result["results"]]


def _split(logs, groups, string, window, depth, out: Retrieved) -> None:
    """Fill ``out`` for ``window``, halving it while a query fills the row limit.

    The halves share ``middle``, so a row stamped on it is in both. A full query keeps its
    rows before it splits, so a budget that ends the split loses nothing already read;
    ``@ptr`` removes the duplicates.
    """
    if out.exhausted():
        out.truncated.append(window)
        return
    out.queries += 1
    rows = _run_query(logs, groups, string, window)
    out.rows.extend(rows)
    if len(rows) < QUERY_LIMIT:
        return
    low, high = window
    if depth >= MAX_SPLIT_DEPTH or high - low < 2:
        out.truncated.append(window)
        return
    middle = (low + high) // 2
    _split(logs, groups, string, (low, middle), depth + 1, out)
    _split(logs, groups, string, (middle, high), depth + 1, out)


def _unique(rows: list[dict]) -> list[dict]:
    """Rows without duplicates, by ``@ptr`` when present and by full record otherwise."""
    seen, kept = set(), []
    for row in rows:
        key = row.get("@ptr") or json.dumps(row, sort_keys=True)
        if key not in seen:
            seen.add(key)
            kept.append({k: v for k, v in row.items() if k != "@ptr"})
    return kept


def query(
    logs,
    groups: list[str],
    trace_id: str | None,
    session_id: str,
    start: datetime,
    end: datetime | None = None,
) -> Retrieved:
    """Run Logs Insights for an arm; split the time window when a query fills the row limit.

    The filter matches the trace ID or the session ID; with ``trace_id`` ``None`` (an arm
    whose transport timed out before a trace was recorded) it matches the session ID alone.
    Rows are merged and de-duplicated. A slice that still fills the limit after
    ``MAX_SPLIT_DEPTH`` halvings keeps its rows and is listed in ``truncated``; so is each
    window not queried once ``QUERY_BUDGET`` queries or ``TIME_BUDGET_SECONDS`` have passed.
    A result row with no ``@ptr`` sets ``ptr_missing``.

    Raises:
        ValueError: An ID is not plain, so it cannot go into the query string.
        RuntimeError: A query failed or did not finish in time (it is stopped first).
    """
    if not SAFE_ID.fullmatch(session_id or ""):
        raise ValueError("The session ID must be 8 to 128 plain characters")
    if trace_id is not None and not SAFE_ID.fullmatch(trace_id):
        raise ValueError("A trace ID must be 8 to 128 plain characters, or None when missing")
    identifiers = [i for i in (trace_id, session_id) if i is not None]
    clauses = " or ".join(f'@message like "{i}"' for i in identifiers)
    string = QUERY.format(filter=clauses, limit=QUERY_LIMIT)
    window = (int(start.timestamp()), int((end or datetime.now(UTC)).timestamp()))
    out = Retrieved(deadline=time.monotonic() + TIME_BUDGET_SECONDS)
    _split(logs, groups, string, window, 0, out)
    out.ptr_missing = any(not row.get("@ptr") for row in out.rows)
    out.rows = _unique(out.rows)
    return out


def write_private(path: Path, text: str) -> None:
    """Write ``text`` to ``path``, readable by the owner only from the first byte."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(text)
    path.chmod(0o600)


def keep_private(s3, archive: dict, request_id: str, arm: str, records: list[dict]) -> None:
    """Keep an arm's raw records in a 0600 local file and the SSE-KMS archive."""
    text = "".join(json.dumps(item, sort_keys=True) + "\n" for item in records)
    write_private(STATE / "phase0/discovery" / request_id / f"{arm}.jsonl", text)
    s3.put_object(
        Bucket=archive["ArchiveBucket"],
        Key=f"phase0/discovery/{request_id}/{arm}.jsonl",
        Body=text.encode(),
        ServerSideEncryption="aws:kms",
        SSEKMSKeyId=archive["ArchiveKeyArn"],
    )


def user_prompts() -> dict[str, str]:
    """The adapter's ``PROMPTS``, read from its source so no Runtime code is imported."""
    for node in ast.parse(ADAPTER.read_text()).body:
        if not isinstance(node, ast.Assign):
            continue
        if any(isinstance(t, ast.Name) and t.id == "PROMPTS" for t in node.targets):
            prompts: dict[str, str] = ast.literal_eval(node.value)
            return prompts
    raise RuntimeError(f"{ADAPTER} defines no PROMPTS")


def _echo_objects(s3, bucket: str) -> Iterator[bytes]:
    token = None
    while True:
        extra: dict[str, str] = {"ContinuationToken": token} if token else {}
        page = s3.list_objects_v2(Bucket=bucket, Prefix="echo/", **extra)
        for item in page.get("Contents", []):
            yield s3.get_object(Bucket=bucket, Key=item["Key"])["Body"].read()
        token = page.get("NextContinuationToken")
        if not page.get("IsTruncated") or not token:
            return


def echoes(
    s3, archive: dict, markers_by_session: dict[str, dict], scrub: Scrub = NO_SCRUB
) -> list[dict]:
    """Summaries of what the echo evaluator stored for these sessions."""
    found = []
    for payload in _echo_objects(s3, archive["ArchiveBucket"]):
        text = payload.decode(errors="replace")
        event = _parse(text)
        if event is None:
            continue
        input_ = event.get("evaluationInput")
        spans = input_.get("sessionSpans") if isinstance(input_, dict) else None
        records = [
            {"@log": "echo:payload", "@message": json.dumps(span)}
            for span in (spans if isinstance(spans, list) else [])
        ]
        for session_id, session_markers in markers_by_session.items():
            if session_id in text:
                found.append(
                    {
                        "session_id": session_id if UUID.fullmatch(session_id) else OTHER,
                        "event_keys": sorted(_plain(key, scrub) for key in event),
                        "evaluation_level": _enum(event["evaluationLevel"], EVALUATION_LEVELS)
                        if event.get("evaluationLevel")
                        else None,
                        "payload_bytes": len(payload),
                        "summary": summarize(records, session_markers, session_id, scrub=scrub),
                    }
                )
    return found


def _label(text: object, scrub: Scrub) -> str | None:
    """A short upper-case label, ``<other>`` for anything else, ``None`` when absent."""
    if not text:
        return None
    if isinstance(text, str) and LABEL.fullmatch(text) and not scrub.leaks(text):
        return text
    return OTHER


def _error_code(text: object, scrub: Scrub) -> str | None:
    """An AWS error code (letters only), ``<other>`` otherwise, ``None`` when absent."""
    if not text:
        return None
    if isinstance(text, str) and ERROR_CODE.fullmatch(text) and not scrub.leaks(text):
        return text
    return OTHER


def _number(value: object) -> int | float | None:
    """The value if it is a number, else ``None``."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def on_demand(session, evaluator_id: str, records: list[dict], scrub: Scrub = NO_SCRUB) -> dict:
    """Send one arm's exported records to the echo evaluator through ``Evaluate``.

    Every record that parses as a JSON object is sent as a span, because discovery asks
    what the evaluator receives from what was exported. The result keeps the label, the value
    and an error code (letters only). It never keeps the explanation, which names a stored
    object, or an error message. The value is kept only as a number and the label only as a
    short upper-case label.
    """
    spans = [v for v in (_parse(str(item.get("@message", ""))) for item in records) if v]
    size = sum(len(json.dumps(span)) for span in spans)
    if size > LIMIT_BYTES:
        return {"spans_sent": 0, "skipped": "over the evaluator's input limit", "bytes": size}
    try:
        response = session.client("bedrock-agentcore").evaluate(
            evaluatorId=evaluator_id, evaluationInput={"sessionSpans": spans}
        )
    except (ClientError, BotoCoreError) as error:
        code = getattr(error, "response", {}).get("Error", {}).get("Code", type(error).__name__)
        return {"spans_sent": len(spans), "error": _error_code(code, scrub)}
    results = response.get("evaluationResults") or [{}]
    result = results[0]
    return {
        "label": _label(result.get("label"), scrub),
        "value": _number(result.get("value")),
        "errorCode": _error_code(result.get("errorCode"), scrub),
        "spans_sent": len(spans),
    }


def coverage(row: dict) -> dict:
    """Which IDs a comparison row carries, and so how its records can be queried.

    ``queried_by`` is ``trace+session``, ``session`` (no trace ID: the transport timed out
    before one was recorded) or ``none`` (no session ID; the arm is not queried).
    """
    session, trace = bool(row.get("session_id")), bool(row.get("trace_id"))
    queried_by = "trace+session" if session and trace else "session" if session else "none"
    return {"session": session, "trace": trace, "queried_by": queried_by}


def _shared_marker_hits(exported: dict) -> list[str]:
    """The markers found in a shared group, as fixed labels; a found marker is content.

    ``marker:<name>`` when a shared-group hit lies outside tool I/O, and
    ``marker_in_tool_io_only:<name>`` when every one lies inside tool I/O fields, such as a
    tool result that quotes the answer. Both are violations; the label tells them apart.
    """
    labels = []
    for name, groups in exported["markers"].items():
        if not any(groups.get(group) for group in SHARED_GROUPS):
            continue
        outside = exported["markers_outside_tool_io"][name]
        plain = any(outside.get(group) for group in SHARED_GROUPS)
        labels.append(f"marker:{name}" if plain else f"marker_in_tool_io_only:{name}")
    return sorted(labels)


def _coverage_incomplete(exported: dict, coverage: dict, status: str) -> bool:
    """The arm lacks the positive evidence that ``isolated`` needs.

    That evidence is: a status in ``JUDGED_STATUSES``, both IDs queried, no truncated window,
    a ``@ptr`` on every row, every shared-group record parsed and walked within the depth
    bounds, a ``spans`` record that carries the arm's trace, and a runtime record when the arm
    completed.
    """
    cut = ("unparsed_by_group", "depth_bounded_by_group")
    gaps = (
        status not in JUDGED_STATUSES,
        coverage["queried_by"] != "trace+session",
        exported["truncated"],
        exported["ptr_missing"],
        any(exported[key].get(group) for key in cut for group in SHARED_GROUPS),
        not exported["spans_records_with_trace"],
        status == "COMPLETED" and not exported["records_by_group"].get("runtime"),
    )
    return any(gaps)


def isolation(exported: dict | None, coverage: dict, status: str) -> str:
    """One arm's verdict: ``violation``, ``unverified`` or ``isolated``.

    A message-content field or a marker in a shared group is a violation, whatever the
    coverage. Otherwise the verdict is ``isolated`` only with positive evidence
    (``_coverage_incomplete``); anything less is ``unverified``. Tool I/O never decides it.
    """
    if exported is not None and (
        exported["content_in_shared_groups"] or _shared_marker_hits(exported)
    ):
        return "violation"
    if exported is None or _coverage_incomplete(exported, coverage, status):
        return "unverified"
    return "isolated"


def overall_isolation(arms: dict) -> str:
    """The run's verdict: the worst of its arms, ``unverified`` when there are none."""
    verdicts = {arm["isolation"] for arm in arms.values()}
    return next((v for v in ISOLATION_ORDER if v in verdicts), "unverified")


def _halt_reason(arms: dict) -> str:
    """Which arm, group and fields violated isolation: labels only, never record text."""
    parts: list[str] = []
    for name, arm in sorted(arms.items()):
        if arm["isolation"] != "violation":
            continue
        exported = arm["exported"]
        for group in SHARED_GROUPS:
            fields = sorted(exported["content_fields_by_group"].get(group, {}))
            parts.extend(f"{name}/{group}: {field}" for field in fields)
        parts.extend(f"{name}: {hit}" for hit in _shared_marker_hits(exported))
    return "message content in shared log groups: " + "; ".join(parts)


def write_halt(request_id: str, reason: str) -> tuple[Path, bool]:
    """Record an isolation violation in a new ``phase0/HALT`` (0600); an existing one is kept.

    ``O_EXCL`` creates the file or fails, so an existing file, or a link in its place, is
    never replaced or followed. Returns the path and whether this call created the file.
    """
    path = STATE / "phase0" / guards.HALT_NAME
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    written_at = datetime.now(UTC).isoformat()
    payload = {"reason": reason, "request_id": request_id, "written_at": written_at}
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return path, False
    with os.fdopen(descriptor, "w") as handle:
        handle.write(json.dumps(payload, indent=1, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return path, True


@dataclass
class Halt:
    """This run's ``phase0/HALT``, set by the first arm in violation.

    ``existed`` is true when the file was already there, so this run did not write it.
    """

    path: Path | None = None
    existed: bool = False

    def record(self, request_id: str, reason: str) -> None:
        """Write HALT for the first violation; a later violation keeps the first file."""
        if self.path is None:
            self.path, created = write_halt(request_id, reason)
            self.existed = not created

    def instruction(self, ids: dict) -> str:
        """What the operator does now: disable the online evaluation configuration."""
        config = ids.get("online_config_id") or "<online_config_id missing from discovery-ids.json>"
        state = "already existed" if self.existed else "written"
        return (
            f"Message content reached a shared log group; {self.path} {state} and on-demand "
            "Evaluate skipped. Disable the online configuration now: UpdateOnlineEvaluationConfig "
            f"executionStatus=DISABLED on {config}. The maintainer reviews the cause before "
            "moving HALT to .local/managed-evaluation/quarantine/."
        )


def _arm(services: dict, context: dict, row: dict, cover: dict) -> tuple[dict, list[dict]]:
    """Collect and judge one arm; return it with its records, which the caller archives."""
    trace = row.get("trace_id") or None
    found = markers(row.get("answer") or "", context["skill"], context["prompt"])
    got = query(services["logs"], context["groups"], trace, row["session_id"], context["start"])
    records = got.rows
    exported = summarize(
        records, found, row["session_id"], context["groups"][0], context["scrub"], trace_id=trace
    )
    exported["truncated"] = bool(got.truncated)
    exported["ptr_missing"] = got.ptr_missing
    exported["truncated_windows"] = [
        {
            "start": datetime.fromtimestamp(low, UTC).isoformat(),
            "end": datetime.fromtimestamp(high, UTC).isoformat(),
        }
        for low, high in got.truncated
    ]
    status = _status(row["status"])
    arm = {"status": status, "coverage": cover, "exported": exported, "markers": found}
    arm["isolation"] = isolation(exported, cover, status)
    return arm, records


def _arm_names(rows: list[dict]) -> list[str]:
    """Each row's arm.

    Raises:
        ValueError: Two rows name the same arm, so one arm's verdict would replace the other's.
    """
    names = [_enum(row["arm"], ARMS) for row in rows]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise ValueError(
            f"The comparison names an arm more than once: {', '.join(repeated)}; "
            "each arm must have exactly one row"
        )
    return names


def _collect(
    services: dict, context: dict, rows: list[dict], halt: Halt
) -> tuple[dict, dict, dict]:
    """Query, judge and archive each arm in turn.

    Each arm is judged before its records are archived, under its validated name. ``halt``
    records the first violating arm before that arm's archive upload and before any later
    arm is queried, so a later failure cannot lose it. Returns the arms, each queried arm's
    records, and each session's markers for the echo lookup.

    Raises:
        ValueError: Two rows name the same arm (``_arm_names``), before any query.
    """
    arms: dict[str, dict] = {}
    records_by_arm: dict[str, list[dict]] = {}
    by_session: dict[str, dict] = {}
    for name, row in zip(_arm_names(rows), rows, strict=True):
        cover = coverage(row)
        if cover["queried_by"] == "none":
            status = _status(row["status"])
            arms[name] = {
                "status": status,
                "exported": None,
                "coverage": cover,
                "isolation": isolation(None, cover, status),
            }
            continue
        arm, records = _arm(services, context, row, cover)
        by_session[row["session_id"]] = arm.pop("markers")
        arms[name], records_by_arm[name] = arm, records
        if arm["isolation"] == "violation":
            halt.record(context["request_id"], _halt_reason(arms))
        keep_private(services["s3"], context["archive"], context["request_id"], name, records)
    return arms, records_by_arm, by_session


def _context(request_id: str, caller: str) -> tuple[dict, dict]:
    """Load the comparison, the Runtime outputs and the experiment's inputs for one run.

    Raises:
        ValueError: The Runtime outputs are malformed (``Scrub.for_runtime``).
        guards.TargetMismatch: The Runtime's log group names the protected Runtime.
    """
    job = json.loads((STATE / "comparisons" / f"{request_id}.json").read_text())
    runtime = json.loads((STATE / "runtime-outputs.json").read_text())
    scrub = Scrub.for_runtime(runtime, caller)
    guards.require_not_protected(
        runtime["RuntimeLogGroup"], os.environ.get("PROTECTED_RUNTIME_ID", "")
    )
    ids_path = STATE / "discovery-ids.json"
    report = job["report"]
    lab = report["scenario"]
    started = report.get("live", {}).get("started_at") or report["exported_at"]
    context = {
        "request_id": request_id,
        "archive": json.loads((STATE / "archive-outputs.json").read_text()),
        "ids": json.loads(ids_path.read_text()) if ids_path.exists() else {},
        "prompt": user_prompts()[lab],
        "skill": SKILLS[lab].read_text(),
        "groups": [runtime["RuntimeLogGroup"], "aws/spans"],
        "scrub": scrub,
        "start": datetime.fromisoformat(started) - LOOKBACK,
    }
    return context, report


def _discover(session, services: dict, context: dict, report: dict, halt: Halt) -> Path:
    """Judge and archive each arm, evaluate them unless one violated, and write the summary.

    Returns the summary's path.
    """
    arms, records_by_arm, by_session = _collect(services, context, report["rows"], halt)
    summary: dict = {"request_id": context["request_id"], "lab": report["scenario"], "arms": arms}
    summary["isolation"] = overall_isolation(arms)
    if halt.path is not None:
        summary["halted"] = True
    elif context["ids"]:
        for name, records in records_by_arm.items():
            evaluator_id = context["ids"]["evaluator_id"]
            arms[name]["on_demand"] = on_demand(session, evaluator_id, records, context["scrub"])
    summary["echoes"] = echoes(services["s3"], context["archive"], by_session, context["scrub"])
    path = STATE / "phase0" / f"discovery-{context['request_id']}.json"
    write_private(path, json.dumps(summary, indent=1, sort_keys=True) + "\n")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("request_id")
    args = parser.parse_args()
    if not SAFE_ID.fullmatch(args.request_id):
        parser.error("request_id must be 8 to 128 plain characters")
    guards.require_no_halt(STATE / "phase0")
    session = boto3.Session()
    guards.require_region(session.region_name)
    caller = session.client("sts").get_caller_identity()["Account"]
    guards.require_account(os.environ.get("EXPECTED_AWS_ACCOUNT_ID", ""), caller)
    context, report = _context(args.request_id, caller)
    services = {"logs": session.client("logs"), "s3": session.client("s3")}
    halt = Halt()
    try:
        print(_discover(session, services, context, report, halt))
    finally:
        if halt.path is not None:
            print(halt.instruction(context["ids"]), file=sys.stderr)
    return 0 if halt.path is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
