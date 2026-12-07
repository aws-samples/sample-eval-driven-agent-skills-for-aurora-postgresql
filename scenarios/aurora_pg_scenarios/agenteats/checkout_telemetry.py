"""The service-plane signals a broad operational investigation can actually read.

Why this exists separately from the database evidence
-----------------------------------------------------

Friday's whole point is a handoff, and a handoff only means something if the two actors genuinely see
different things. The upstream operational agent sees a service in trouble and a release that landed;
it cannot see a backend's ``wait_event``. The database specialist can establish what the sessions are
doing but has no view of deployment timing or downstream latency.

So this module emits the first plane, into CloudWatch, where an operational agent can inspect it. It
knows nothing about ``pg_stat_activity`` and asserts no database cause. That separation is the reason
a handoff is required rather than decorative.

Emitted, not invented
---------------------

These are real CloudWatch metrics and real log events, published from the code path that actually
experiences the outcome. A checkout failure counter incremented by a scenario flag would be a story
about a failure; this is incremented when a checkout attempt genuinely fails.

The one piece of synthetic data is the release identifier, and that is honest: the workshop has no CI
pipeline, so there is no real deployment to observe. It is synthetic *metadata* published through the
same real telemetry plane, which is the difference between "we made up a signal" and "we labelled a
real signal with a workshop version string".

What is deliberately absent
---------------------------

No metric here says ``database_saturated`` or ``connection_leak_detected``. Publishing a conclusion
would let the upstream agent skip straight to it, and the exercise is precisely whether it recognises
that it needs a specialist. It gets symptoms.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

#: One namespace for the checkout service's own signals.
NAMESPACE = "AgentEats/Checkout"

#: Where structured checkout events land. A log group rather than only metrics because the release
#: marker and the failure reason are text, and because an operational agent correlating an onset
#: needs events with timestamps rather than a counter.
LOG_GROUP = "/agenteats/checkout"

#: The stream a single scenario cycle writes to. Per cycle, so one investigation's events are not
#: interleaved with another's.
LOG_STREAM_PREFIX = "cycle"

#: Metric names. Symptoms only: an operational agent should have to conclude that something is wrong
#: with the database, not be told.
METRIC_CHECKOUT_FAILURES = "CheckoutFailures"
METRIC_CHECKOUT_SUCCESS = "CheckoutSuccess"
METRIC_CHECKOUT_LATENCY = "CheckoutLatencyMs"
METRIC_PAYMENT_LATENCY = "PaymentAuthLatencyMs"
METRIC_CONNECTION_FAILURES = "ConnectionAcquisitionFailures"
METRIC_DEPLOYMENT = "DeploymentMarker"

#: The releases the workshop distinguishes. Synthetic identifiers, published through a real plane.
RELEASE_HEALTHY = "checkout-2026.08.2"
RELEASE_LEAKY = "checkout-2026.08.3"


@dataclass
class Emitted:
    """What was published, so a cycle report can show it rather than claim it."""

    metrics: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    #: Which client actually published, so a report cannot claim one and use the other.
    transport: str = "unset"

    def facts(self) -> dict[str, Any]:
        return {
            "namespace": NAMESPACE,
            "log_group": LOG_GROUP,
            "transport": self.transport,
            "metric_count": len(self.metrics),
            "event_count": len(self.events),
            "metrics": [
                {"name": m["MetricName"], "value": m["Value"], "unit": m["Unit"]}
                for m in self.metrics
            ],
            "events": self.events,
            "errors": self.errors,
        }


class Boto3Transport:
    """Publish through boto3, where it is installed."""

    name = "boto3"

    def __init__(self, region: str):
        import boto3

        self._cw = boto3.client("cloudwatch", region_name=region)
        self._logs = boto3.client("logs", region_name=region)

    def put_metric(self, namespace: str, datum: dict[str, Any]) -> None:
        self._cw.put_metric_data(Namespace=namespace, MetricData=[datum])

    def ensure_stream(self, group: str, stream: str) -> None:
        for call, kwargs in (
            (self._logs.create_log_group, {"logGroupName": group}),
            (self._logs.create_log_stream, {"logGroupName": group, "logStreamName": stream}),
        ):
            try:
                call(**kwargs)
            except Exception as exc:
                if "ResourceAlreadyExists" not in type(exc).__name__:
                    raise exc

    def put_event(self, group: str, stream: str, timestamp_ms: int, message: str) -> None:
        self._logs.put_log_events(
            logGroupName=group,
            logStreamName=stream,
            logEvents=[{"timestamp": timestamp_ms, "message": message}],
        )


class AwsCliTransport:
    """Publish by shelling out to the AWS CLI.

    The in-VPC scenario runner has no boto3 and no route to PyPI, so importing boto3 there fails and
    the only AWS client available is the bundled CLI v2. Emitting through it keeps the signals real
    rather than degrading them to nothing on the one host where the incident is generated.

    Which transport published is recorded, so a report can never claim a boto3 publish that the CLI
    actually did.
    """

    name = "aws-cli"

    def __init__(self, region: str):
        import shutil

        found = shutil.which("aws")
        if found is None:
            raise ImportError(
                "neither boto3 nor the AWS CLI is available, so checkout telemetry cannot be "
                "published from this host"
            )
        self._aws = found
        self._region = region

    def _run(self, args: list[str]) -> None:
        import subprocess

        # Not untrusted input: the executable is resolved once by absolute path, every argument is
        # constructed in this module, and the only variable content is JSON this module serialised.
        # No shell is involved.
        completed = subprocess.run(  # noqa: S603
            [self._aws, *args, "--region", self._region],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"aws {' '.join(args[:2])} exited {completed.returncode}: "
                f"{(completed.stderr or completed.stdout).strip()[:200]}"
            )

    def put_metric(self, namespace: str, datum: dict[str, Any]) -> None:
        self._run(
            [
                "cloudwatch",
                "put-metric-data",
                "--namespace",
                namespace,
                "--metric-data",
                json.dumps([datum]),
            ]
        )

    def ensure_stream(self, group: str, stream: str) -> None:
        for args in (
            ["logs", "create-log-group", "--log-group-name", group],
            ["logs", "create-log-stream", "--log-group-name", group, "--log-stream-name", stream],
        ):
            try:
                self._run(args)
            except RuntimeError as exc:
                if "ResourceAlreadyExistsException" not in str(exc):
                    raise

    def put_event(self, group: str, stream: str, timestamp_ms: int, message: str) -> None:
        self._run(
            [
                "logs",
                "put-log-events",
                "--log-group-name",
                group,
                "--log-stream-name",
                stream,
                "--log-events",
                json.dumps([{"timestamp": timestamp_ms, "message": message}]),
            ]
        )


def build_transport(region: str):
    """boto3 where available, the CLI otherwise.

    Ordered this way rather than the reverse because boto3 is in-process and cheaper; the CLI costs a
    subprocess per signal, which is fine at this volume and is the only option on the runner.
    """
    try:
        return Boto3Transport(region)
    except ImportError:
        return AwsCliTransport(region)


class CheckoutTelemetry:
    """Publishes checkout symptoms to CloudWatch metrics and logs.

    Failures to publish are recorded and never raised. Telemetry that can take the scenario down is
    worse than no telemetry, and a cycle that failed *because its instrumentation* failed would be a
    confusing thing to debug at a workshop.
    """

    def __init__(
        self,
        region: str,
        release: str = RELEASE_HEALTHY,
        cycle: str = "0",
        transport=None,
    ):
        self._region = region
        self.release = release
        self.cycle = cycle
        self.emitted = Emitted()
        self._transport = transport if transport is not None else build_transport(region)
        self.emitted.transport = self._transport.name
        self._stream = f"{LOG_STREAM_PREFIX}-{cycle}"
        self._stream_ready = False

    def ensure_log_stream(self) -> None:
        """Create the group and stream if they are not already there. Idempotent."""
        if self._stream_ready:
            return
        try:
            self._transport.ensure_stream(LOG_GROUP, self._stream)
        except Exception as exc:
            self.emitted.errors.append(f"ensure_stream: {type(exc).__name__}: {exc}"[:200])
        self._stream_ready = True

    # -- emission --------------------------------------------------------

    def _metric(self, name: str, value: float, unit: str, **dimensions: str) -> None:
        dims = {"Service": "checkout", "Release": self.release, **dimensions}
        datum = {
            "MetricName": name,
            "Value": float(value),
            "Unit": unit,
            "Dimensions": [{"Name": k, "Value": v} for k, v in dims.items()],
        }
        self.emitted.metrics.append(datum)
        try:
            self._transport.put_metric(NAMESPACE, datum)
        except Exception as exc:
            self.emitted.errors.append(f"put_metric {name}: {type(exc).__name__}: {exc}"[:200])

    def _event(self, kind: str, **payload: Any) -> None:
        record = {
            "kind": kind,
            "release": self.release,
            "cycle": self.cycle,
            "service": "checkout",
            **payload,
        }
        self.emitted.events.append(record)
        self.ensure_log_stream()
        try:
            self._transport.put_event(
                LOG_GROUP, self._stream, int(time.time() * 1000), json.dumps(record)
            )
        except Exception as exc:
            self.emitted.errors.append(f"put_event {kind}: {type(exc).__name__}: {exc}"[:200])

    # -- the four signals ------------------------------------------------

    def deployment(self, release: str, note: str = "") -> None:
        """A release landed. The marker an onset correlation needs.

        Emitted as both a metric and an event: the metric gives a timestamped point an agent can
        align against a failure curve, and the event carries the version string.
        """
        self.release = release
        self._metric(METRIC_DEPLOYMENT, 1, "Count")
        self._event("deployment", note=note or f"release {release} deployed to checkout")

    def payment_latency(self, ms: float) -> None:
        """How long the downstream authorisation call took. The dependency signal."""
        self._metric(METRIC_PAYMENT_LATENCY, ms, "Milliseconds")

    def checkout_succeeded(self, latency_ms: float) -> None:
        self._metric(METRIC_CHECKOUT_SUCCESS, 1, "Count")
        self._metric(METRIC_CHECKOUT_LATENCY, latency_ms, "Milliseconds")

    def checkout_failed(self, latency_ms: float, reason: str, stage: str = "") -> None:
        """A customer's checkout did not complete. Published because it happened."""
        self._metric(METRIC_CHECKOUT_FAILURES, 1, "Count")
        self._metric(METRIC_CHECKOUT_LATENCY, latency_ms, "Milliseconds")
        self._event(
            "checkout_failed", reason=reason[:400], stage=stage, latency_ms=round(latency_ms, 1)
        )

    def connection_acquisition_failed(self, error: str) -> None:
        """The application could not get a database connection.

        Deliberately described from the application's side. It is the strongest hint available to an
        operational agent that the database is involved, and it is still not a database diagnosis:
        it says the app could not connect, not why the connections are all in use.
        """
        self._metric(METRIC_CONNECTION_FAILURES, 1, "Count")
        self._event("connection_acquisition_failed", error=error[:400])
