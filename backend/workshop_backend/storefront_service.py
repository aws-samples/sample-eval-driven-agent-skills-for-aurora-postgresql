"""The storefront's own checkout, against the live database.

What this is for
----------------

A participant can inject a real Aurora incident, walk back to the marketplace, buy the wings, and
- until now - feel nothing, because ``place()`` built an order in browser state. The whole exercise
rested on graphs. This endpoint makes the customer journey depend on the database, so the incident
they created in Ops is the incident they experience as a customer.

The one rule it exists to keep: **the latency the storefront shows is the latency the database
took.** Never ``scenarioActive ? sleep(8000)``. If the database is healthy the number is small
however loudly the scenario rail is lit, and if the database is unreachable the storefront says so
rather than showing a plausible figure.

Why an application-role runner, not the guarded executor
--------------------------------------------------------

The agent's allowlist bounds what *the agent* may do while it is being evaluated. This is the
business placing an order: it writes rows because that is its job. So it gets the same
application-role runner the scenario tooling uses, and the boundary that matters here is a different
one - a bounded ``statement_timeout``, so a contended row fails the order instead of hanging the
customer's browser.

Baseline and latest are the customer's own orders, per action
------------------------------------------------------------

Not a window over the ambient traffic, which would mix the participant's order in with the load
generator's. The first *successful* order of each kind is that kind's baseline, and the most recent
is the comparison.

Per kind, because a plain order and a promotion order are different work. The intended journey is:
place an order, watch it go through, then apply ``GAMEDAY40`` to the next order - and the promotion
is what reaches the objects the lanes break. Holding one baseline across both would report the
promotion's own cost as the incident, which is the sort of number that later gets quoted.

The baseline is the **fastest** successful order of its kind, not the first. Measured in a browser:
the first promotion order read 589ms because it landed straight after a reset whose VACUUM and
ANALYZE had evicted the buffers it then paid for, and the *incident* order that followed read 354ms -
faster than its own baseline, so the comparison said nothing. A cold first click is the normal case
for a participant, so a first-order baseline is not a baseline.

The fastest reading needs no knowledge of which scenario is active, which the service must not
have. An incident only makes the journey slower, so the floor is the healthy one by construction.
It is also self-correcting in the safe direction: if the first order ever lands during an incident,
a later healthy one lowers the floor, and nothing invents a degradation that was not measured.

Keeping them apart also buys the sharper teaching point: during Midweek B the plain checkout stays
fast. The database is not "down". It is specifically sick on the path the promotion uses.

The ambient window is reported alongside as system-scale context, because Midweek's pain is a fleet
of slow checkouts rather than one frozen button.

Checkout writes; the tracker reads a replica
--------------------------------------------

The order goes to the writer because it is a write. The tracker goes to the *reader endpoint*, which
is the only way the third incident is visible at all: reader staleness means the writer has the
courier collecting the order while the replica still says the restaurant is preparing it, and a
tracker pointed at the writer can never show that. It used to be, so it never did.

When no reader is configured the tracker still answers, from the writer, and *says so* - the
response carries which endpoint served it and, when it was the writer, that staleness cannot be
observed from here. Same rule as everywhere else on this path: no silent fallback, because a tracker
quietly reading the writer looks exactly like a replica that is perfectly caught up.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from typing import Any

import aurora_pg_scenarios.agenteats.journey as journey
from aurora_pg_scenarios.agenteats.checkout import read_baseline, read_window

from workshop_backend.models import CheckoutRequest
from workshop_backend.storefront_catalog import (
    CheckoutLine as CatalogCheckoutLine,
)
from workshop_backend.storefront_catalog import catalog_entry, price_order

#: Where the reader endpoint is. Unset means a single-instance cluster, which is a legitimate
#: configuration: the tracker then reads the writer and says that staleness is not observable.
READER_ENDPOINT_ENV = "AGENTEATS_READER_ENDPOINT"

#: Seconds of ambient traffic summarised as "the system right now".
SYSTEM_WINDOW_S = 20.0
#: Seconds of the earliest recorded traffic treated as the healthy system baseline.
SYSTEM_BASELINE_S = 30.0
# Two variants per participant; evict old comparisons, never durable orders.
MAX_COMPARISON_KEYS = 1024

#: Keys `_load_order` carries for the service's own joins and never returns to a customer.
_INTERNAL_ORDER_KEYS = frozenset({"storefront_order_id", "operational_order_id"})


class StorefrontUnavailable(RuntimeError):
    """The database could not be reached, so no honest number can be reported.

    Distinct from a failed checkout. A checkout that timed out on a contended row is a real
    customer outcome with a real elapsed time; this is the harness being unable to measure
    anything, and the storefront must show that rather than a plausible latency.
    """


class StorefrontOrderNotFound(LookupError):
    """The requested order does not exist for this participant."""


class InvalidStorefrontOrder(ValueError):
    """The submitted bag conflicts with the trusted catalog contract."""


def _as_int(value: Any) -> int | None:
    """A status id as a number, or ``None``.

    The two transports disagree about types - the Data API hands back strings for bigint where
    psycopg2 gives ints - and a version comparison across endpoints has to be arithmetic, not
    lexicographic. ``"9" > "10"`` is true, which would report a caught-up replica as ahead.
    """
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_bool(value: Any) -> bool:
    """A boolean column as a Python bool across both transports."""
    if isinstance(value, str):
        return value.strip().lower() in ("t", "true", "1")
    return bool(value)


def _public_order(order: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in order.items() if key not in _INTERNAL_ORDER_KEYS}


#: The stages in order, with ``reached`` decided by the database clock.
_TIMELINE_SELECT_SQL = """SELECT stage, state, noted_at, noted_at <= now() AS reached
                 FROM agenteats.storefront_order_status
                WHERE storefront_order_id = %(order_id)s
                ORDER BY stage"""

#: An order's lines in one statement, from one bound JSON array, kept in the bag's order. Prices
#: travel as JSON strings and are read as numeric, so a Decimal stays exact on both transports.
_ORDER_ITEMS_INSERT_SQL = """INSERT INTO agenteats.storefront_order_items
                (storefront_order_id, dish_id, qty, unit_price, line_total)
            SELECT %(order_id)s,
                   line.item ->> 'dish_id',
                   CAST(line.item ->> 'qty' AS integer),
                   CAST(line.item ->> 'unit_price' AS numeric),
                   CAST(line.item ->> 'line_total' AS numeric)
              FROM jsonb_array_elements(CAST(%(lines)s AS jsonb)) WITH ORDINALITY
                   AS line(item, position)
             ORDER BY line.position"""


def _order_lines_json(lines: Any) -> str:
    return json.dumps(
        [
            {
                "dish_id": line.dish_id,
                "qty": line.qty,
                "unit_price": str(line.unit_price),
                "line_total": str(line.line_total),
            }
            for line in lines
        ]
    )


def _public_order_reference(order_id: int) -> str:
    return f"AE-{order_id:06d}"


def _order_id_from_reference(reference: str) -> int:
    prefix, separator, raw = reference.partition("-")
    if prefix != "AE" or separator != "-" or not raw.isdigit():
        raise StorefrontOrderNotFound(reference)
    return int(raw)


def _transaction(runner: Any):
    factory = getattr(runner, "transaction", None)
    return factory() if callable(factory) else nullcontext(runner)


class _ReaderRunner:
    """A one-statement runner against the reader endpoint.

    Autocommit, so each read is its own transaction. That is not a detail: a tracker holding a
    transaction open across reads would show *its own* snapshot staleness and the workshop would
    teach client-side staleness as Aurora reader lag. The reader probe proves the same property
    explicitly; here it is simply never given the chance to break.

    A fresh connection per call. The probe needs a persistent one because it measures a ~16ms
    phenomenon that a handshake would swamp; this only asks what the replica currently says, and a
    long-lived connection in a web process is a pool this service does not need to own.
    """

    def __init__(self, env: dict[str, str]):
        self._env = dict(env)

    def execute(self, sql: str) -> Any:
        import psycopg
        from psycopg.rows import dict_row

        with psycopg.connect(
            host=self._env[READER_ENDPOINT_ENV],
            dbname=self._env["AGENTEATS_DATABASE"],
            user=self._env["AGENTEATS_PGUSER"],
            password=self._env["AGENTEATS_PGPASSWORD"],
            connect_timeout=10,
            sslmode=self._env.get("PGSSLMODE", "require"),
            options="-c statement_timeout=8000 -c lock_timeout=3000",
            application_name="agenteats:storefront:tracker-read",
            autocommit=True,
            row_factory=dict_row,
        ) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                return [dict(row) for row in cur.fetchall()]


class StorefrontService:
    """One canonical customer journey, measured against Aurora."""

    def __init__(
        self,
        make_runner: Callable[[], Any] | None = None,
        make_reader: Callable[[], Any] | None = None,
    ):
        self._make_runner = make_runner or self._default_runner
        self._make_reader = make_reader or self._default_reader
        self._lock = threading.Lock()
        # Keyed by participant and promotion state, so comparisons are both like-for-like and
        # incapable of crossing participant boundaries.
        self._baselines: dict[tuple[str, bool], dict[str, Any]] = {}
        self._latest: dict[tuple[str, bool], dict[str, Any]] = {}
        self._samples: dict[tuple[str, bool], int] = {}
        self._orders_placed = 0

    @staticmethod
    def _default_runner() -> Any:
        """The application's connection, chosen exactly as the scenario tooling chooses.

        psycopg where it is reachable, which is the in-VPC deployment and the only place the stage
        timings are dominated by Aurora rather than by HTTP.
        """
        import os

        backend = os.environ.get("AURORA_SQL_BACKEND", "").strip().lower()
        if not backend:
            backend = "data-api" if os.environ.get("AURORA_CLUSTER_ARN") else "psycopg"
        if backend == "data-api":
            from aurora_pg_scenarios.data_api_runner import DataApiRunner

            return DataApiRunner()
        from aurora_pg_scenarios.psycopg_runner import PsycopgRunner

        return PsycopgRunner()

    @staticmethod
    def _default_reader() -> Any | None:
        """A connection to the reader endpoint, or ``None`` when there isn't one.

        ``None`` rather than raising, and never a quiet substitution of the writer: a tracker has to
        keep answering on a single-instance cluster, and it also has to be able to say that what it
        answered from cannot show staleness.

        psycopg, the transport every host that runs this backend installs; the reader probe's
        psycopg2 is for the in-VPC runner, which never serves this tracker.
        """
        import os

        endpoint = os.environ.get(READER_ENDPOINT_ENV, "").strip()
        if not endpoint:
            return None
        from aurora_pg_scenarios.agenteats.reader_probe import PROBE_ENV

        env = {name: os.environ.get(name, "").strip() for name in PROBE_ENV}
        if not all(env[name] for name in PROBE_ENV if name != "AGENTEATS_WRITER_ENDPOINT"):
            raise StorefrontUnavailable(
                "reader endpoint is configured but its connection settings are incomplete"
            )
        env["PGSSLMODE"] = os.environ.get("PGSSLMODE", "require")
        return _ReaderRunner(env)

    # -- the journey ------------------------------------------------------

    def place_order(self, *, subject: str, request: CheckoutRequest) -> dict[str, Any]:
        """Retain one durable response for each participant purchase attempt.

        Older clients without a request id retain their original behavior. The
        participant app always supplies a key that survives reload and retries.
        """
        if request.request_id is None:
            return self._place_once(subject=subject, request=request)
        fingerprint = hashlib.sha256(
            request.model_dump_json(exclude={"request_id"}).encode()
        ).hexdigest()
        try:
            runner = self._make_runner()
            # Atomicity is required here; do not silently emulate a transaction.
            with runner.transaction() as writer:
                writer.execute("SET LOCAL statement_timeout = '8s'")
                writer.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%(lock_key)s, 0))",
                    {"lock_key": subject + ":" + request.request_id},
                )
                existing = writer.execute(
                    "SELECT request_fingerprint, checkout_response "
                    "FROM agenteats.storefront_orders "
                    "WHERE participant_key = %(subject)s AND request_id = %(request_id)s",
                    {"subject": subject, "request_id": request.request_id},
                )
                if existing:
                    row = existing[0]
                    if row["request_fingerprint"] != fingerprint:
                        raise InvalidStorefrontOrder(
                            "This purchase attempt already belongs to a different bag."
                        )
                    response = row["checkout_response"]
                    if isinstance(response, str):
                        response = json.loads(response)
                    if not isinstance(response, dict):
                        raise StorefrontUnavailable("recorded checkout response is incomplete")
                    return response
                result = self._place_once(
                    subject=subject, request=request, runner=writer, defer_comparison=True
                )
                if result["succeeded"] and result["order_reference"]:
                    writer.execute(
                        "UPDATE agenteats.storefront_orders SET request_id = %(request_id)s, "
                        "request_fingerprint = %(fingerprint)s, "
                        "checkout_response = CAST(%(response)s AS jsonb) "
                        "WHERE storefront_order_id = %(order_id)s",
                        {
                            "request_id": request.request_id,
                            "fingerprint": fingerprint,
                            "response": json.dumps(result, allow_nan=False),
                            "order_id": _order_id_from_reference(result["order_reference"]),
                        },
                    )
            # Commit can fail after every statement succeeded. Publish local
            # comparison evidence only after the transaction context exits.
            self._publish_comparison((subject, request.promo_code is not None), result)
            return result
        except (InvalidStorefrontOrder, StorefrontUnavailable):
            raise
        except Exception as exc:
            raise StorefrontUnavailable(
                "the purchase outcome could not be confirmed; retry this same attempt"
            ) from exc

    def _place_once(
        self,
        *,
        subject: str,
        request: CheckoutRequest,
        runner: Any | None = None,
        defer_comparison: bool = False,
    ) -> dict[str, Any]:
        """Run the canonical checkout once and record it.

        Args:
            subject: The bounded participant identity resolved by the HTTP boundary.
            request: The participant's exact bag and delivery address.

        Raises:
            StorefrontUnavailable: if the database could not be reached at all.
        """
        try:
            priced = price_order(
                [CatalogCheckoutLine(dish_id=line.dish_id, qty=line.qty) for line in request.lines],
                request.promo_code,
            )
        except ValueError as exc:
            raise InvalidStorefrontOrder(str(exc)) from exc

        with_promo = request.promo_code is not None
        try:
            runner = runner if runner is not None else self._make_runner()
        except Exception as exc:
            raise StorefrontUnavailable(f"no database connection: {exc}") from exc
        try:
            result = journey.place_order(runner, with_promo=with_promo).facts()
        except Exception as exc:  # pragma: no cover - defensive; place_order catches per stage
            raise StorefrontUnavailable(f"the checkout could not run: {exc}") from exc

        order: dict[str, Any] | None = None
        if result["succeeded"]:
            order = self._persist_order(
                runner=runner,
                subject=subject,
                request=request,
                priced=priced,
                result=result,
            )

        result["customer"] = "Workshop participant"
        result["order_reference"] = order["id"] if order else None
        result["description"] = (
            ", ".join(
                f"{line.qty}x {entry.name}"
                for line in request.lines
                if (entry := catalog_entry(line.dish_id)) is not None
            )
            if order
            else None
        )
        result["order"] = order

        key = (subject, with_promo)
        with self._lock:
            self._orders_placed += 1
            result["sequence"] = self._orders_placed
            if result["succeeded"]:
                best = self._baselines.get(key)
                # The fastest successful order of this kind. A failed attempt is never a reference,
                # and the first is not either: it is usually cold.
                if best is None or result["database_ms"] < float(best["database_ms"]):
                    result["captured_baseline"] = True
            result["baseline_samples"] = self._samples.get(key, 0) + int(result["succeeded"])
            if not defer_comparison:
                self._publish_comparison_locked(key, result)
        return result

    def _publish_comparison(self, key: tuple[str, bool], result: dict[str, Any]) -> None:
        with self._lock:
            self._publish_comparison_locked(key, result)

    def _publish_comparison_locked(self, key: tuple[str, bool], result: dict[str, Any]) -> None:
        if key not in self._latest and len(self._latest) >= MAX_COMPARISON_KEYS:
            oldest = next(iter(self._latest))
            self._latest.pop(oldest, None)
            self._baselines.pop(oldest, None)
            self._samples.pop(oldest, None)
        if result["succeeded"]:
            self._samples[key] = self._samples.get(key, 0) + 1
            best = self._baselines.get(key)
            if best is None or result["database_ms"] < float(best["database_ms"]):
                self._baselines[key] = dict(result)
        latest = self._latest.get(key)
        if latest is None or result["sequence"] > latest["sequence"]:
            self._latest[key] = dict(result)

    def _persist_order(
        self,
        *,
        runner: Any,
        subject: str,
        request: CheckoutRequest,
        priced: Any,
        result: dict[str, Any],
    ) -> dict[str, Any]:
        started = time.monotonic()
        try:
            with _transaction(runner) as writer:
                # Money is bound as text and cast, so a Decimal stays exact on both transports.
                rows = writer.execute(
                    """INSERT INTO agenteats.storefront_orders
                            (participant_key, operational_order_id, address, promo_code,
                             subtotal, discount, total, lead_dish_id)
                        VALUES (
                            %(subject)s,
                            %(operational_order_id)s,
                            %(address)s,
                            %(promo_code)s,
                            CAST(%(subtotal)s AS numeric),
                            CAST(%(discount)s AS numeric),
                            CAST(%(total)s AS numeric),
                            %(lead_dish_id)s
                        )
                        RETURNING storefront_order_id, placed_at""",
                    {
                        "subject": subject,
                        "operational_order_id": journey.JOURNEY_ORDER_ID,
                        "address": request.address,
                        "promo_code": request.promo_code or None,
                        "subtotal": str(priced.subtotal),
                        "discount": str(priced.discount),
                        "total": str(priced.total),
                        "lead_dish_id": request.lead_dish_id,
                    },
                )
                if not rows:
                    raise RuntimeError("order insert returned no identifier")
                order_id = int(rows[0]["storefront_order_id"])
                placed_at = str(rows[0]["placed_at"])
                writer.execute(
                    _ORDER_ITEMS_INSERT_SQL,
                    {"order_id": order_id, "lines": _order_lines_json(priced.lines)},
                )
                # The whole timeline, in the same transaction as the receipt. The schedule is
                # the scenarios package's, so the upgrade path backfills the same five stages.
                writer.execute(journey.participant_timeline_sql(order_id))
        except Exception as exc:
            raise StorefrontUnavailable(f"the order receipt could not be recorded: {exc}") from exc

        elapsed_ms = (time.monotonic() - started) * 1000.0
        result["database_ms"] = round(float(result["database_ms"]) + elapsed_ms, 1)
        result["stages"].append(
            {
                "name": "order-write",
                "exposes": "participant order persistence",
                "ms": round(elapsed_ms, 1),
                "failed": False,
                "error": None,
            }
        )
        slowest = max(result["stages"], key=lambda stage: float(stage["ms"]), default=None)
        result["slowest_stage"] = slowest["name"] if slowest else None
        return {
            "id": _public_order_reference(order_id),
            "placed_at": placed_at,
            "address": request.address,
            "promo_code": request.promo_code,
            "lead_dish_id": request.lead_dish_id,
            "lines": [
                {
                    "dish_id": line.dish_id,
                    "qty": line.qty,
                    "unit_price": float(line.unit_price),
                    "line_total": float(line.line_total),
                }
                for line in priced.lines
            ],
            "subtotal": float(priced.subtotal),
            "discount": float(priced.discount),
            "total": float(priced.total),
        }

    def latest_order(self, subject: str) -> dict[str, Any] | None:
        try:
            return _public_order(self._load_order(self._make_runner(), subject=subject))
        except StorefrontOrderNotFound:
            return None
        except Exception as exc:
            raise StorefrontUnavailable(f"the latest order could not be read: {exc}") from exc

    def _load_order(
        self,
        runner: Any,
        *,
        subject: str,
        order_reference: str | None = None,
    ) -> dict[str, Any]:
        order_id = None if order_reference is None else _order_id_from_reference(order_reference)
        rows = runner.execute(
            """SELECT storefront_order_id, operational_order_id, address, promo_code,
                       subtotal, discount, total, lead_dish_id, placed_at
                  FROM agenteats.storefront_orders
                 WHERE participant_key = %(subject)s
                   AND storefront_order_id
                       = COALESCE(CAST(%(order_id)s AS bigint), storefront_order_id)
                 ORDER BY storefront_order_id DESC
                 LIMIT 1""",
            {"subject": subject, "order_id": order_id},
        )
        if not rows:
            raise StorefrontOrderNotFound(order_reference or subject)
        row = dict(rows[0])
        order_id = int(row["storefront_order_id"])
        item_rows = runner.execute(
            """SELECT dish_id, qty, unit_price, line_total
                  FROM agenteats.storefront_order_items
                 WHERE storefront_order_id = %(order_id)s
                 ORDER BY storefront_order_item_id""",
            {"order_id": order_id},
        )
        return {
            "id": _public_order_reference(order_id),
            "storefront_order_id": order_id,
            "operational_order_id": int(row["operational_order_id"]),
            "placed_at": str(row["placed_at"]),
            "address": str(row["address"]),
            "promo_code": row.get("promo_code"),
            "lead_dish_id": str(row["lead_dish_id"]),
            "lines": [
                {
                    "dish_id": str(item["dish_id"]),
                    "qty": int(item["qty"]),
                    "unit_price": float(item["unit_price"]),
                    "line_total": float(item["line_total"]),
                }
                for item in item_rows
            ],
            "subtotal": float(row["subtotal"]),
            "discount": float(row["discount"]),
            "total": float(row["total"]),
        }

    def tracker(self, subject: str, order_reference: str) -> dict[str, Any]:
        """The order's current status, as the customer's tracker sees it.

        Read from the reader endpoint where there is one, because that is where the third incident
        lives. The endpoint that answered is part of the answer.

        When a reader answered, the writer is read too and reported beside it. That second read is
        not what a customer would see and is labelled as such - it is there because reader staleness
        is *only* a fact about two endpoints disagreeing. A tracker that showed one number could
        never expose it: "preparing your order" is a perfectly ordinary thing for a tracker to say,
        and it is wrong only relative to a courier who already has the food.

        The writer read is best-effort. It sharpens the display and must never be able to take the
        customer's own tracker down, so a failure is recorded and the customer's answer still
        returns.

        Two timelines travel together. ``state`` and the writer comparison describe the seeded
        cohort order the participant's order is pinned to, which is what the third incident
        needs. ``stages`` and ``current_state`` are the participant's own order, read from the rows
        checkout wrote, and are what the storefront shows: an order placed a minute ago is
        "confirmed", not "delivered", whatever the cohort order's history says.

        The participant's own stages are read from the writer, on the connection that loaded the
        order. They are the customer's tracker and must be true whatever the replica is doing;
        the reader's lag is shown through the cohort feed, where it is the lesson rather than a
        customer left staring at "Placed".
        """
        try:
            writer = self._make_runner()
            order = self._load_order(
                writer,
                subject=subject,
                order_reference=order_reference,
            )
        except StorefrontOrderNotFound:
            raise
        except Exception as exc:
            raise StorefrontUnavailable(f"the order could not be read: {exc}") from exc

        reader = None
        try:
            reader = self._make_reader()
        except Exception as exc:
            # A reader that is configured but unreachable is worth saying out loud rather than
            # papering over with the writer, which would read as a healthy replica.
            raise StorefrontUnavailable(f"the reader endpoint could not be reached: {exc}") from exc
        endpoint = "reader" if reader is not None else "writer"
        try:
            runner = reader if reader is not None else writer
            rows = runner.execute(journey.tracker_sql(order["operational_order_id"]))
            stage_rows = writer.execute(
                _TIMELINE_SELECT_SQL, {"order_id": order["storefront_order_id"]}
            )
        except Exception as exc:
            raise StorefrontUnavailable(f"the tracker could not be read: {exc}") from exc
        row = dict(rows[0]) if rows else {}
        stages = [
            {
                "stage": int(stage["stage"]),
                "state": str(stage["state"]),
                "noted_at": str(stage["noted_at"]),
                "reached": _as_bool(stage.get("reached")),
            }
            for stage in (dict(item) for item in stage_rows)
        ]
        reached = [stage for stage in stages if stage["reached"]]
        current_state = reached[-1]["state"] if reached else None

        writer_row: dict[str, Any] = {}
        writer_error: str | None = None
        if reader is not None:
            try:
                writer_rows = self._make_runner().execute(
                    journey.tracker_sql(order["operational_order_id"])
                )
                writer_row = dict(writer_rows[0]) if writer_rows else {}
            except Exception as exc:
                writer_error = f"{type(exc).__name__}: {exc}"[:200]

        version = _as_int(row.get("status_id"))
        writer_version = _as_int(writer_row.get("status_id"))
        behind_by = (
            writer_version - version if writer_version is not None and version is not None else None
        )
        return {
            "order_reference": order["id"],
            "customer": "Workshop participant",
            "endpoint": endpoint,
            "staleness_observable": endpoint == "reader",
            "endpoint_note": (
                None
                if endpoint == "reader"
                else f"{READER_ENDPOINT_ENV} is unset, so this read came from the writer and "
                "cannot show replica staleness"
            ),
            "status_id": version,
            "state": row.get("state"),
            "noted_at": str(row.get("noted_at")) if row.get("noted_at") else None,
            # The system's own view, for comparison only. `behind_by` is the number of status
            # events the customer's tracker has not caught up to, and it is 0 on a healthy replica
            # rather than absent, so "caught up" and "not measured" stay distinguishable.
            "writer_status_id": writer_version,
            "writer_state": writer_row.get("state") or None,
            "behind_by": behind_by,
            "writer_error": writer_error,
            # The participant's own order, from the rows checkout wrote.
            "cohort_order_id": int(order["operational_order_id"]),
            "stages": stages,
            "current_state": current_state,
            "order": _public_order(order),
        }

    # -- the comparison ---------------------------------------------------

    def journey_state(self, subject: str) -> dict[str, Any]:
        """Baseline, latest, and the ambient system window.

        The system half is read from the database rather than remembered, so it is true even when
        the traffic was started by another process on another host - which is how the ambient
        workload actually runs.
        """
        with self._lock:
            baselines = {
                with_promo: dict(value)
                for (owner, with_promo), value in self._baselines.items()
                if owner == subject
            }
            latests = {
                with_promo: dict(value)
                for (owner, with_promo), value in self._latest.items()
                if owner == subject
            }
            samples = {kind: self._samples.get((subject, kind), 0) for kind in (False, True)}
        # The headline pair is the promotion journey where one exists, because that is the one the
        # incident reaches. The plain journey is reported beside it, and its staying fast is the
        # point rather than an omission.
        headline = True if True in latests else False
        baseline = baselines.get(headline)
        latest = latests.get(headline)

        system: dict[str, Any] | None = None
        system_error: str | None = None
        try:
            runner = self._make_runner()
            healthy = read_baseline(runner, SYSTEM_BASELINE_S)
            current = read_window(runner, "current", SYSTEM_WINDOW_S)
            system = {"healthy": healthy.facts(), "current": current.facts()}
        except Exception as exc:
            # Reported, not swallowed. A missing system window must read as "not measured", never as
            # a healthy one.
            system_error = f"{type(exc).__name__}: {exc}"[:200]

        return {
            "customer": latest.get("customer") if latest else None,
            "order_reference": latest.get("order_reference") if latest else None,
            "description": latest.get("description") if latest else None,
            "promo_code": journey.STOREFRONT_PROMO_CODE,
            "with_promo": headline,
            "baseline": baseline,
            "latest": latest,
            "degradation": _degradation(baseline, latest),
            # Per stage, comparing the same stage before and after. Over a per-statement HTTP
            # transport the *total* is dominated by round trips on both sides, so a real regression
            # in one statement barely moves it; the same stage against itself cancels that out.
            "stage_degradation": _stage_degradation(baseline, latest),
            "baseline_samples": samples[headline],
            "plain": {
                "baseline": baselines.get(False),
                "latest": latests.get(False),
                "degradation": _degradation(baselines.get(False), latests.get(False)),
            },
            "system": system,
            "system_error": system_error,
        }


def _stage_degradation(
    baseline: dict[str, Any] | None, latest: dict[str, Any] | None
) -> dict[str, Any]:
    """Each stage against itself, before and after.

    The transport-honest view. A checkout over the Data API spends a few tens of milliseconds per
    statement on HTTP, so a statement going from 4ms to 78ms - a twentyfold regression - moves the
    total by a fraction. Comparing one stage with the same stage removes that constant from both
    sides and leaves the database's contribution.
    """
    if not baseline or not latest:
        return {}
    before = {stage["name"]: float(stage["ms"]) for stage in baseline.get("stages", [])}
    out: dict[str, Any] = {}
    for stage in latest.get("stages", []):
        was = before.get(stage["name"])
        if was is None or was <= 0.0:
            continue
        out[stage["name"]] = {
            "baseline_ms": round(was, 1),
            "latest_ms": round(float(stage["ms"]), 1),
            "ratio": round(float(stage["ms"]) / was, 2),
            "exposes": stage.get("exposes"),
        }
    return out


def _degradation(baseline: dict[str, Any] | None, latest: dict[str, Any] | None) -> float | None:
    """How much slower the same journey is now than when it was healthy.

    ``None`` rather than 1.0 when there is nothing to compare: a ratio invented from one
    measurement is the kind of number that later gets quoted.
    """
    if not baseline or not latest:
        return None
    before = float(baseline.get("database_ms") or 0.0)
    after = float(latest.get("database_ms") or 0.0)
    if before <= 0.0:
        return None
    return round(after / before, 2)
