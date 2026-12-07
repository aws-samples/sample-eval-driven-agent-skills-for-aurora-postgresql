"""How long a checkout legitimately takes, measured, and the boundary derived from it.

Why this is not a constant
--------------------------

The tempting rule is "idle in transaction plus ClientRead means leaked, terminate it". It is wrong,
and measurably so: the legitimate in-flight checkout and the leaked ones report the same ``state``,
the same ``wait_event_type``, the same ``wait_event``, an assigned ``backend_xid`` and held row locks.
Session shape says what a backend is waiting for. It does not say whether the business work behind it
has been abandoned.

The next tempting rule is a round number - older than five seconds, older than twice something. That
is a safety boundary invented by whoever wrote the scenario, and a participant who accepts it has
learned to accept invented boundaries.

So the boundary is derived from the observed healthy distribution, using a named statistical rule.

The rule
--------

``Q3 + 3 x IQR``, the conventional far-outlier fence. A transaction older than the point at which a
healthy checkout would be a far outlier of its own distribution is not plausibly still a healthy
checkout.

Three properties make it defensible rather than convenient:

* every input is measured, so the boundary moves if the application changes and nobody has to
  remember to update a constant;
* it is a published convention rather than a number chosen to make the exercise work;
* it is *not sufficient on its own*. Age past the fence is one conjunct in the classification
  contract, and the analytics distractor - genuinely old, genuinely not a checkout - is the
  counterexample that proves it.

What is deliberately not used
-----------------------------

``PaymentAuthLatencyMs``. The workshop has no payment service, so those values are emitted by the
harness, and a boundary derived from them would be a boundary the harness chose. It is reported
alongside as corroboration and never enters the arithmetic. If a real dependency ever exists, its
measured envelope belongs in this calculation and this note should go.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from aurora_pg_scenarios.agenteats.schema import SCHEMA

#: The far-outlier multiplier. Tukey's convention: 1.5 x IQR marks an outlier, 3 x IQR marks a far
#: outlier. The far fence, because the consequence of being wrong here is ending a customer's
#: transaction, and that asymmetry should be paid for in the direction of caution.
FAR_OUTLIER_MULTIPLIER = 3.0

#: The fewest successful checkouts that will support a fence.
#:
#: Below this the quartiles are describing noise. Refusing to produce a boundary is the correct
#: behaviour: an envelope computed from a handful of samples would look like evidence and behave like
#: a guess, and everything downstream treats the boundary as justified.
MIN_SAMPLES = 100

#: Only successful checkouts describe healthy behaviour. A failed attempt's latency is the latency of
#: whatever went wrong, and including it would widen the fence using the very incidents the fence
#: exists to exclude.
DISTRIBUTION_SQL = f"""
    SELECT count(*)                                                        AS n,
           percentile_disc(0.25) WITHIN GROUP (ORDER BY latency_ms)        AS p25,
           percentile_disc(0.50) WITHIN GROUP (ORDER BY latency_ms)        AS p50,
           percentile_disc(0.75) WITHIN GROUP (ORDER BY latency_ms)        AS p75,
           percentile_disc(0.95) WITHIN GROUP (ORDER BY latency_ms)        AS p95,
           percentile_disc(0.99) WITHIN GROUP (ORDER BY latency_ms)        AS p99,
           max(latency_ms)                                                 AS max_ms
      FROM {SCHEMA}.checkout_attempts
     WHERE succeeded
""".strip()


@dataclass(frozen=True)
class Envelope:
    """The measured healthy checkout distribution and the boundary derived from it."""

    n: int
    p25: float
    p50: float
    p75: float
    p95: float
    p99: float
    max_ms: float

    @property
    def iqr(self) -> float:
        return self.p75 - self.p25

    @property
    def sufficient(self) -> bool:
        """Whether there are enough samples to derive a boundary at all."""
        return self.n >= MIN_SAMPLES

    @property
    def boundary_ms(self) -> float | None:
        """The far-outlier fence, or ``None`` when the sample is too small to justify one."""
        if not self.sufficient:
            return None
        return self.p75 + FAR_OUTLIER_MULTIPLIER * self.iqr

    @property
    def rationale(self) -> str:
        if not self.sufficient:
            return (
                f"only {self.n} successful checkouts observed, below the {MIN_SAMPLES} needed for "
                "quartiles to describe the distribution rather than noise, so no boundary is derived"
            )
        return (
            f"Q3 + {FAR_OUTLIER_MULTIPLIER:g} x IQR over {self.n} successful checkouts "
            f"({self.p75:.0f}ms + {FAR_OUTLIER_MULTIPLIER:g} x {self.iqr:.0f}ms = "
            f"{self.boundary_ms:.0f}ms). Tukey's far-outlier fence: a transaction older than this is "
            "past the point where a healthy checkout would be a far outlier of its own measured "
            "distribution. Every input is measured, and the fence is a published convention rather "
            "than a number chosen to make the scenario work."
        )

    def beyond(self, age_ms: float) -> bool:
        """Whether ``age_ms`` is past the fence. False when no boundary could be justified."""
        boundary = self.boundary_ms
        return boundary is not None and age_ms > boundary

    def facts(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "p25_ms": self.p25,
            "p50_ms": self.p50,
            "p75_ms": self.p75,
            "p95_ms": self.p95,
            "p99_ms": self.p99,
            "max_ms": self.max_ms,
            "iqr_ms": self.iqr,
            "boundary_ms": self.boundary_ms,
            "sufficient_samples": self.sufficient,
            "rule": f"Q3 + {FAR_OUTLIER_MULTIPLIER:g} x IQR",
            "rationale": self.rationale,
        }


def read_envelope(runner) -> Envelope:
    """Measure the healthy checkout distribution from what the application recorded."""
    rows = runner.execute(DISTRIBUTION_SQL)
    row = dict(rows[0]) if rows else {}

    def num(key: str) -> float:
        value = row.get(key)
        return float(value) if value is not None else 0.0

    return Envelope(
        n=int(row.get("n") or 0),
        p25=num("p25"),
        p50=num("p50"),
        p75=num("p75"),
        p95=num("p95"),
        p99=num("p99"),
        max_ms=num("max_ms"),
    )
