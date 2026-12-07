"""Experiment scripts refuse any target the operator did not name exactly."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/managed-evaluation"))
import guards  # noqa: E402


def test_the_region_must_be_the_stacks():
    guards.require_region("us-east-1")
    with pytest.raises(guards.TargetMismatch, match=r"source \.env"):
        guards.require_region("us-west-2")
    with pytest.raises(guards.TargetMismatch):
        guards.require_region(None)


def test_the_account_must_be_named_and_must_match():
    guards.require_account("123456789012", "123456789012")
    with pytest.raises(guards.TargetMismatch, match="12-digit"):
        guards.require_account("", "123456789012")
    with pytest.raises(guards.TargetMismatch, match="not the expected"):
        guards.require_account("123456789012", "210987654321")


def test_an_expected_value_is_required_and_must_match():
    guards.require_equal("MEE_GATEWAY_URL", "https://g/mcp", "https://g/mcp")
    with pytest.raises(guards.TargetMismatch, match="explicit target confirmation"):
        guards.require_equal("MEE_GATEWAY_URL", "", "https://g/mcp")
    with pytest.raises(guards.TargetMismatch, match="not the expected"):
        guards.require_equal("MEE_GATEWAY_URL", "https://g/mcp", "https://other/mcp")


@pytest.mark.parametrize(
    "name", ["dat432-mee-runtime", "agenteats_mee", "agenteats_mee_runtime", "mee_echo"]
)
def test_experiment_names_are_accepted(name):
    guards.require_experiment_name(name)


@pytest.mark.parametrize(
    "name",
    ["dat432-m-rehearsal", "ae_e1234", "agenteats_live_dba", "mee-echo", "", "agenteats_meeting"],
)
def test_every_other_name_is_refused(name):
    with pytest.raises(guards.TargetMismatch):
        guards.require_experiment_name(name)


def test_the_protected_runtime_is_refused_and_must_be_named():
    guards.require_not_protected("runtime/agenteats_mee-abc", "ae_e1234")
    with pytest.raises(guards.TargetMismatch, match="protected"):
        guards.require_not_protected("runtime/ae_e1234", "ae_e1234")
    with pytest.raises(guards.TargetMismatch, match="PROTECTED_RUNTIME_ID"):
        guards.require_not_protected("runtime/agenteats_mee-abc", "")


@pytest.mark.parametrize("protected", ["", "   ", "ae_e12", "  ae_e12  "])
def test_a_blank_or_short_protected_id_is_refused(protected):
    with pytest.raises(guards.TargetMismatch, match="PROTECTED_RUNTIME_ID"):
        guards.require_not_protected("runtime/agenteats_mee-abc", protected)


def test_the_protected_id_is_stripped_before_matching():
    with pytest.raises(guards.TargetMismatch, match="protected"):
        guards.require_not_protected("runtime/ae_e1234567", " ae_e1234567\n")


def test_require_no_halt_passes_when_no_halt_file_exists(tmp_path):
    guards.require_no_halt(tmp_path)
    guards.require_no_halt(tmp_path / "missing-dir")


def test_require_no_halt_refuses_with_the_recorded_reason(tmp_path):
    halt = tmp_path / guards.HALT_NAME
    halt.write_text(
        '{"reason": "message content in shared log groups: baseline/spans: body.role",'
        ' "request_id": "req-1", "written_at": "2026-10-03T00:00:00+00:00"}'
    )
    with pytest.raises(guards.TargetMismatch, match=r"baseline/spans: body\.role") as caught:
        guards.require_no_halt(tmp_path)
    assert "quarantine" in str(caught.value)
    assert guards.HALT_NAME == "HALT"


@pytest.mark.parametrize("text", ["", "not json", "[]", '{"reason": ""}', '{"reason": 5}'])
def test_require_no_halt_refuses_an_unreadable_halt_file_too(tmp_path, text):
    (tmp_path / guards.HALT_NAME).write_text(text)
    with pytest.raises(guards.TargetMismatch, match="HALT"):
        guards.require_no_halt(tmp_path)
