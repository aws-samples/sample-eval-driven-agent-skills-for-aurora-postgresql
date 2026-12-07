"""Python locks pin stable releases only, with one named family of pre-release-tagged packages.

OpenTelemetry Python publishes its contrib packages (instrumentations, ``opentelemetry-distro``,
``opentelemetry-semantic-conventions``) only as ``0.NNbN`` versions, released in lockstep with the
stable API: ``opentelemetry-api`` ``1.M.P`` pairs with contrib ``0.(M+21)bP``. The maintainer's
version rules allow such a family only at the version its stable parent pins, never ahead of it,
so every contrib pin in a lock must be the exact pair of that lock's ``opentelemetry-api``. Any
other pre-release in a lock fails here.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LOCKS = (
    "agents/agentcore-runtime/requirements.txt",
    "agents/agentcore-diagnostics/requirements.txt",
    "constraints-reinvent-2026.txt",
    "requirements-workshop.txt",
    "deploy/own-account/requirements.txt",
)
PIN = re.compile(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([^\s\\;]+)", re.M)
PRE_RELEASE = re.compile(r"\d(a|b|rc|\.dev)\d+")
CONTRIB_FAMILY = "opentelemetry-"
PATCHED_OPENTELEMETRY_API = (1, 45, 2)


def pins(text: str) -> dict[str, str]:
    return {name.lower(): version for name, version in PIN.findall(text)}


def stray_pre_releases(text: str) -> list[str]:
    """Pre-release pins that are not the OpenTelemetry contrib pair of the lock's stable API."""
    locked = pins(text)
    api = locked.get("opentelemetry-api")
    pair = None
    if api and (match := re.fullmatch(r"1\.(\d+)\.(\d+)", api)):
        pair = f"0.{int(match.group(1)) + 21}b{match.group(2)}"
    return [
        f"{name}=={version}"
        for name, version in sorted(locked.items())
        if PRE_RELEASE.search(version) and not (name.startswith(CONTRIB_FAMILY) and version == pair)
    ]


@pytest.mark.parametrize("lock", LOCKS)
def test_each_lock_pins_only_stable_releases_or_the_contrib_pair(lock: str) -> None:
    stray = stray_pre_releases((ROOT / lock).read_text())
    assert not stray, f"{lock}: pre-releases outside the named OpenTelemetry family: {stray}"


def below_patched_api(text: str) -> str | None:
    """The locked ``opentelemetry-api`` when it predates the GHSA-mf5v-w3w3-f6cg fix (1.45.2)."""
    api = pins(text).get("opentelemetry-api")
    if api is None:
        return None
    version = tuple(int(part) for part in api.split("."))
    return api if version < PATCHED_OPENTELEMETRY_API else None


@pytest.mark.parametrize("lock", LOCKS)
def test_each_lock_holds_an_opentelemetry_api_that_fixes_the_traceparent_advisory(
    lock: str,
) -> None:
    assert below_patched_api((ROOT / lock).read_text()) is None, (
        f"{lock}: opentelemetry-api predates 1.45.2 (GHSA-mf5v-w3w3-f6cg)"
    )


def test_the_api_floor_rejects_1_45_1_and_accepts_1_45_2() -> None:
    assert below_patched_api("opentelemetry-api==1.45.1 \\\n") == "1.45.1"
    assert below_patched_api("opentelemetry-api==1.44.0\n") == "1.44.0"
    assert below_patched_api("opentelemetry-api==1.45.2\n") is None
    assert below_patched_api("opentelemetry-api==1.46.0\n") is None
    assert below_patched_api("boto3==1.43.67\n") is None


def test_the_check_catches_a_contrib_pin_ahead_of_its_api_and_any_other_pre_release() -> None:
    lock = "opentelemetry-api==1.45.1\nopentelemetry-instrumentation==0.66b1\n"
    assert stray_pre_releases(lock) == []
    assert stray_pre_releases(lock.replace("0.66b1", "0.67b0")) == [
        "opentelemetry-instrumentation==0.67b0"
    ]
    assert stray_pre_releases(lock + "boto3==1.44.0rc1\n") == ["boto3==1.44.0rc1"]
    assert stray_pre_releases("opentelemetry-instrumentation==0.66b1\n") == [
        "opentelemetry-instrumentation==0.66b1"
    ]
