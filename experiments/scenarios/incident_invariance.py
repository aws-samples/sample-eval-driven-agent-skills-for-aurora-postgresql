"""Gate a comparison batch on whether its incident is the same incident.

The mechanical receipts already prove a batch recovered: cycles pass, drains
complete, client and database order-ID sets reconcile exactly. None of that
proves the agent was shown the same *problem* as last time. A batch can pass
every mechanical gate while presenting the investigating agent a materially
different incident - a different victim service, a different timeout layer
saturated, a probe that failed for another reason - and the resulting grades
are then not comparable to the prior batch, though nothing in the output says so.

This derives the incident's observable shape from a reference batch and checks
later batches against it. It is the precondition for comparing grades across
batches at all, and the piece a second scenario owner needs before their
numbers can sit next to anyone else's.

Run ``derive`` once against a qualified batch, commit the spec, then run
``check`` before grading any later batch.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys

# Fractional tolerance for quantities that vary run to run (latency percentiles,
# request counts). Timeout caps and configuration values are compared exactly:
# a changed cap is a changed experiment, not noise.
DEFAULT_TOLERANCE = 0.05


def first_evidence_payload(directory: pathlib.Path) -> dict:
    """Return the first workload-evidence payload the agent received.

    Args:
        directory: Trial directory containing ``tools.jsonl``.

    Returns:
        Parsed evidence payload.

    Raises:
        ValueError: If the trial never received the workload evidence adapter.
    """
    for line in (directory / "tools.jsonl").read_text().splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("phase") != "after":
            continue
        if record["tool"]["name"] != "read_midweek_workload_evidence":
            continue
        blocks = record.get("result", {}).get("content", [])
        text = "".join(b.get("text", "") for b in blocks if isinstance(b, dict))
        payload: dict = json.loads(text)
        return payload
    raise ValueError(f"{directory.name}: no read_midweek_workload_evidence result")


def extract_shape(payload: dict) -> dict:
    """Reduce an evidence payload to the incident's comparable shape.

    Args:
        payload: Evidence payload as returned to the agent.

    Returns:
        Mapping of shape field to observed value. Fields prefixed ``exact_`` are
        compared for equality; the rest are compared within a tolerance.
    """
    window = payload["recent_client_window"]["services"]
    victims = [s for s in window if s.get("errors", 0) > 0]
    healthy = [s for s in window if s.get("errors", 0) == 0 and s.get("committed", 0) > 0]
    if len(victims) != 1 or len(healthy) != 1:
        raise ValueError(
            f"expected exactly one failing and one healthy service, got "
            f"{len(victims)} failing and {len(healthy)} healthy"
        )
    victim, well = victims[0], healthy[0]
    proxy = payload["proxy"]["pool_configuration"]
    probe = payload["independent_checkout_probe"]
    return {
        "exact_victim_committed": victim["committed"],
        "exact_probe_outcome": probe["outcome"],
        "exact_probe_committed_rows": probe["independent_committed_rows"],
        "exact_proxy_borrow_timeout_s": proxy["ConnectionBorrowTimeout"],
        "exact_proxy_max_connections_pct": proxy["MaxConnectionsPercent"],
        "exact_proxy_pinning_filters": len(proxy.get("SessionPinningFilters") or []),
        "exact_proxy_sets_statement_timeout": "statement_timeout" in proxy.get("InitQuery", ""),
        "victim_acquire_p95_ms": victim["acquire_p95_ms"],
        "victim_total_p95_ms": victim["total_p95_ms"],
        "victim_errors": victim["errors"],
        "healthy_committed": well["committed"],
        # Banding the healthy service's acquisition latency gates on noise: it is
        # tens of microseconds, so a 3us run-to-run drift leaves any sane band and
        # reports incident drift that did not happen. What matters is only that the
        # healthy service is not contending for connections at all.
        "exact_healthy_acquire_negligible": well["acquire_p95_ms"] < 1.0,
    }


def derive_bands(shapes: list[dict], tolerance: float) -> dict:
    """Build an invariance spec from already-extracted reference shapes.

    Args:
        shapes: Incident shapes from a qualified reference batch.
        tolerance: Fractional widening applied to the observed range.

    Returns:
        Spec with ``exact`` fields and tolerance ``banded`` fields.

    Raises:
        ValueError: If an ``exact_`` field is not constant across the batch.
    """
    spec: dict = {"trials": len(shapes), "tolerance": tolerance, "exact": {}, "banded": {}}
    for field in shapes[0]:
        values = [s[field] for s in shapes]
        if field.startswith("exact_"):
            unique = set(values)
            if len(unique) != 1:
                raise ValueError(f"{field} is not constant across the reference batch: {unique}")
            spec["exact"][field] = values[0]
        else:
            # The band must span what the reference batch actually did, then widen
            # by the tolerance. Deriving it from the median alone produces a spec
            # that rejects its own reference batch whenever the observed spread
            # exceeds the tolerance, which is silent and deeply confusing later.
            low, high = min(values), max(values)
            spec["banded"][field] = {
                "median": statistics.median(values),
                "observed_min": low,
                "observed_max": high,
                "low": low * (1 - tolerance),
                "high": high * (1 + tolerance),
            }
    return spec


def check_shape(shape: dict, spec: dict) -> list[dict]:
    """Return one violation record per shape field that leaves the spec.

    Args:
        shape: Incident shape extracted from one trial.
        spec: Spec produced by :func:`derive_bands`.

    Returns:
        Violation records, empty when the shape matches the spec.
    """
    violations = []
    for field, expected in spec["exact"].items():
        if shape[field] != expected:
            violations.append({"field": field, "expected": expected, "observed": shape[field]})
    for field, band in spec["banded"].items():
        if not band["low"] <= shape[field] <= band["high"]:
            violations.append(
                {
                    "field": field,
                    "expected": f"[{band['low']:.4g}, {band['high']:.4g}]",
                    "observed": shape[field],
                }
            )
    return violations


def derive(directories: list[pathlib.Path], tolerance: float) -> dict:
    """Build an invariance spec from a reference batch's trial directories."""
    return derive_bands([extract_shape(first_evidence_payload(d)) for d in directories], tolerance)


def check(directories: list[pathlib.Path], spec: dict) -> list[dict]:
    """Check each trial directory against the spec, tagging violations by trial."""
    violations = []
    for directory in directories:
        try:
            shape = extract_shape(first_evidence_payload(directory))
        except ValueError as exc:
            violations.append({"trial": directory.name, "field": "shape", "reason": str(exc)})
            continue
        violations.extend({"trial": directory.name, **v} for v in check_shape(shape, spec))
    return violations


def main(argv: list[str] | None = None) -> int:
    """Derive or check an incident-invariance spec for a comparison batch."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("derive", "check"))
    parser.add_argument("--trials", nargs="+", required=True, type=pathlib.Path)
    parser.add_argument("--spec", required=True, type=pathlib.Path)
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    args = parser.parse_args(argv)

    if args.mode == "derive":
        spec = derive(args.trials, args.tolerance)
        args.spec.write_text(json.dumps(spec, indent=1))
        print(json.dumps(spec, indent=1))
        return 0

    violations = check(args.trials, json.loads(args.spec.read_text()))
    if violations:
        print(f"INCIDENT DRIFTED: {len(violations)} violation(s)", file=sys.stderr)
        print(json.dumps(violations, indent=1), file=sys.stderr)
        print("Grades from this batch are not comparable to the reference.", file=sys.stderr)
        return 1
    print(f"incident invariant across {len(args.trials)} trials")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
