"""Shared host helpers for the Friday and Sunday participant lanes (contract C10).

Both week lanes run on the Code Editor host against the event's Aurora writer, never
through the Midweek RDS Proxy. This module holds what they share: the writer
connection from the libpq environment, each lab's least-privilege checkout login and its
``WeekCheckoutWorker`` launch, the AgentCore Gateway client, and ``run_control``, which
authorizes one owner control through the Gateway, consumes the record and records the
C1 authorization entry. A refused control prints one line that names who refused it
(``refusal_line``): ``Refused by policy: DENIED: <reason>`` only for a Cedar decision.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import lane
import policy_gateway
import week_registry
from executor_policies import TOOL_OWNERS
from workshop_backend.lab_names import shown_lab

if TYPE_CHECKING:
    import psycopg

#: One checkout login per lab, so one lab's rotation never touches the other's workers.
CHECKOUT_ROLES = {
    "friday": "checkout_friday",
    "superbowl": "checkout_sunday",
}
#: The compiled checkout workload both week lanes launch.
WEEK_WORKER_SOURCE = "experiments/scenarios/live-week/WeekCheckoutWorker.java"
#: The file whose content names the run every week worker belongs to.
OWNERSHIP_NAME = "ownership.txt"
JAVA = "/usr/bin/java"
#: Hosts where ``PGSSLMODE=disable`` is accepted: a local PostgreSQL. Everything else is the
#: event's Aurora writer and must use TLS.
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost"})
#: Development only; an event host never sets it. Names one more host that may connect in
#: plaintext, such as a Linux VM's route to the maintainer's local PostgreSQL.
DEV_PLAINTEXT_HOST = "DAT432_DEV_PLAINTEXT_HOST"
RDS_BUNDLE = "the RDS global CA bundle (global-bundle.pem)"
#: libpq modes that may fall back to, or start with, a plaintext connection.
PLAINTEXT_MODES = frozenset({"disable", "allow", "prefer"})
#: What a week-lane worker may inherit from the lane: never a credential, an AWS, Gateway or
#: workshop setting. Database workers also get the libpq connection settings.
WORKER_BASE = ("PATH", "HOME", "LANG", "LC_ALL", "TZ")
WORKER_DATABASE = (
    "PGHOST",
    "PGPORT",
    "PGDATABASE",
    "PGUSER",
    "PGSSLMODE",
    "PGSSLROOTCERT",
    DEV_PLAINTEXT_HOST,
)
#: The database password an owner process received on stdin (``use_worker_password``).
_WORKER_PASSWORD: str | None = None
#: The longest refusal reason printed on a control's one refusal line.
MAX_REASON = 300
#: How a control's one refusal line begins, by who refused it. Only a Cedar decision reads
#: "Refused by policy"; a Gateway call that failed was decided by no layer. The run journal
#: keeps a line that begins with any of these (``workshop_backend.run_journal``).
REFUSED_BY = {
    "policy": "Refused by policy",
    "executor": "Refused by the executor",
    "host": "Refused by the host",
    "gateway": "Gateway call failed",
}
_AUTHORIZATION_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")
_HOST = re.compile(r"[A-Za-z0-9.-]{1,253}")
_DATABASE = re.compile(r"[A-Za-z0-9_-]{1,63}")
_WORKER_NAME = re.compile(r"[a-z][a-z0-9-]{0,30}")
_REGISTRY_SQL = (
    "SELECT run_id, worker_run, owner, interruption, lifecycle, "  # noqa: S608 - fixed schema
    "registry_version, restart_count, backend_pid, backend_start::text AS backend_start "
    f"FROM {week_registry.SCHEMA}.worker_registry WHERE run_id = %s AND worker_run = %s"
)
#: Attributes a non-superuser administrator (Aurora's master user) may not even state in
#: ALTER ROLE; a role that has one was changed by a superuser and is refused, not repaired.
_SUPERUSER_ONLY = {
    "rolsuper": "SUPERUSER",
    "rolreplication": "REPLICATION",
    "rolbypassrls": "BYPASSRLS",
}
_ROLE_SQL = (
    "SELECT oid, rolname, rolsuper, rolreplication, rolbypassrls FROM pg_roles WHERE rolname = %s"
)
_RESTORE = (
    "ALTER ROLE {role} WITH LOGIN NOCREATEDB NOCREATEROLE INHERIT CONNECTION LIMIT -1 "
    "VALID UNTIL 'infinity' PASSWORD {verifier}"
)
#: Every object privilege on the schema is revoked, then only the worker's are granted:
#: ``UPDATE merchants SET open_orders = open_orders + 1 WHERE run_id = ? AND merchant_id = ?``
#: and an INSERT of five named ``checkout_orders`` columns.
_GRANTS = (
    "REVOKE ALL ON ALL TABLES IN SCHEMA {schema} FROM {role}",
    "REVOKE ALL ON ALL SEQUENCES IN SCHEMA {schema} FROM {role}",
    "REVOKE ALL ON ALL ROUTINES IN SCHEMA {schema} FROM {role}",
    "REVOKE ALL ON SCHEMA {schema} FROM {role}",
    "GRANT USAGE ON SCHEMA {schema} TO {role}",
    "GRANT SELECT (run_id, merchant_id, open_orders), UPDATE (open_orders) "
    "ON {schema}.merchants TO {role}",
    "GRANT INSERT (run_id, order_id, event_id, merchant_id, schema_version) "
    "ON {schema}.checkout_orders TO {role}",
)
_DEPENDENCIES_SQL = """
SELECT d.deptype,
       d.dbid = (SELECT oid FROM pg_database WHERE datname = current_database()) AS here,
       CASE d.classid
         WHEN 'pg_class'::regclass THEN (SELECT relnamespace FROM pg_class WHERE oid = d.objid)
         WHEN 'pg_proc'::regclass THEN (SELECT pronamespace FROM pg_proc WHERE oid = d.objid)
         WHEN 'pg_namespace'::regclass THEN d.objid
       END = (SELECT oid FROM pg_namespace WHERE nspname = %(schema)s) AS in_schema
FROM pg_shdepend d
WHERE d.refclassid = 'pg_authid'::regclass AND d.refobjid = %(role)s
"""


class LaneRefused(Exception):
    """A refusal the CLI reports on one line and exits 2 for (C2).

    ``printed`` is True when the refusal line was already printed, as ``run_control``
    does for a policy refusal; the CLI then prints nothing more.
    """

    def __init__(self, message: str, *, printed: bool = False) -> None:
        super().__init__(message)
        self.printed = printed


# --- the writer ------------------------------------------------------------------------


def _writer_host() -> str:
    """Return ``PGHOST``, refusing a missing value, any RDS Proxy or an address override."""
    host = os.environ.get("PGHOST", "")
    if not _HOST.fullmatch(host):
        raise LaneRefused("Set PGHOST to the Aurora writer endpoint before a live run starts.")
    if os.environ.get("PGHOSTADDR") or os.environ.get("PGSERVICE"):
        raise LaneRefused(
            "Unset PGHOSTADDR and PGSERVICE: the live runs connect to exactly the PGHOST "
            "writer the Java checkout worker uses."
        )
    normalized = host.lower().rstrip(".")
    proxy = os.environ.get("MIDWEEK_PROXY_ENDPOINT", "").lower().rstrip(".")
    if normalized == proxy or ".proxy-" in normalized:
        raise LaneRefused(
            "PGHOST names an RDS Proxy endpoint. The live runs connect to the Aurora writer "
            "directly, never through the Midweek Proxy."
        )
    return normalized


def _port_and_database() -> tuple[str, str]:
    """``PGPORT`` (default 5432) and ``PGDATABASE``, validated once for Python and Java."""
    port = os.environ.get("PGPORT", "5432")
    if not port.isdecimal() or not 0 < int(port) < 65536:
        raise LaneRefused("PGPORT must be a TCP port number.")
    database = os.environ.get("PGDATABASE", "")
    if not _DATABASE.fullmatch(database):
        raise LaneRefused("Set PGDATABASE to the workshop database before a live run starts.")
    return port, database


def _local(host: str) -> bool:
    """``host`` is a local PostgreSQL: ``LOCAL_HOSTS``, or the development-only override."""
    override = os.environ.get(DEV_PLAINTEXT_HOST, "").lower().rstrip(".")
    return host in LOCAL_HOSTS or (bool(override) and host == override)


def _tls() -> dict[str, str]:
    """The writer's TLS: ``lane.libpq_tls()`` locally, and always verify-full on Aurora.

    A local PostgreSQL (``LOCAL_HOSTS``, or the host ``DAT432_DEV_PLAINTEXT_HOST`` names in
    development) takes ``lane.libpq_tls()`` as given. Any other
    host is verified against ``PGSSLROOTCERT`` with ``verify-full``: ``require`` and
    ``verify-ca`` are upgraded, because neither checks the host name.

    Raises:
        LaneRefused: ``PGSSLMODE`` is not a libpq mode; or, for a host that is not local,
            it is ``disable``, ``allow`` or ``prefer`` (each may connect in plaintext), or
            ``PGSSLROOTCERT`` is unset.
    """
    try:
        tls = lane.libpq_tls()
    except ValueError as error:
        raise LaneRefused(str(error)) from error
    if _local(_writer_host()):
        return tls
    if tls["sslmode"] in PLAINTEXT_MODES:
        raise LaneRefused(
            f"PGSSLMODE={tls['sslmode']} may connect in plaintext and is only for a local "
            f"PostgreSQL. Unset it and set PGSSLROOTCERT to {RDS_BUNDLE} for the Aurora writer."
        )
    root = tls.get("sslrootcert")
    if not root:
        raise LaneRefused(
            f"Set PGSSLROOTCERT to {RDS_BUNDLE}: the live runs verify the Aurora writer's "
            "certificate and host name against it."
        )
    return {"sslmode": "verify-full", "sslrootcert": root}


def libpq_settings() -> dict[str, str]:
    """The writer's libpq settings, validated as the lanes validate them, for a tool such as psql.

    Returns:
        ``PGHOST``, ``PGPORT``, ``PGDATABASE``, ``PGSSLMODE`` and, when set, ``PGSSLROOTCERT``.

    Raises:
        LaneRefused: As ``writer_connection`` for the host, port, database and TLS settings.
    """
    port, database = _port_and_database()
    tls = _tls()
    settings = {
        "PGHOST": _writer_host(),
        "PGPORT": port,
        "PGDATABASE": database,
        "PGSSLMODE": tls["sslmode"],
    }
    if "sslrootcert" in tls:
        settings["PGSSLROOTCERT"] = tls["sslrootcert"]
    return settings


def worker_environment(*, database: bool) -> dict[str, str]:
    """The whole environment of one week-lane worker: the lane's, minus everything private.

    Args:
        database: Whether the worker connects to the writer itself (the owners do; the Java
            checkout worker and the payout provider do not).

    Returns:
        ``PATH`` (``/usr/bin:/bin`` when unset), ``HOME``, ``LANG``, ``LC_ALL`` and ``TZ``
        when set; with ``database``, the libpq connection settings but never
        ``PGPASSWORD``; and ``PGPASSFILE=/dev/null``, so libpq never falls back to the
        operator's password file. A database worker receives its password on stdin.
    """
    names = WORKER_BASE + (WORKER_DATABASE if database else ())
    environment = {name: os.environ[name] for name in names if os.environ.get(name)}
    environment.setdefault("PATH", "/usr/bin:/bin")
    environment["PGPASSFILE"] = "/dev/null"
    return environment


def database_password(connection: Any) -> str | None:
    """The password ``connection`` authenticated with, to hand an owner on stdin, or None."""
    return connection.info.password or None


def use_worker_password(password: str | None) -> None:
    """Make every later ``writer_connection`` in this owner process use ``password``.

    An owner calls it once at start with the password it read on stdin; its environment
    carries none (``worker_environment``).
    """
    global _WORKER_PASSWORD
    _WORKER_PASSWORD = password or None


#: Java ``Properties.load``'s line breaks, blank characters and one-letter escapes.
_LINE_BREAK = re.compile(r"\r\n|\r|\n")
_BLANK = " \t\f"
_ESCAPES = {"t": "\t", "n": "\n", "r": "\r", "f": "\f"}


def read_private_properties(text: str, names: tuple[str, ...]) -> dict[str, str]:
    """Parse a private startup payload exactly as Java's ``Properties.load`` does.

    The lane writes the Java checkout worker's and Sunday's owners' private handoffs with
    ``lane.properties``; ``WeekCheckoutWorker`` reads its payload with ``Properties.load``
    and Sunday's owners read theirs with this, so both handoffs share one grammar. The
    whole payload is parsed and nothing is stripped from a value except what Java itself
    skips: comments, blank lines, line
    continuations, the blanks around the separator and escapes (``\\t``, ``\\n``, ``\\r``,
    ``\\f``, ``\\uXXXX``, and a backslash before any other character).

    Args:
        text: The whole payload.
        names: The names that must be present; a value may be empty.

    Returns:
        Every name and value, the last of any repeated name winning, as in Java.

    Raises:
        ValueError: A name in ``names`` is missing, or a ``\\u`` escape is malformed.
    """
    values = dict(_property(line) for line in _logical_lines(text))
    missing = [name for name in names if name not in values]
    if missing:
        raise ValueError(f"The private startup input lacks {', '.join(missing)}.")
    return values


def _logical_lines(text: str) -> Iterator[str]:
    """Java's logical lines: comments and blanks dropped, continuations joined."""
    lines = iter(_LINE_BREAK.split(text))
    for line in lines:
        line = line.lstrip(_BLANK)
        if not line or line[0] in "#!":
            continue
        while (len(line) - len(line.rstrip("\\"))) % 2:
            line = line[:-1] + next(lines, "").lstrip(_BLANK)
        yield line


def _property(line: str) -> tuple[str, str]:
    """Split one logical line at its first unescaped ``=``, ``:`` or blank, then unescape."""
    index = 0
    while index < len(line) and line[index] not in "=:" + _BLANK:
        index += 2 if line[index] == "\\" else 1
    rest = line[index:].lstrip(_BLANK)
    if rest[:1] in ("=", ":"):
        rest = rest[1:].lstrip(_BLANK)
    return _unescape(line[:index]), _unescape(rest)


def _unescape(text: str) -> str:
    out, index = [], 0
    while index < len(text):
        char, index = text[index], index + 1
        if char == "\\" and index < len(text):
            char, index = text[index], index + 1
            if char == "u":
                code = text[index : index + 4]
                if not re.fullmatch(r"[0-9a-fA-F]{4}", code):
                    raise ValueError("A \\u escape in the private startup input is malformed.")
                char, index = chr(int(code, 16)), index + 4
            else:
                char = _ESCAPES.get(char, char)
        out.append(char)
    return "".join(out)


def writer_connection(
    application_name: str, *, autocommit: bool = True
) -> psycopg.Connection[dict[str, Any]]:
    """Open a connection to the Aurora writer from the libpq environment.

    ``PGHOST``, ``PGPORT`` and ``PGDATABASE`` are validated and passed explicitly, so this
    connection reaches the database the checkout worker's JDBC URL names; ``PGUSER`` and
    ``PGPASSWORD`` (or ``~/.pgpass``) come from the environment as libpq reads them.
    TLS is verify-full against ``PGSSLROOTCERT`` for the Aurora writer; a local PostgreSQL
    follows ``lane.libpq_tls()`` as given (see ``_tls``). The session must be read-write,
    so a reader endpoint is refused. Rows are dicts.

    Args:
        application_name: Shown in ``pg_stat_activity``; names the owner or observer.
        autocommit: Whether each statement commits on its own.

    Returns:
        An open ``psycopg.Connection``.

    Raises:
        LaneRefused: ``PGHOST`` is missing, a Proxy or overridden by ``PGHOSTADDR`` or
            ``PGSERVICE``, ``PGPORT`` or ``PGDATABASE`` is unusable, or the TLS settings are
            refused (``_tls``).
    """
    import psycopg
    from psycopg.rows import dict_row

    port, database = _port_and_database()
    parameters: dict[str, Any] = {
        "host": _writer_host(),
        "port": port,
        "dbname": database,
        **_tls(),
        "target_session_attrs": "read-write",
        "application_name": application_name,
        "autocommit": autocommit,
        "connect_timeout": 10,
        "row_factory": dict_row,
    }
    if _WORKER_PASSWORD:
        parameters["password"] = _WORKER_PASSWORD
    return psycopg.connect(**parameters)


def jdbc_url() -> str:
    """Return ``jdbc:postgresql://<PGHOST>:<PGPORT>/<PGDATABASE>`` for the checkout worker.

    ``targetServerType=primary`` makes pgjdbc refuse anything but the writer.

    Raises:
        LaneRefused: As ``writer_connection`` for the host, port and database.
    """
    host = _writer_host()
    port, database = _port_and_database()
    return f"jdbc:postgresql://{host}:{port}/{database}?targetServerType=primary"


def java_tls_properties() -> dict[str, str]:
    """Return the checkout worker's TLS properties.

    Java verifies the writer's full chain and host name against ``PGSSLROOTCERT``: without
    a root, pgjdbc would fall back to the JVM trust store, which does not hold the RDS
    certificate authorities. ``PGSSLMODE=disable`` is accepted only for a local
    PostgreSQL (``_local``).

    Returns:
        ``{"sslmode": "verify-full", "sslrootcert": PGSSLROOTCERT}``, or
        ``{"sslmode": "disable"}``.

    Raises:
        LaneRefused: The writer's TLS settings are refused (``_tls``), or a local TLS mode
            has no ``PGSSLROOTCERT``.
    """
    tls = _tls()
    if tls["sslmode"] == "disable":
        return {"sslmode": "disable"}
    root = tls.get("sslrootcert")
    if not root:
        raise LaneRefused(
            f"Set PGSSLROOTCERT to {RDS_BUNDLE}: the Java checkout worker verifies the "
            "Aurora writer against it."
        )
    return {"sslmode": "verify-full", "sslrootcert": root}


# --- the checkout login ----------------------------------------------------------------


def _existing_role_problem(cursor: Any, row: dict) -> str | None:
    """Name why an existing checkout role cannot be rotated, or None when it can."""
    role = row["rolname"]
    extra = [attribute for column, attribute in _SUPERUSER_ONLY.items() if row[column]]
    if extra:
        return f"it has {', '.join(extra)}, which only a superuser can set or remove"
    cursor.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE usename = %s", (role,))
    if cursor.fetchone()["n"]:
        return "it has open sessions; stop every checkout worker first"
    cursor.execute("SELECT count(*) AS n FROM pg_auth_members WHERE member = %s", (row["oid"],))
    if cursor.fetchone()["n"]:
        return "it is a member of another role"
    cursor.execute(_DEPENDENCIES_SQL, {"schema": week_registry.SCHEMA, "role": row["oid"]})
    dependencies = cursor.fetchall()
    if any(dependency["deptype"] == "o" for dependency in dependencies):
        return "it owns database objects"
    if not all(dependency["here"] and dependency["in_schema"] for dependency in dependencies):
        return f"it holds privileges outside {week_registry.SCHEMA}"
    return None


def _reset_settings(cursor: Any, role: Any, oid: int) -> None:
    """Remove the role's settings: role-wide and in every database (a run's containment)."""
    from psycopg import sql

    cursor.execute(
        "SELECT DISTINCT d.datname FROM pg_db_role_setting s "
        "JOIN pg_database d ON d.oid = s.setdatabase WHERE s.setrole = %s",
        (oid,),
    )
    for database in [row["datname"] for row in cursor.fetchall()]:
        cursor.execute(
            sql.SQL("ALTER ROLE {role} IN DATABASE {database} RESET ALL").format(
                role=role, database=sql.Identifier(database)
            )
        )
    cursor.execute(sql.SQL("ALTER ROLE {role} RESET ALL").format(role=role))


def ensure_checkout_login(connection: psycopg.Connection[Any], lab: str) -> str:
    """Create or rotate the lab's checkout login with a fresh random password.

    Called only by the lab's ``start``. The role ends with LOGIN, INHERIT, no connection
    limit, no expiry and no other attribute; with no role settings in any database (a
    previous run's containment); and with only what ``WeekCheckoutWorker`` needs on
    ``weekend``. The password is sent as a SCRAM-SHA-256 verifier computed here, so
    its text never reaches a statement or the server's log.

    Args:
        connection: The lane's writer connection with no open transaction; the schema
            must exist, owned by this login.
        lab: ``friday`` or ``superbowl``.

    Returns:
        The new password. Hand it to Java on stdin; never write it to disk.

    Raises:
        LaneRefused: The role has open sessions, SUPERUSER, REPLICATION or BYPASSRLS, a
            role membership, owned objects or privileges outside the schema. Nothing
            changed.
    """
    from psycopg import sql

    if lab not in CHECKOUT_ROLES:
        raise ValueError(f"{lab!r} has no checkout login; labs are {sorted(CHECKOUT_ROLES)}.")
    name = CHECKOUT_ROLES[lab]
    password = secrets.token_urlsafe(32)
    verifier = connection.pgconn.encrypt_password(
        password.encode(), name.encode(), b"scram-sha-256"
    ).decode()
    role, schema = sql.Identifier(name), sql.Identifier(week_registry.SCHEMA)
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (name,))
        cursor.execute(_ROLE_SQL, (name,))
        row = cursor.fetchone()
        if row is None:
            cursor.execute(sql.SQL("CREATE ROLE {role} LOGIN").format(role=role))
            cursor.execute(_ROLE_SQL, (name,))
            row = cursor.fetchone()
        row = cast(dict, row)
        problem = _existing_role_problem(cursor, row)
        if problem:
            raise LaneRefused(f"Refusing to rotate the checkout login {name}: {problem}.")
        cursor.execute(sql.SQL(_RESTORE).format(role=role, verifier=sql.Literal(verifier)))
        _reset_settings(cursor, role, row["oid"])
        for grant in _GRANTS:
            cursor.execute(sql.SQL(grant).format(role=role, schema=schema))
    return password


# --- the checkout worker ---------------------------------------------------------------


def ownership_file(run: lane.LaneRun) -> Path:
    """Return the run's ownership file, writing it with the run ID on first use."""
    path = run.folder / OWNERSHIP_NAME
    if not path.exists():
        path.write_text(run.state["run_id"] + "\n")
    return path


def _events_name(run: lane.LaneRun, name: str) -> str:
    """A new events file for this launch, unused by any file or earlier launch."""
    listed = set(run.state.get("checkout_events", {}).get(name, []))
    candidate, launch = f"events-{name}.jsonl", 1
    while (run.folder / candidate).exists() or candidate in listed:
        launch += 1
        candidate = f"events-{name}-{launch}.jsonl"
    return candidate


def _write_private(path: Path, text: str) -> None:
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(text)
    os.replace(temporary, path)


def worker_status(port: int, key: str, run_id: str, service: str) -> dict:
    """Read a checkout worker's ``/status`` and require it to be this run's service.

    Raises:
        OSError: The worker does not answer yet.
        ValueError: The worker on that port belongs to another run or service.
    """
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/status", headers={"Authorization": f"Bearer {key}"}
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=5) as response:
        status = cast(dict, json.load(response))
    if status.get("run_id") != run_id or status.get("service") != service:
        raise ValueError("The checkout worker on this port belongs to another run.")
    return status


def launch_checkout_worker(
    run: lane.LaneRun,
    *,
    name: str,
    service: str,
    port: int,
    merchant_id: str,
    workers: int,
    pool_size: int,
    timeout_ms: int,
    password: str,
    schema_from_default: bool = False,
    surge_file: Path | None = None,
) -> None:
    """Launch one ``WeekCheckoutWorker`` for the rest of the run's worker lifetime.

    The ownership file and the worker's properties (no credentials) are written in the
    run folder; the lab's checkout login, its password and a fresh control key reach Java
    on stdin only. Each launch gets a new events file, listed under
    ``run.state["checkout_events"][name]``.

    Args:
        run: The loaded lane run.
        name: The worker's name in the run state, ``[a-z][a-z0-9-]{0,30}``.
        service: The worker's service and ``application_name``.
        port: Its loopback status port, 18101 to 18109.
        merchant_id: The restaurant whose merchant row each checkout updates.
        workers: Checkout threads.
        pool_size: HikariCP pool size.
        timeout_ms: The checkout ``statement_timeout``, sent as a startup parameter.
        password: The login's password from this run's ``ensure_checkout_login``.
        schema_from_default: Leave ``schema_version`` to the column default (Sunday's
            migration changes the default); otherwise every order is version 2.
        surge_file: A file in the run folder that holds, once it exists, the epoch second at
            which the worker stops placing orders (it keeps serving status until stopped).

    Raises:
        ValueError: The name is invalid or already running, the compiled runtime differs
            from this checkout, or the run's lifetime has ended. Nothing was written.
        LaneRefused: The writer or TLS configuration is refused.
    """
    if not _WORKER_NAME.fullmatch(name):
        raise ValueError(f"Invalid checkout worker name {name!r}.")
    if name in run.state["pids"]:
        raise ValueError(f"Worker {name} is already running; stop it before launching it again.")
    lane.verify_runtime(lane.RUNTIME, [WEEK_WORKER_SOURCE])
    run_id = run.state["run_id"]
    events = _events_name(run, name)
    values: dict[str, object] = {
        "run": run_id,
        "service": service,
        "url": jdbc_url(),
        "events": events,
        "workers": workers,
        "poolSize": pool_size,
        "port": port,
        "durationSeconds": max(10, min(lane.WORKER_LIFETIME_SECONDS, run.remaining_lifetime())),
        "merchantId": merchant_id,
        "merchantLock": "true",
        "checkoutTimeoutMs": timeout_ms,
        "ownershipFile": str(ownership_file(run)),
        **java_tls_properties(),
    }
    if schema_from_default:
        values["schemaFromDefault"] = "true"
    if surge_file is not None:
        values["surgeFile"] = str(surge_file)
    path = run.folder / f"worker-{name}.properties"
    _write_private(path, lane.properties(values))
    run.state.setdefault("checkout_events", {}).setdefault(name, []).append(events)
    run.persist()
    key = secrets.token_urlsafe(32)
    login = CHECKOUT_ROLES[run.lab]
    private = lane.properties({"user": login, "password": password, "controlKey": key})
    classpath = f"{lane.RUNTIME}{os.pathsep}{lane.RUNTIME / '*'}"
    run.launch_worker(
        name,
        [JAVA, "-Xmx192m", "-cp", classpath, "WeekCheckoutWorker", str(path)],
        identity=str(path),
        ready=lambda: worker_status(port, key, run_id, service),
        private_input=private.encode(),
        env=worker_environment(database=False),
    )


# --- authorized controls ---------------------------------------------------------------


def gateway_client() -> policy_gateway.GatewayClient:
    """Return the AgentCore Gateway client from ``AGENTEATS_GATEWAY_URL`` and ``AWS_REGION``.

    Raises:
        LaneRefused: Either variable is missing on this host.
    """
    import boto3

    url, region = os.environ.get("AGENTEATS_GATEWAY_URL"), os.environ.get("AWS_REGION")
    if not url or not region:
        raise LaneRefused(
            "This host has no AgentCore Gateway configured (AGENTEATS_GATEWAY_URL and "
            "AWS_REGION); no control can be authorized."
        )
    return policy_gateway.GatewayClient(url=url, region=region, session=boto3.Session())


class _IssuingClient:
    """Keeps the record the Gateway issued, so a rejection can name it (C1)."""

    def __init__(self, client: policy_gateway.GatewayClient) -> None:
        self.client = client
        self.issued: str | None = None

    def authorize(self, tool: str, binding: week_registry.Binding) -> dict:
        record = self.client.authorize(tool, binding)
        identifier = record.get("authorization_id")
        if not isinstance(identifier, str) or not _AUTHORIZATION_ID.fullmatch(identifier):
            raise policy_gateway.PolicyRefused(
                "MALFORMED", "the authorization record has no valid authorization_id"
            )
        self.issued = identifier
        return record


def _binding(connection: Any, run_id: str, worker_run: str, owner: str) -> week_registry.Binding:
    """Bind the registry row for ``worker_run`` to the backend live right now."""
    with connection.cursor() as cursor:
        cursor.execute(_REGISTRY_SQL, (run_id, worker_run))
        row = cursor.fetchone()
    if row is None:
        raise week_registry.AuthorizationRejected(
            "MISSING", f"no registry row for {worker_run} in this run"
        )
    if row["owner"] != owner:
        raise week_registry.AuthorizationRejected(
            "BINDING_CHANGED", f"{worker_run} is registered to {row['owner']}, not {owner}"
        )
    live = week_registry.live_identity(connection, int(row["backend_pid"])) or {}
    return week_registry.Binding.from_rows(dict(row), live)


def _record(run: lane.LaneRun, entry: dict) -> dict:
    run.state.setdefault("authorizations", []).append(entry)
    run.persist()
    return entry


def _note_findings(run: lane.LaneRun, findings: dict | None) -> None:
    """Keep the executor's own findings for the entry about to be recorded, by its index.

    The receipt's entry has no room for them (C1); the gate evidence reads them from
    ``state["executor_denials"]``, persisted with the entry.
    """
    if findings is not None:
        index = str(len(run.state.get("authorizations", [])))
        run.state.setdefault("executor_denials", {})[index] = dict(findings)


def _entry(
    tool: str,
    owner: str,
    identifier: str | None,
    decision: str,
    refusal: Exception | None = None,
) -> dict:
    """One C1 authorization entry. A refusal also names the layer that denied (``refused_by``:
    Cedar ``policy`` or the ``executor``, ``None`` when neither decided) and its one-line
    reason, so a receipt says which of the two refused."""
    reason = _one_line(str(getattr(refusal, "reason", ""))) if refusal else ""
    return {
        "tool": tool,
        "owner": owner,
        "authorization_id": identifier,
        "decision": decision,
        "consumed": decision == "ALLOW",
        "refused_by": getattr(refusal, "by", None),
        "reason": reason or None,
    }


def _one_line(text: str) -> str:
    """Collapse whitespace and bound the length, so a refusal prints as one line."""
    line = " ".join(text.split())
    return line if len(line) <= MAX_REASON else line[: MAX_REASON - 3] + "..."


def refusal_line(
    refusal: policy_gateway.PolicyRefused | week_registry.AuthorizationRejected,
) -> str:
    """The one line a refused control prints: who refused, the kind and the bounded reason.

    A ``DENIED`` names its layer (``by``): Cedar policy, or the executor after Policy allowed
    the call. The host's own check of the registry or the authorization rejects with
    ``EXPIRED``, ``REPLAYED``, ``BINDING_CHANGED``, ``MISSING`` or ``UNVERIFIABLE``. A Gateway
    call that failed (``UNAVAILABLE``, ``MALFORMED``) is not a refusal, so its line says so.
    """
    if isinstance(refusal, week_registry.AuthorizationRejected):
        who = "host"
    elif refusal.kind == "DENIED":
        who = "executor" if refusal.by == "executor" else "policy"
    else:
        who = "gateway"
    return f"{REFUSED_BY[who]}: {refusal.kind}: {_one_line(refusal.reason)}"


def _require_control(run: lane.LaneRun, connection: Any, tool: str, owner: str) -> None:
    """Refuse, before any Gateway call, what a receipt or the consume could not take."""
    if tool not in TOOL_OWNERS or owner not in lane.OWNERS:
        raise ValueError(f"{tool!r} for {owner!r} is not an executor tool and owner.")
    if not connection.autocommit or connection.info.transaction_status.name != "IDLE":
        raise ValueError("run_control needs an autocommit connection with no open transaction.")
    if len(run.state.get("authorizations", [])) >= lane.MAX_ENTRIES:
        raise LaneRefused(
            f"This run has recorded {lane.MAX_ENTRIES} authorization attempts, all a receipt "
            f"can hold. Run live {shown_lab(run.lab)} stop, then start a new run."
        )


def run_control[T](
    run: lane.LaneRun,
    connection: psycopg.Connection[Any],
    *,
    tool: str,
    owner: str,
    worker_run: str,
    action: Callable[[], T],
) -> tuple[dict, T]:
    """Authorize one owner control through the Gateway, consume it, then run ``action``.

    The registry row for ``(run_id, worker_run)`` and the live identity are read on
    ``connection`` immediately before the call. ``policy_gateway.execute_authorized``
    requests the record, consumes it in one transaction and only then runs ``action``.
    Every attempt appends its C1 entry to ``run.state["authorizations"]`` and persists it.
    A rejection after the Gateway issued a record, including ``MISSING``, names the issued
    ID: it is what an operator needs to trace that Gateway call.

    Args:
        run: The loaded lane run.
        connection: The lane's writer connection, in autocommit with no open transaction.
        tool: The executor tool, such as ``request_checkpoint``.
        owner: The owner the caller claims; the registry must agree.
        worker_run: The owner's ``<owner>-<8 hex>``.
        action: The local side effect; it runs at most once, after consumption.

    Returns:
        The ALLOW entry and what ``action`` returned.

    Raises:
        ValueError: The tool or owner is unknown, or the connection is not in autocommit
            and idle; nothing was requested or recorded.
        LaneRefused: The run already holds the most entries a receipt takes; or the Gateway
            refused, or the record could not be consumed, in which case the refusal entry
            was recorded and ``refusal_line`` printed (``printed`` is True). Nothing ran.
    """
    _require_control(run, connection, tool, owner)
    issuing = _IssuingClient(gateway_client())
    reached = False

    def guarded() -> T:
        nonlocal reached
        reached = True
        return action()

    try:
        binding = _binding(connection, run.state["run_id"], worker_run, owner)
        consumed, result = policy_gateway.execute_authorized(
            cast(policy_gateway.GatewayClient, issuing),
            connection,
            tool,
            binding,
            action=guarded,
            consumer=f"{run.lab}-cli",
        )
    except (policy_gateway.PolicyRefused, week_registry.AuthorizationRejected) as refusal:
        if reached:
            _record(run, _entry(tool, owner, issuing.issued, "ALLOW"))
            raise
        rejected = isinstance(refusal, week_registry.AuthorizationRejected)
        _note_findings(run, getattr(refusal, "findings", None))
        _record(
            run, _entry(tool, owner, issuing.issued if rejected else None, refusal.kind, refusal)
        )
        line = refusal_line(refusal)
        print(line, flush=True)
        raise LaneRefused(line, printed=True) from refusal
    except BaseException:
        if reached:
            _record(run, _entry(tool, owner, issuing.issued, "ALLOW"))
        raise
    return _record(run, _entry(tool, owner, str(consumed["authorization_id"]), "ALLOW")), result
