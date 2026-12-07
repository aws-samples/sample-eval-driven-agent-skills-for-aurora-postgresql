"""Held, tagged PostgreSQL sessions over the RDS Data API.

Friday needs four backends alive at once, each with a different semantic role and
a different relationship to a lock. The vacuum lane needs one backend holding a
snapshot for the length of an investigation. Hot-row contention needs several
backends queued behind one row. None of that is expressible as a sequence of
one-shot statements, and the Data API has no persistent client connections.

What it does have is server-side transactions keyed by a ``transactionId``, and
that is the whole mechanism. This module owns that lifecycle for all three
AgentEats event families:

  1. ``begin_transaction`` binds a transaction to one backend for its lifetime,
     so every statement on that id runs on the same PID.
  2. ``SET LOCAL application_name`` tags the backend with its scenario role.
     Transaction-scoped on purpose: when the transaction ends the tag goes with
     it, so a leaked tag cannot outlive the session it described.
  3. Role-specific setup statements establish what the session actually *is* -
     a snapshot holder, a row-lock owner, an idle-in-transaction candidate.
  4. The real runtime PID is read back from ``pg_backend_pid()``. It is whatever
     the server assigned; nothing in the workshop may assume otherwise.
  5. A keepalive thread pings every ``keepalive_seconds``, because the Data API
     rolls an idle transaction back after about three minutes - far shorter than
     a participant needs to investigate.

Two details that are easy to get wrong and expensive to debug:

* ``backend_xmin`` is xid-typed and the Data API cannot serialise xid into a
  JSON record set. It has to be cast to text.
* ``start()`` is all-or-nothing. A half-started holder leaves an
  idle-in-transaction backend holding locks, which wedges every later inject and
  reset, so any failure rolls the transaction back before re-raising.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from aurora_pg_scenarios.agenteats import ownership
from aurora_pg_scenarios.data_api_runner import (
    _parse_response,
    build_client,
    resolve_settings,
)

logger = logging.getLogger(__name__)

#: Well inside the Data API's ~3 minute idle-transaction rollback.
DEFAULT_KEEPALIVE_SECONDS = 45.0


@dataclass
class FiredStatement:
    """A statement issued on a held session without waiting for it.

    Exists so a blocked write's duration is measured rather than guessed. ``finished_at``
    stays ``None`` for as long as the statement is stuck, which is itself the observable
    a readiness assertion wants: a waiter that has not returned is a waiter.
    """

    sql: str
    started_at: float
    finished_at: float | None = None
    error: str | None = None

    @property
    def blocked(self) -> bool:
        return self.finished_at is None

    @property
    def seconds(self) -> float:
        """How long it has been running, or how long it took."""
        end = self.finished_at if self.finished_at is not None else time.monotonic()
        return end - self.started_at


@dataclass(frozen=True)
class HeldSession:
    """One live backend the scenario owns.

    ``pid`` is the runtime PID the server assigned on this run. It is reported so
    the UI can display it and so a safety check can resolve it, and it is never
    an input to anything: the identity that matters is ``role``.
    """

    scenario: str
    role: str
    tag: str
    pid: int
    backend_xmin: str | None

    @property
    def terminable(self) -> bool:
        return self.role in ownership.TERMINABLE_ROLES


#: How a held session gets its transport, installed once by the CLI's backend selection so there
#: is exactly one such decision in the process.
#:
#: ``None`` means the RDS Data API, which is the historical behaviour and the participant runtime.
#: It is set to a psycopg2 factory when the active backend is ``psycopg2``, and that is not a
#: convenience: held sessions were Data-API-only while the reader-staleness lane is psycopg-only,
#: so the compound event - a pinned snapshot, a stalled counter row *and* a saturated replica at
#: once - could not run on any single transport at all.
SESSION_CLIENT_FACTORY: Callable[[], Any] | None = None


def use_session_client_factory(factory: Callable[[], Any] | None) -> None:
    """Install the transport every later holder will use. Idempotent, and process-wide."""
    global SESSION_CLIENT_FACTORY
    SESSION_CLIENT_FACTORY = factory


class SessionHolder:
    """A single held, tagged transaction with a keepalive."""

    def __init__(
        self,
        scenario: str,
        role: str,
        *,
        setup: Sequence[str] = (),
        isolation: str | None = None,
        client: Any = None,
        keepalive_seconds: float = DEFAULT_KEEPALIVE_SECONDS,
    ):
        # Validated here as well as in `tag`, because these values are
        # interpolated into a SET statement on a live backend.
        self.tag = ownership.tag(scenario, role)
        self.scenario = scenario
        self.role = role
        self.setup = tuple(setup)
        self.isolation = isolation
        self.keepalive_seconds = keepalive_seconds
        self._client = client
        # Connection settings are resolved on first use, not here. Describing the
        # topology is a pure operation - `build_pool` is read by tests and by the UI -
        # and requiring cluster credentials to name five roles would make the shape of
        # an incident undescribable without an account.
        self._settings: tuple[str, str, str, str | None] | None = None
        self._txn_id: str | None = None
        self._stop = threading.Event()
        self._keepalive: threading.Thread | None = None
        self.session: HeldSession | None = None
        #: Statements fired on this session, with their timing. Append-only.
        self.fired: list[FiredStatement] = []

    @property
    def _connection(self) -> tuple[str, str, str, str | None]:
        if self._settings is None:
            # Data API settings are required only when a Data API client is what will be built.
            # With a client supplied, or a transport factory installed, the ARNs are never used:
            # `Psycopg2SessionClient` ignores them and connects from libpq environment variables.
            needed = self._client is None and SESSION_CLIENT_FACTORY is None
            self._settings = resolve_settings(require=needed)
        return self._settings

    def _rds(self) -> Any:
        """The transport this holder runs its transaction on.

        Three sources, in order: a client handed in (tests), the installed factory (the CLI's
        backend selection), or a Data API client built from the environment.
        """
        if self._client is None:
            factory = SESSION_CLIENT_FACTORY
            self._client = factory() if factory is not None else build_client(self._connection[3])
        return self._client

    def _statement(self, sql: str) -> Any:
        cluster_arn, secret_arn, database, _ = self._connection
        return self._rds().execute_statement(
            resourceArn=cluster_arn,
            secretArn=secret_arn,
            database=database,
            transactionId=self._txn_id,
            sql=sql,
            includeResultMetadata=True,
            formatRecordsAs="JSON",
        )

    def start(self) -> HeldSession:
        """Open the transaction, tag the backend, establish the role, report the PID."""
        cluster_arn, secret_arn, database, _ = self._connection
        txn = self._rds().begin_transaction(
            resourceArn=cluster_arn,
            secretArn=secret_arn,
            database=database,
        )
        self._txn_id = txn["transactionId"]
        try:
            if self.isolation:
                self._statement(f"SET TRANSACTION ISOLATION LEVEL {self.isolation}")
            self._statement(f"SET LOCAL application_name = '{self.tag}'")
            for sql in self.setup:
                self._statement(sql)
            rows = _parse_response(
                self._statement(
                    "SELECT pid, backend_xmin::text AS backend_xmin "
                    "FROM pg_stat_activity WHERE pid = pg_backend_pid()"
                )
            )
        except Exception:
            # All-or-nothing: a half-started holder is an idle backend holding
            # locks, and it wedges every later inject and reset.
            self._rollback()
            raise

        row = rows[0] if rows else {}
        self.session = HeldSession(
            scenario=self.scenario,
            role=self.role,
            tag=self.tag,
            pid=int(row.get("pid", 0)),
            backend_xmin=row.get("backend_xmin"),
        )
        self._start_keepalive()
        return self.session

    def commit(self) -> None:
        """Commit the held transaction, releasing every lock it holds. Idempotent.

        The hot-row lane needs this and the reason is instructive. Its writer herd was first
        built from held transactions that never committed, so terminating the stalled holder
        freed exactly one waiter: the next in the queue took the row, finished its UPDATE,
        and kept the transaction open - becoming the new stall. The queue went 3 -> 2 and
        stopped there. A writer that does not commit *is* a stall, so a herd of them is a
        chain of them, and "the waits collapsed" could never become true.
        """
        if self._txn_id is None:
            return
        self._stop.set()
        cluster_arn, secret_arn, _, _ = self._connection
        try:
            self._rds().commit_transaction(
                resourceArn=cluster_arn,
                secretArn=secret_arn,
                transactionId=self._txn_id,
            )
        except Exception:
            logger.debug("commit of %s failed; treating as closed", self.tag)
        finally:
            self._txn_id = None
            self.session = None

    def fire(self, sql: str, *, then_commit: bool = False) -> None:
        """Run a statement on this session without waiting for it to finish.

        For the one case that needs it: a session that is *supposed* to block. A
        waiter queued behind another session's row lock never returns, so issuing
        it synchronously would hang ``start()`` forever. Fired on a thread, the
        statement blocks server-side, which is exactly the observable state the
        scenario wants, and the transaction stays alive because it has work in
        flight.

        The start and finish times are recorded on :attr:`fired`, which makes the
        blocked duration a *measurement* rather than an inference. The hot-row lane
        needs it: "how long was this write stuck behind the contended row" is the
        latency a participant is being asked about, and the alternative - timing a
        probe write from outside - would hang for as long as the incident lasts.

        ``then_commit`` commits as soon as the statement returns, which is what an
        application's writer actually does. Without it a queued writer holds the row it just
        acquired and becomes the next blocker; see :meth:`commit`.
        """
        record = FiredStatement(sql=sql, started_at=time.monotonic())
        self.fired.append(record)

        def run() -> None:
            try:
                self._statement(sql)
            except Exception as exc:
                record.error = f"{type(exc).__name__}: {exc}"
                logger.debug("fired statement on %s ended: %s", self.tag, record.error)
            finally:
                record.finished_at = time.monotonic()
                if then_commit:
                    self.commit()

        threading.Thread(target=run, name=f"fire-{self.role}", daemon=True).start()

    def _start_keepalive(self) -> None:
        def beat() -> None:
            while not self._stop.wait(self.keepalive_seconds):
                try:
                    self._statement("SELECT 1")
                except Exception:
                    logger.warning("keepalive failed for %s; session is gone", self.tag)
                    return

        self._stop.clear()
        self._keepalive = threading.Thread(target=beat, name=f"keepalive-{self.role}", daemon=True)
        self._keepalive.start()

    def _rollback(self) -> None:
        if self._txn_id is None:
            return
        try:
            cluster_arn, secret_arn, _, _ = self._connection
            self._rds().rollback_transaction(
                resourceArn=cluster_arn,
                secretArn=secret_arn,
                transactionId=self._txn_id,
            )
        except Exception:
            logger.debug("rollback of %s failed; treating as released", self.tag)
        finally:
            self._txn_id = None

    def stop(self) -> None:
        """Halt the keepalive and roll the transaction back. Idempotent."""
        self._stop.set()
        if self._keepalive is not None:
            self._keepalive.join(timeout=5.0)
            self._keepalive = None
        self._rollback()
        self.session = None


@dataclass
class SessionPool:
    """Several held sessions under one scenario identity.

    Started **and stopped in add order**, which is the order the lock relationships
    run in: a blocker is added before whatever queues behind it, so it must also be
    released before them. Measured, because the intuitive reverse order costs 49
    seconds: rolling back a waiter's transaction while its ``UPDATE`` is still queued
    behind the blocker means waiting for a statement that cannot finish until the
    blocker is gone - which is the next step. Release the blocker first and the
    waiter's statement completes at once.

    ``start`` is all-or-nothing for the same reason a single holder is: a partially
    built topology is residue.
    """

    scenario: str
    holders: list[SessionHolder] = field(default_factory=list)

    def add(
        self,
        role: str,
        *,
        setup: Sequence[str] = (),
        isolation: str | None = None,
        client: Any = None,
    ) -> SessionHolder:
        holder = SessionHolder(self.scenario, role, setup=setup, isolation=isolation, client=client)
        self.holders.append(holder)
        return holder

    def start(self) -> list[HeldSession]:
        started: list[HeldSession] = []
        try:
            for holder in self.holders:
                started.append(holder.start())
        except Exception:
            self.stop()
            raise
        return started

    def stop(self) -> None:
        for holder in self.holders:
            holder.stop()

    @property
    def sessions(self) -> list[HeldSession]:
        return [h.session for h in self.holders if h.session is not None]

    def by_role(self, role: str) -> HeldSession | None:
        for session in self.sessions:
            if session.role == role:
                return session
        return None

    @property
    def pids(self) -> dict[str, int]:
        """Role to runtime PID, for reporting and for readiness assertions."""
        return {session.role: session.pid for session in self.sessions}


@contextmanager
def held(pool: SessionPool) -> Iterator[list[HeldSession]]:
    """Run a block with the pool's sessions alive, releasing them afterwards."""
    sessions = pool.start()
    try:
        yield sessions
    finally:
        pool.stop()
