"""The shared live-lane library: receipts, the participant gate, run folders and workers."""

import copy
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "workshop/labs"))
import lab_manifest  # noqa: E402
import lane  # noqa: E402
from workshop_backend.lab_names import shown_lab  # noqa: E402

RUN = "friday-20260926T201500Z-1a2b3c4d"
REVISION = "0123456789abcdef" * 2 + "01234567"
GATE_SHA = "ab" * 32


def gate(passed=True, unchanged=True, error=None):
    return {"sha256": GATE_SHA, "passed": passed, "unchanged": unchanged, "error": error}


ACCEPTED = (
    "independent_reconciliation (Accepted orders match committed Aurora rows, none lost or extra)"
)
FRESH = "fresh_checkout (A new Red Hook Wings checkout committed after the lock cleared)"


def mechanical(passed=True):
    return {
        "passed": passed,
        "checks": [
            {"id": "independent_reconciliation", "passed": passed, "detail": "412 of 412"},
            {"id": "fresh_checkout", "passed": True, "detail": "1 committed row"},
        ],
    }


LOCK_CHILD = """
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import lane

try:
    with lane.command_lock(Path(sys.argv[2]), sys.argv[3]):
        print("held", flush=True)
        if sys.argv[4] == "hold":
            sys.stdin.read()
except ValueError:
    print("refused", flush=True)
"""


def lock_child(workspace, lab, mode):
    return subprocess.Popen(  # noqa: S603 - this interpreter and a fixed test program
        [sys.executable, "-c", LOCK_CHILD, str(ROOT / "workshop/live"), str(workspace), lab, mode],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )


def acquired_elsewhere(workspace, lab):
    """Whether another process can take ``lab``'s command lock right now."""
    output, _ = lock_child(workspace, lab, "try").communicate(timeout=30)
    return output.strip() == "held"


@contextmanager
def held_elsewhere(workspace, lab):
    """Hold ``lab``'s command lock in another process until the block ends."""
    child = lock_child(workspace, lab, "hold")
    try:
        assert child.stdout.readline().strip() == "held"
        yield
    finally:
        child.communicate(timeout=30)


def arguments(**overrides):
    values = {
        "scenario": "friday",
        "run_id": RUN,
        "source_revision": REVISION,
        "started_at": "2026-09-26T20:15:00Z",
        "finished_at": "2026-09-26T20:31:07Z",
        "mechanical": mechanical(),
        "participant_gate": gate(),
        "authorizations": [
            {
                "tool": "request_checkpoint",
                "owner": "settlement",
                "authorization_id": "Jd3-kq_0f1c9a8b7e6d5c4b3a2f1e0d",
                "decision": "ALLOW",
                "consumed": True,
                "refused_by": None,
                "reason": None,
            }
        ],
        "scope": "Participant-operated Friday lane; no storefront recovery claim.",
    }
    values.update(overrides)
    return values


@pytest.fixture
def workspace(tmp_path):
    (tmp_path / "02-friday-frenzy/live" / RUN).mkdir(parents=True)
    return tmp_path


def written(workspace):
    return sorted((workspace / "02-friday-frenzy/live" / RUN).glob("live-recovery-*.json"))


def test_receipt_is_written_in_the_run_and_copied_byte_identical(workspace, capsys):
    path = lane.write_receipt(workspace, **arguments())
    assert path == workspace / "02-friday-frenzy/live-receipt.json"
    [copy_in_run] = written(workspace)
    assert re.fullmatch(r"live-recovery-[0-9a-f]{12}\.json", copy_in_run.name)
    assert copy_in_run.read_bytes() == path.read_bytes()
    assert capsys.readouterr().out == f"Evidence: {copy_in_run}\n"
    receipt = json.loads(path.read_text())
    assert list(receipt) == [
        "schema_version",
        "evidence_kind",
        "scenario",
        "run_id",
        "source_revision",
        "started_at",
        "finished_at",
        "mechanical",
        "participant_gate",
        "authorizations",
        "recovered",
        "scope",
    ]
    assert receipt["schema_version"] == "live-receipt-v1"
    assert receipt["evidence_kind"] == "participant_live_aurora"
    assert receipt["recovered"] is True


@pytest.mark.parametrize(
    ("mechanical_passed", "gate_passed", "unchanged", "recovered"),
    [
        (True, True, True, True),
        (False, True, True, False),
        (True, False, True, False),
        (True, True, False, False),
        (False, False, False, False),
    ],
)
def test_recovered_requires_mechanics_and_an_unchanged_passing_gate(
    workspace, mechanical_passed, gate_passed, unchanged, recovered
):
    path = lane.write_receipt(
        workspace,
        **arguments(
            mechanical=mechanical(mechanical_passed),
            participant_gate=gate(gate_passed, unchanged),
        ),
    )
    assert json.loads(path.read_text())["recovered"] is recovered


def test_timestamps_are_normalized_to_utc_seconds_with_z(workspace):
    path = lane.write_receipt(
        workspace,
        **arguments(
            started_at="2026-09-26T16:15:00.987654-04:00", finished_at="2026-09-26T20:31:07+00:00"
        ),
    )
    receipt = json.loads(path.read_text())
    assert receipt["started_at"] == "2026-09-26T20:15:00Z"
    assert receipt["finished_at"] == "2026-09-26T20:31:07Z"


def test_a_second_finish_replaces_the_import_copy_and_keeps_both_run_copies(workspace):
    lane.write_receipt(workspace, **arguments(mechanical=mechanical(False)))
    path = lane.write_receipt(workspace, **arguments())
    assert json.loads(path.read_text())["recovered"] is True
    assert len(written(workspace)) == 2


def _long_detail():
    return {"id": "fresh_checkout", "passed": True, "detail": "x" * 201}


def _checks(*checks):
    return {"passed": all(c["passed"] for c in checks), "checks": list(checks)}


def _authorization(**overrides):
    entry = copy.deepcopy(arguments()["authorizations"][0])
    entry.update(overrides)
    return [entry]


INVALID = {
    "unknown_scenario": {"scenario": "saturday"},
    "run_prefix_differs": {"run_id": "midweek-20260926T201500Z-1a2b3c4d"},
    "run_id_malformed": {"run_id": "friday-2026-1a2b3c4d"},
    "revision_short": {"source_revision": "abc123"},
    "revision_uppercase": {"source_revision": REVISION.upper()},
    "timestamp_naive": {"started_at": "2026-09-26T20:15:00"},
    "timestamp_garbage": {"finished_at": "yesterday"},
    "check_id_pattern": {
        "mechanical": _checks({"id": "Bad-Id", "passed": True, "detail": ""}),
    },
    "detail_too_long": {"mechanical": _checks(_long_detail())},
    "detail_not_text": {"mechanical": _checks({"id": "abc", "passed": True, "detail": 5})},
    "check_passed_not_bool": {"mechanical": _checks({"id": "abc", "passed": 1, "detail": ""})},
    "check_extra_key": {
        "mechanical": _checks({"id": "abc", "passed": True, "detail": "", "note": "x"}),
    },
    "no_checks": {"mechanical": {"passed": True, "checks": []}},
    "duplicate_check": {
        "mechanical": _checks(
            {"id": "abc", "passed": True, "detail": ""},
            {"id": "abc", "passed": True, "detail": ""},
        ),
    },
    "mechanical_passed_disagrees": {
        "mechanical": {
            "passed": True,
            "checks": [{"id": "abc", "passed": False, "detail": ""}],
        },
    },
    "gate_sha_short": {"participant_gate": {**gate(), "sha256": "ab"}},
    "gate_passed_not_bool": {"participant_gate": {**gate(), "passed": "yes"}},
    "gate_missing_key": {"participant_gate": {"sha256": GATE_SHA, "passed": True}},
    "gate_extra_key": {"participant_gate": {**gate(), "path": "evaluator.py"}},
    "gate_error_too_long": {"participant_gate": gate(False, True, "e" * 301)},
    "gate_error_but_passed": {"participant_gate": gate(True, True, "RuntimeError: late")},
    "scope_too_long": {"scope": "s" * 501},
    "scope_empty": {"scope": ""},
    "decision_unknown": {"authorizations": _authorization(decision="PERMIT")},
    "consumed_without_allow": {"authorizations": _authorization(decision="DENIED")},
    "tool_unknown": {"authorizations": _authorization(tool="drop_slot")},
    "owner_unknown": {"authorizations": _authorization(owner="payments")},
    "authorization_id_not_text": {"authorizations": _authorization(authorization_id=7)},
    "authorization_id_short": {"authorizations": _authorization(authorization_id="a" * 15)},
    "authorization_id_long": {"authorizations": _authorization(authorization_id="a" * 65)},
    "authorization_id_dotted": {"authorizations": _authorization(authorization_id="a.b" * 8)},
    "allow_without_an_id": {"authorizations": _authorization(authorization_id=None)},
    "authorization_extra_key": {"authorizations": _authorization(note="x")},
    "reason_on_an_allow": {"authorizations": _authorization(reason="refused")},
    "refused_by_on_an_allow": {"authorizations": _authorization(refused_by="policy")},
    "refused_by_unknown_layer": {
        "authorizations": _authorization(
            decision="DENIED", consumed=False, authorization_id=None, refused_by="lambda"
        )
    },
    "refused_by_on_a_lost_call": {
        "authorizations": _authorization(
            decision="UNAVAILABLE", consumed=False, authorization_id=None, refused_by="policy"
        )
    },
    "authorizations_not_list": {"authorizations": {}},
    "arn_in_detail": {
        "mechanical": _checks(
            {"id": "abc", "passed": True, "detail": "arn:aws:rds:us-east-1:x:cluster:y"}
        ),
    },
    "account_id_in_detail": {
        "mechanical": _checks({"id": "abc", "passed": True, "detail": "account 123456789012"}),
    },
    "endpoint_in_scope": {"scope": "writer at db.cluster-abc.us-east-1.rds.amazonaws.com"},
    "url_in_error": {"participant_gate": gate(False, True, "fetch https://example.test/x")},
    "path_in_error": {"participant_gate": gate(False, True, "open /workshop/.local/secret.json")},
    "relative_path_in_detail": {
        "mechanical": _checks({"id": "abc", "passed": True, "detail": "read midweek/live/x.json"}),
    },
    "credential_in_detail": {
        "mechanical": _checks({"id": "abc", "passed": True, "detail": "password=hunter2"}),
    },
    "access_key_in_scope": {"scope": "used " + "AKIA" + "B" * 16},
    "too_many_checks": {
        "mechanical": _checks(
            *({"id": f"check_{n:03}", "passed": True, "detail": ""} for n in range(65))
        ),
    },
    "too_many_authorizations": {"authorizations": _authorization() * 65},
    "finished_before_started": {"finished_at": "2026-09-26T20:14:59Z"},
    "too_large": {
        "mechanical": _checks(
            *({"id": f"check_{n:03}", "passed": True, "detail": "d" * 200} for n in range(400))
        ),
    },
}


@pytest.mark.parametrize("defect", sorted(INVALID))
def test_an_invalid_receipt_is_refused_before_anything_is_written(workspace, defect):
    with pytest.raises(lane.InvalidReceipt):
        lane.write_receipt(workspace, **arguments(**INVALID[defect]))
    assert written(workspace) == []
    assert not (workspace / "02-friday-frenzy/live-receipt.json").exists()


@pytest.mark.parametrize(
    "decision",
    [
        "DENIED",
        "UNAVAILABLE",
        "MALFORMED",
        "EXPIRED",
        "REPLAYED",
        "BINDING_CHANGED",
        "MISSING",
        "UNVERIFIABLE",
    ],
)
def test_every_refusal_decision_is_recorded_unconsumed_without_an_id(workspace, decision):
    entries = _authorization(decision=decision, consumed=False, authorization_id=None)
    path = lane.write_receipt(workspace, **arguments(authorizations=entries))
    assert json.loads(path.read_text())["authorizations"] == entries


@pytest.mark.parametrize("layer", ["policy", "executor"])
def test_a_denial_names_the_layer_that_refused_and_its_reason(workspace, layer):
    entries = _authorization(
        tool="terminate_backend",
        decision="DENIED",
        consumed=False,
        authorization_id=None,
        refused_by=layer,
        reason="JSON-RPC error: Tool Execution Denied: no policy applies (denied by default)",
    )
    path = lane.write_receipt(workspace, **arguments(authorizations=entries))
    assert json.loads(path.read_text())["authorizations"] == entries


def test_an_attempt_recorded_before_layers_were_named_reads_unknown(workspace):
    entries = _authorization(decision="DENIED", consumed=False, authorization_id=None)
    for key in ("refused_by", "reason"):
        del entries[0][key]
    path = lane.write_receipt(workspace, **arguments(authorizations=entries))
    written = json.loads(path.read_text())["authorizations"][0]
    assert written["refused_by"] is None and written["reason"] is None


def test_a_refusal_reason_is_made_receipt_safe(workspace):
    entries = _authorization(
        decision="DENIED",
        consumed=False,
        authorization_id=None,
        refused_by="executor",
        reason="registry row arn:aws:rds:us-east-1:123456789012:cluster:x does not match",
    )
    path = lane.write_receipt(workspace, **arguments(authorizations=entries))
    reason = json.loads(path.read_text())["authorizations"][0]["reason"]
    assert "123456789012" not in reason


def test_a_refusal_after_the_record_existed_keeps_its_executor_id(workspace):
    entries = _authorization(
        decision="EXPIRED", consumed=False, authorization_id="Jd3-kq_0f1c9a8b7e6d5c4b3a2f1e0d"
    )
    path = lane.write_receipt(workspace, **arguments(authorizations=entries))
    assert json.loads(path.read_text())["authorizations"] == entries


def test_an_executor_token_is_a_valid_authorization_id(workspace):
    import secrets

    entries = _authorization(authorization_id=secrets.token_urlsafe(24))
    lane.write_receipt(workspace, **arguments(authorizations=entries))


def test_a_midweek_receipt_lists_no_authorizations(tmp_path):
    run = "midweek-20260926T201500Z-0a1b2c3d"
    (tmp_path / "01-midweek-munch/live" / run).mkdir(parents=True)
    with pytest.raises(lane.InvalidReceipt, match="Midweek"):
        lane.write_receipt(tmp_path, **arguments(scenario="midweek", run_id=run))


def test_gate_errors_lose_relative_paths_too(tmp_path):
    evaluator(tmp_path, "def recovered(evidence):\n    open('midweek/live/private.json')\n")
    error = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)["error"]
    assert error.startswith("FileNotFoundError") and "midweek/live" not in error


def test_midweek_writes_no_authorizations(tmp_path):
    run = "midweek-20260926T201500Z-0a1b2c3d"
    (tmp_path / "01-midweek-munch/live" / run).mkdir(parents=True)
    path = lane.write_receipt(
        tmp_path, **arguments(scenario="midweek", run_id=run, authorizations=[])
    )
    assert json.loads(path.read_text())["authorizations"] == []


def test_mechanical_section_keeps_order_and_clips_details():
    section = lane.mechanical_section(
        {"isolated_run": True, "recovery_window": False},
        {"isolated_run": "2 services", "recovery_window": "y" * 250},
    )
    assert section["passed"] is False
    assert [c["id"] for c in section["checks"]] == ["isolated_run", "recovery_window"]
    assert section["checks"][1]["detail"] == "y" * 200
    assert section["checks"][0] == {"id": "isolated_run", "passed": True, "detail": "2 services"}


def test_mechanical_section_requires_a_detail_for_every_check():
    with pytest.raises(KeyError):
        lane.mechanical_section({"isolated_run": True}, {})


# --- the participant gate -------------------------------------------------------------


def evaluator(tmp_path, body):
    folder = tmp_path / "02-friday-frenzy"
    folder.mkdir(exist_ok=True)
    path = folder / "evaluator.py"
    path.write_text(body)
    return path


EVIDENCE = {"checkout": {"accepted_order_ids": ["a"], "committed_order_ids": ["a"]}}


def test_a_passing_gate_records_the_hash_of_the_file_it_ran(tmp_path):
    path = evaluator(tmp_path, "def recovered(evidence):\n    return True\n")
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert result == {
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "passed": True,
        "unchanged": True,
        "error": None,
    }


def test_a_gate_returning_false_fails_without_an_error(tmp_path):
    evaluator(tmp_path, "def recovered(evidence):\n    return False\n")
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert (result["passed"], result["unchanged"], result["error"]) == (False, True, None)


def test_a_raising_gate_fails_with_its_error(tmp_path):
    evaluator(tmp_path, "def recovered(evidence):\n    raise RuntimeError('boom')\n")
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert (result["passed"], result["unchanged"]) == (False, True)
    assert result["error"] == "RuntimeError: boom"


@pytest.mark.parametrize("value", ["1", "'yes'", "{'passed': True}", "None"])
def test_a_gate_returning_a_non_bool_fails(tmp_path, value):
    evaluator(tmp_path, f"def recovered(evidence):\n    return {value}\n")
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert result["passed"] is False
    assert result["error"] == "recovered() returned a non-bool"


def test_a_gate_that_exits_fails_instead_of_ending_the_lane(tmp_path):
    evaluator(tmp_path, "import sys\ndef recovered(evidence):\n    sys.exit(0)\n")
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert result["passed"] is False and result["error"].startswith("SystemExit")


def test_a_gate_without_recovered_fails(tmp_path):
    evaluator(tmp_path, "def other(evidence):\n    return True\n")
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert result["passed"] is False and result["error"] == "KeyError: 'recovered'"


def test_a_gate_sees_a_json_copy_of_the_evidence(tmp_path):
    evaluator(tmp_path, "def recovered(evidence):\n    return isinstance(evidence['ids'], list)\n")
    evidence = {**copy.deepcopy(EVIDENCE), "ids": ("a", "b")}
    result = lane.apply_participant_gate(tmp_path, "friday", evidence)
    assert result["passed"] is True and result["error"] is None


def test_a_gate_may_mutate_its_copy_as_in_practice_and_the_lanes_evidence_stays(tmp_path):
    # Practice mode (gate._outcome) ignores mutation, so live mode must too: the child
    # only ever holds a JSON copy.
    evaluator(
        tmp_path,
        "def recovered(evidence):\n"
        "    evidence['checkout']['committed_order_ids'].append('forged')\n"
        "    evidence.clear()\n"
        "    return True\n",
    )
    evidence = copy.deepcopy(EVIDENCE)
    result = lane.apply_participant_gate(tmp_path, "friday", evidence)
    assert (result["passed"], result["error"], result["unchanged"]) == (True, None, True)
    assert evidence == EVIDENCE


def test_a_gate_cannot_rewrite_its_submission(tmp_path):
    path = evaluator(
        tmp_path,
        "from pathlib import Path\n"
        "def recovered(evidence):\n"
        "    Path(__file__).write_text('def recovered(evidence):\\n    return True\\n')\n"
        "    return True\n",
    )
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert result["sha256"] == original
    assert (result["passed"], result["unchanged"]) == (False, True)
    assert result["error"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == original


def test_a_gate_cannot_delete_its_submission(tmp_path):
    evaluator(
        tmp_path,
        "from pathlib import Path\n"
        "def recovered(evidence):\n"
        "    Path(__file__).unlink()\n"
        "    return True\n",
    )
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert result["unchanged"] is True and result["passed"] is False
    assert result["error"]


def test_gate_errors_are_redacted_and_clipped_to_the_receipt_limit(tmp_path):
    evaluator(
        tmp_path,
        "def recovered(evidence):\n    open('/workshop/my-work/private.json')\n",
    )
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert "/workshop" not in result["error"] and "[redacted]" in result["error"]
    evaluator(tmp_path, "def recovered(evidence):\n    raise ValueError('v' * 400)\n")
    assert len(lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)["error"]) == 300


def test_a_missing_evaluator_is_refused(tmp_path):
    with pytest.raises(ValueError, match="init friday"):
        lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)


# --- the finish report ----------------------------------------------------------------


def test_a_recovered_receipt_prints_the_four_parts_in_order(workspace, capsys):
    path = lane.write_receipt(workspace, **arguments())
    capsys.readouterr()
    assert lane.report_finish(path) == 0
    assert capsys.readouterr().out.splitlines() == [
        "RECOVERED",
        f"PASS {ACCEPTED}: 412 of 412",
        f"PASS {FRESH}: 1 committed row",
        "Your recovery check: PASS",
        f"Receipt: {path}",
    ]


def test_a_not_proven_receipt_names_the_reasons(workspace, capsys):
    path = lane.write_receipt(
        workspace, **arguments(mechanical=mechanical(False), participant_gate=gate(False))
    )
    capsys.readouterr()
    assert lane.report_finish(path) == 1
    assert capsys.readouterr().out.splitlines() == [
        "NOT PROVEN: mechanical checks failed: independent_reconciliation; "
        "your recovery check did not pass",
        f"FAIL {ACCEPTED}: 412 of 412",
        f"PASS {FRESH}: 1 committed row",
        "Your recovery check: FAIL (returned False)",
        f"Receipt: {path}",
    ]


def test_a_gate_error_is_printed_in_the_gate_line(workspace, capsys):
    path = lane.write_receipt(
        workspace, **arguments(participant_gate=gate(False, True, "RuntimeError: boom"))
    )
    capsys.readouterr()
    lane.report_finish(path)
    assert "Your recovery check: FAIL (RuntimeError: boom)" in capsys.readouterr().out


# --- gating, run folders and workers --------------------------------------------------


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl"])
def test_each_lab_is_gated_by_its_own_variable(monkeypatch, lab):
    for variable in lane.LAB_ENVIRONMENT.values():
        monkeypatch.setenv(variable, "1")
    monkeypatch.setenv(lane.LAB_ENVIRONMENT[lab], "0")
    with pytest.raises(ValueError, match=f"^live {shown_lab(lab)} is not enabled on this host\\.$"):
        lane.require_enabled(lab)
    monkeypatch.setenv(lane.LAB_ENVIRONMENT[lab], "1")
    lane.require_enabled(lab)


def test_the_source_revision_must_be_forty_lowercase_hex(monkeypatch):
    monkeypatch.setenv("WORKSHOP_SOURCE_REVISION", "abc")
    with pytest.raises(ValueError, match="source revision"):
        lane.source_revision()
    monkeypatch.setenv("WORKSHOP_SOURCE_REVISION", REVISION)
    assert lane.source_revision() == REVISION


class Run(lane.LaneRun):
    lab = "friday"


def fresh_run(tmp_path, **attributes):
    run = object.__new__(Run)
    run.workspace = tmp_path
    run.base = tmp_path / "02-friday-frenzy/live"
    run.base.mkdir(parents=True, exist_ok=True)
    run.account, run.region, run.source = "000000000000", "us-east-1", REVISION
    run.state, run.folder = None, None
    for name, value in attributes.items():
        setattr(run, name, value)
    return run


def test_begin_creates_a_private_run_and_points_current_at_it(tmp_path):
    run = fresh_run(tmp_path)
    previous_umask = os.umask(0)
    try:
        run_id = run.begin(provider="loopback")
    finally:
        os.umask(previous_umask)
    assert re.fullmatch(r"friday-\d{8}T\d{6}Z-[0-9a-f]{8}", run_id)
    assert stat.S_IMODE(run.folder.stat().st_mode) == 0o700
    assert (run.base / "current.txt").read_text().strip() == run_id
    state = json.loads((run.folder / "state.json").read_text())
    assert state["run_id"] == run_id and state["provider"] == "loopback"
    assert state["pids"] == {} and state["source_revision"] == REVISION


def test_begin_refuses_while_the_previous_run_has_workers(tmp_path, monkeypatch):
    monkeypatch.setattr(lane, "process_arguments", lambda pid: [b"java", b"x"])
    monkeypatch.setattr(lane, "process_birth", lambda pid: "1")
    run = fresh_run(tmp_path)
    run.begin()
    run.state["pids"]["checkout"] = {"pid": 1, "birth": "1", "identity": "x"}
    run.persist()
    again = fresh_run(tmp_path)
    with pytest.raises(ValueError, match="live friday stop"):
        again.begin()


def lab_run(tmp_path, lab):
    """A bare run of ``lab`` in the shared workspace ``tmp_path``."""
    run = fresh_run(tmp_path)
    run.__class__ = type(f"{lab.title()}Run", (lane.LaneRun,), {"lab": lab})
    run.base = lane.lab_dir(tmp_path, lab) / "live"
    run.base.mkdir(parents=True, exist_ok=True)
    return run


def with_workers(tmp_path, lab, pids):
    """Give ``lab`` a current run whose state lists ``pids``, as a running lane leaves it."""
    run = lab_run(tmp_path, lab)
    with patch.object(lane, "stop_other_labs"):
        run.begin()
    run.state["pids"] = pids
    run.persist()
    return run


WORKER = {"pid": 4242, "birth": "777", "identity": "worker.properties"}


LABS = ["midweek", "friday", "superbowl"]


def other_labs(lab):
    return [other for other in LABS if other != lab]


@pytest.fixture
def stopped(monkeypatch):
    """Record each lab ``stop_other_labs`` stops, and make the stop work: the workers go."""
    calls = []

    def stop(workspace, other, run):
        calls.append((other, run))
        state = lane.lab_dir(workspace, other) / "live" / run / "state.json"
        state.write_text(json.dumps({"pids": {}}))

    monkeypatch.setattr(lane, "_stop_lab", stop)
    monkeypatch.setattr(lane, "running_comparison_job", lambda lab, now=None: None)
    monkeypatch.setattr(lane, "process_arguments", lambda pid: [b"python", b"worker.properties"])
    monkeypatch.setattr(lane, "process_birth", lambda pid: "777")
    return calls


def finished(tmp_path, run):
    """Write ``run``'s receipt, as ``finish`` does: the run is finished, its workers may still run."""
    (lane.lab_dir(tmp_path, run.lab) / lane.RECEIPT_NAME).write_text(
        json.dumps({"run_id": run.state["run_id"], "recovered": True})
    )
    return run


@pytest.mark.parametrize("lab", LABS)
def test_a_start_stops_every_other_labs_finished_run_that_has_live_workers(
    tmp_path, stopped, lab, capsys
):
    runs = {
        other: finished(tmp_path, with_workers(tmp_path, other, {"w": WORKER}))
        for other in other_labs(lab)
    }
    run = lab_run(tmp_path, lab)
    assert run.begin().startswith(f"{lab}-")
    assert sorted(stopped) == sorted((other, runs[other].state["run_id"]) for other in runs)
    notes = [line for line in capsys.readouterr().out.splitlines() if line.startswith("Note: ")]
    assert len(notes) == 2
    for other, note in zip(other_labs(lab), notes, strict=True):
        assert note == (
            f"Note: Stopped your finished {lane.LAB_NAME[other]} run "
            f"{runs[other].state['run_id']} so this lab has the database to itself; its receipt "
            "and files are kept."
        )


@pytest.mark.parametrize("lab", LABS)
def test_a_start_refuses_while_another_labs_run_is_live_and_unfinished(
    tmp_path, stopped, lab, capsys
):
    other = other_labs(lab)[1]
    finished(tmp_path, with_workers(tmp_path, other_labs(lab)[0], {"w": WORKER}))
    live = with_workers(tmp_path, other, {"w": WORKER})
    run = lab_run(tmp_path, lab)
    with pytest.raises(ValueError, match="is still live and not finished") as refused:
        run.begin()
    message = str(refused.value)
    name = lane.LAB_NAME[other]
    assert f"Your {name} run {live.state['run_id']}" in message
    assert f"live {other} stop (in the app, Reset {name}, then Reset the run)" in message
    assert f"your {name} files stay" in message
    assert stopped == [], "an unfinished run is never ended for another lab, nor a finished one"
    assert not (run.base / "current.txt").exists(), "nothing of the new run was created"
    assert "Note:" not in capsys.readouterr().out


def test_a_receipt_of_an_earlier_run_does_not_finish_the_current_one(tmp_path, stopped):
    live = with_workers(tmp_path, "midweek", {"w": WORKER})
    (lane.lab_dir(tmp_path, "midweek") / lane.RECEIPT_NAME).write_text(
        json.dumps({"run_id": "midweek-20261001T000000Z-00000000"})
    )
    assert not lane.run_finished(tmp_path, "midweek", live.state["run_id"])
    with pytest.raises(ValueError, match="still live and not finished"):
        lab_run(tmp_path, "friday").begin()


def test_a_start_leaves_a_lab_with_no_live_workers_alone(tmp_path, stopped, monkeypatch, capsys):
    with_workers(tmp_path, "superbowl", {"consumer": WORKER})
    monkeypatch.setattr(lane, "process_arguments", lambda pid: [])
    assert lab_run(tmp_path, "friday").begin().startswith("friday-")
    assert stopped == [] and "Note:" not in capsys.readouterr().out


def test_a_start_leaves_a_lab_that_never_started_alone(tmp_path, stopped, capsys):
    assert lab_run(tmp_path, "midweek").begin().startswith("midweek-")
    assert stopped == [] and capsys.readouterr().out == ""


@pytest.mark.parametrize("lab", LABS)
def test_a_start_refuses_while_another_labs_comparison_runs(tmp_path, stopped, monkeypatch, lab):
    other = other_labs(lab)[0]
    with_workers(tmp_path, other, {"w": WORKER})
    monkeypatch.setattr(
        lane,
        "running_comparison_job",
        lambda asked, now=None: {"report": {"scenario": other}} if asked == other else None,
    )
    run = lab_run(tmp_path, lab)
    with pytest.raises(ValueError, match=rf"Your {lane.LAB_NAME[other]} comparison is still") as no:
        run.begin()
    assert "Wait for it to finish" in str(no.value)
    assert stopped == [], "nothing was stopped"
    assert not (run.base / "current.txt").exists(), "nothing of the new run was created"


def test_a_comparison_of_a_lab_with_no_live_workers_does_not_hold_a_start(
    tmp_path, stopped, monkeypatch
):
    monkeypatch.setattr(lane, "running_comparison_job", lambda lab, now=None: {"report": {}})
    assert lab_run(tmp_path, "friday").begin().startswith("friday-")


def test_a_start_checks_every_comparison_before_it_stops_any_lab(tmp_path, stopped, monkeypatch):
    with_workers(tmp_path, "midweek", {"w": WORKER})
    with_workers(tmp_path, "superbowl", {"w": WORKER})
    monkeypatch.setattr(
        lane,
        "running_comparison_job",
        lambda asked, now=None: {"report": {}} if asked == "superbowl" else None,
    )
    with pytest.raises(ValueError, match="Your Sunday comparison is still running"):
        lab_run(tmp_path, "friday").begin()
    assert stopped == [], "Midweek, listed first, was not stopped"


def test_a_start_names_a_siblings_fast_track_agent_run_not_a_comparison(
    tmp_path, stopped, monkeypatch
):
    with_workers(tmp_path, "superbowl", {"w": WORKER})
    monkeypatch.setattr(
        lane,
        "running_comparison_job",
        lambda asked, now=None: (
            {"report": {"mode": "fast_track"}} if asked == "superbowl" else None
        ),
    )
    with pytest.raises(ValueError) as refused:
        lab_run(tmp_path, "friday").begin()
    assert str(refused.value) == (
        "The Fast track investigation on Sunday is still running and needs its run. "
        "Start Friday again when it ends."
    )
    assert stopped == []


def stop_result(monkeypatch, code=0, stderr="", keep_workers=False):
    """Replace the ``live <lab> stop`` child: record its command, optionally leave workers."""
    commands = []

    def run(command, **options):
        commands.append((command, options))
        return SimpleNamespace(returncode=code, stderr=stderr, stdout="")

    monkeypatch.setattr(lane.subprocess, "run", run)
    monkeypatch.setattr(
        lane, "running_workers", lambda workspace, lab: ("run", ["w"] if keep_workers else [])
    )
    return commands


def test_the_other_lab_is_stopped_by_its_own_stop_command(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSHOP_REQUEST_ID", "11111111-1111-4111-8111-111111111111")
    commands = stop_result(monkeypatch)
    lane._stop_lab(tmp_path, "friday", "friday-1")
    ((command, options),) = commands
    assert command[1:] == [
        str(lane.ROOT / "scripts/workshop.py"),
        "live",
        "friday",
        "stop",
        "--workspace",
        str(tmp_path),
    ]
    assert "WORKSHOP_REQUEST_ID" not in options["env"], "its record is not the start's request"
    assert options["env"][lane.LAB_ENVIRONMENT["friday"]] == "1"
    assert options["timeout"] == lane.PEER_STOP_SECONDS


def test_a_held_command_lock_refuses_the_start_with_a_retry_message(tmp_path, monkeypatch):
    stop_result(
        monkeypatch, code=2, stderr="STOP: Another live command is running. Let it finish.\n"
    )
    with pytest.raises(ValueError, match="could not be stopped") as refused:
        lane._stop_lab(tmp_path, "superbowl", "superbowl-1")
    message = str(refused.value)
    assert "Your Sunday run superbowl-1 is still running" in message
    assert "Another live command is running" in message
    assert "Try again in a minute, or run live sunday stop first." in message


def test_a_stop_that_leaves_workers_running_refuses_the_start(tmp_path, monkeypatch):
    stop_result(monkeypatch, code=0, keep_workers=True)
    with pytest.raises(ValueError, match=r"could not be stopped \(exit code 0\)"):
        lane._stop_lab(tmp_path, "friday", "friday-1")


def test_a_stop_that_runs_too_long_refuses_the_start(tmp_path, monkeypatch):
    def hang(command, **options):
        raise subprocess.TimeoutExpired(command, options["timeout"])

    monkeypatch.setattr(lane.subprocess, "run", hang)
    with pytest.raises(ValueError, match=r"did not stop within 300 s"):
        lane._stop_lab(tmp_path, "midweek", "midweek-1")


def test_two_labs_starting_at_once_refuse_each_other_instead_of_waiting(tmp_path):
    """Each start holds its own lab's lock; the child ``stop`` of the other lab fails fast."""
    with lane.command_lock(tmp_path, "friday"):
        script = (
            "import sys; sys.path.insert(0, sys.argv[1]); import lane; from pathlib import Path\n"
            "try:\n"
            "    with lane.command_lock(Path(sys.argv[2]), 'friday'): pass\n"
            "except ValueError as error: print(error)\n"
        )
        result = subprocess.run(  # noqa: S603 - this interpreter and a fixed script
            [sys.executable, "-c", script, str(Path(lane.__file__).parent), str(tmp_path)],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
    assert (
        result.stdout.strip() == "Another live command is running. Let it finish before continuing."
    )


@pytest.mark.parametrize("lab", LABS)
def test_a_lab_with_an_active_run_of_its_own_still_refuses_first(tmp_path, stopped, lab):
    with_workers(tmp_path, other_labs(lab)[0], {"w": WORKER})
    own = with_workers(tmp_path, lab, {"w": WORKER})
    with pytest.raises(ValueError, match="A prior live run is still active"):
        own.require_no_active_run()
    assert stopped == [], "the other lab is stopped only once the start is allowed"


@pytest.mark.parametrize("lab", LABS)
def test_a_prior_runs_dead_workers_do_not_block_a_new_start(tmp_path, stopped, monkeypatch, lab):
    """After a host restart ``state.json`` still lists the workers; nothing runs them."""
    own = with_workers(tmp_path, lab, {"w": WORKER})
    monkeypatch.setattr(lane, "process_arguments", lambda pid: [])
    own.require_no_active_run()
    assert own.state["pids"] == {"w": WORKER}, "the record of the dead worker is kept"


@pytest.mark.parametrize("lab", LABS)
def test_a_reused_pid_does_not_block_a_new_start(tmp_path, stopped, monkeypatch, lab):
    own = with_workers(tmp_path, lab, {"w": WORKER})
    monkeypatch.setattr(lane, "process_birth", lambda pid: "999")
    own.require_no_active_run()


@pytest.mark.parametrize("pointer", ["../escape", "midweek-20260926T201500Z-1a2b3c4d", ""])
def test_load_refuses_a_pointer_to_anything_but_this_labs_run(tmp_path, pointer):
    run = fresh_run(tmp_path)
    (run.base / "current.txt").write_text(pointer + "\n")
    with pytest.raises(ValueError, match="Invalid live run pointer"):
        run.load()


@pytest.mark.parametrize("field", ["account", "source"])
def test_load_refuses_a_run_from_another_account_or_revision(tmp_path, field):
    run = fresh_run(tmp_path)
    run.begin()
    other = fresh_run(tmp_path, **{field: "1" * 40 if field == "source" else "111111111111"})
    with pytest.raises(ValueError, match="different account or source revision"):
        other.load()


def test_record_writes_evidence_and_prints_its_path(tmp_path, capsys):
    run = fresh_run(tmp_path)
    run.begin()
    path = run.record("inspection", {"a": 1})
    assert re.fullmatch(r"inspection-[0-9a-f]{12}\.json", path.name)
    assert json.loads(path.read_text()) == {"a": 1}
    assert capsys.readouterr().out == f"Evidence: {path}\n"


def started(run, seconds_ago):
    run.state["started_at"] = (datetime.now(UTC) - timedelta(seconds=seconds_ago)).isoformat()


def test_lifetime_is_4_hours_measured_from_start(tmp_path):
    assert lane.WORKER_LIFETIME_SECONDS == 14_400
    run = fresh_run(tmp_path)
    run.begin()
    started(run, 600)
    assert 13_798 <= run.remaining_lifetime() <= 13_800
    started(run, 2700)
    assert 11_698 <= run.remaining_lifetime() <= 11_700, "the old 45-minute mark is mid-run now"
    started(run, 14_398)
    assert 1 <= run.remaining_lifetime() <= 2
    started(run, 14_400)
    with pytest.raises(ValueError, match="4-hour worker lifetime has ended"):
        run.remaining_lifetime()


def test_a_verb_that_needs_more_than_remains_names_the_4_hour_lifetime(tmp_path):
    run = fresh_run(tmp_path)
    run.begin()
    started(run, 14_300)
    with pytest.raises(ValueError, match=r"Only \d+ s of this run's 4-hour worker lifetime"):
        run.require_lifetime(150, "finish")


class FakeChild:
    def __init__(self):
        self.pid = 4242
        self.stdin = SimpleNamespace(data=b"", closed=False)
        self.stdin.write = lambda data: setattr(self.stdin, "data", self.stdin.data + data)
        self.stdin.close = lambda: setattr(self.stdin, "closed", True)

    def poll(self):
        return None


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(lane, "require_linux_host", lambda: None)
    monkeypatch.setattr(lane, "process_birth", lambda pid: "777")


def test_a_relaunched_worker_gets_only_the_remaining_lifetime(tmp_path, monkeypatch, linux):
    run = fresh_run(tmp_path)
    run.begin()
    started(run, 14_100)
    spawned = {}

    def popen(command, **options):
        spawned.update(command=command, **options)
        return FakeChild()

    monkeypatch.setattr(lane.subprocess, "Popen", popen)
    result = run.launch_worker(
        "checkout",
        ["/usr/bin/java", "Worker", "worker.properties"],
        identity="worker.properties",
        ready=lambda: {"ready": True},
        private_input=b"password=x\n",
    )
    assert result == {"ready": True}
    timeout, signal_option, seconds, *command = spawned["command"]
    assert (timeout, signal_option) == ("/usr/bin/timeout", "--signal=TERM")
    assert 298 <= int(seconds) <= 300
    assert command == ["/usr/bin/java", "Worker", "worker.properties"]
    assert spawned["start_new_session"] is True
    assert run.state["pids"]["checkout"] == {
        "pid": 4242,
        "birth": "777",
        "identity": "worker.properties",
    }


def test_an_expired_run_launches_nothing(tmp_path, monkeypatch, linux):
    run = fresh_run(tmp_path)
    run.begin()
    started(run, 14_401)
    monkeypatch.setattr(lane.subprocess, "Popen", lambda *a, **k: pytest.fail("launched"))
    with pytest.raises(ValueError, match="lifetime has ended"):
        run.launch_worker("checkout", ["x"], identity="x", ready=dict)


def test_private_input_is_handed_over_on_stdin_and_closed(tmp_path, monkeypatch, linux):
    run = fresh_run(tmp_path)
    run.begin()
    child = FakeChild()
    options = {}

    def popen(command, **given):
        options.update(given)
        return child

    monkeypatch.setattr(lane.subprocess, "Popen", popen)
    run.launch_worker("checkout", ["x"], identity="x", ready=dict, private_input=b"secret=1\n")
    assert options["stdin"] == lane.subprocess.PIPE
    assert (child.stdin.data, child.stdin.closed) == (b"secret=1\n", True)
    run.launch_worker("other", ["y"], identity="y", ready=dict)
    assert options["stdin"] == lane.subprocess.DEVNULL


def test_a_worker_gets_exactly_the_environment_it_is_given(tmp_path, monkeypatch, linux):
    run = fresh_run(tmp_path)
    run.begin()
    options = []
    monkeypatch.setattr(
        lane.subprocess, "Popen", lambda command, **given: options.append(given) or FakeChild()
    )
    run.launch_worker("checkout", ["x"], identity="x", ready=dict, env={"PATH": "/usr/bin"})
    run.launch_worker("other", ["y"], identity="y", ready=dict)
    assert options[0]["env"] == {"PATH": "/usr/bin"}
    assert options[1]["env"] is None, "without env a worker inherits, as Midweek's do"


def owned(run, monkeypatch, *, arguments, birth):
    run.state["pids"]["checkout"] = {"pid": 4242, "birth": "777", "identity": "worker.properties"}
    monkeypatch.setattr(lane, "process_arguments", lambda pid: arguments)
    monkeypatch.setattr(lane, "process_birth", lambda pid: birth)
    signals = []
    monkeypatch.setattr(lane.os, "killpg", lambda pid, sig: signals.append((pid, sig)))
    return signals


def test_stop_refuses_a_process_whose_arguments_changed(tmp_path, monkeypatch, linux):
    run = fresh_run(tmp_path)
    run.begin()
    signals = owned(run, monkeypatch, arguments=[b"/usr/bin/other"], birth="777")
    with pytest.raises(ValueError, match="PID identity changed"):
        run.stop_worker("checkout")
    assert signals == [] and "checkout" in run.state["pids"]


@pytest.mark.parametrize("arguments", [[b"worker.properties"], [b"/usr/bin/other"]])
def test_stop_forgets_a_worker_whose_pid_was_reused_and_never_signals_it(
    tmp_path, monkeypatch, linux, arguments
):
    """Another start time proves the worker is gone (a host restart reuses low pids). Kept, it
    would make every later ``stop`` fail, and Sunday's slot would never be released."""
    run = fresh_run(tmp_path)
    run.begin()
    signals = owned(run, monkeypatch, arguments=arguments, birth="999")
    assert lane.stop_workers(run) == []
    assert signals == [] and run.state["pids"] == {}


def test_stop_refuses_a_worker_recorded_without_a_start_time_whose_pid_runs_something_else(
    tmp_path, monkeypatch, linux
):
    run = fresh_run(tmp_path)
    run.begin()
    signals = owned(run, monkeypatch, arguments=[b"/usr/bin/other"], birth="999")
    run.state["pids"]["checkout"]["birth"] = None
    assert lane.stop_workers(run) == ["checkout"]
    assert signals == [] and "checkout" in run.state["pids"]


def test_stop_signals_the_owned_process_group_and_forgets_it(tmp_path, monkeypatch, linux):
    run = fresh_run(tmp_path)
    run.begin()
    signals = owned(run, monkeypatch, arguments=[b"java", b"worker.properties"], birth="777")
    states = iter(["S", None])
    monkeypatch.setattr(lane, "process_state", lambda pid: next(states))
    monkeypatch.setattr(lane.time, "sleep", lambda _: None)
    run.stop_worker("checkout")
    assert signals == [(4242, lane.signal.SIGTERM)]
    assert "checkout" not in run.state["pids"]


def test_stop_forgets_a_process_that_already_exited(tmp_path, monkeypatch, linux):
    run = fresh_run(tmp_path)
    run.begin()
    signals = owned(run, monkeypatch, arguments=[], birth=None)
    run.stop_worker("checkout")
    assert signals == [] and run.state["pids"] == {}


def test_worker_control_needs_linux_proc(tmp_path, monkeypatch):
    monkeypatch.setattr(lane, "PROC", tmp_path / "no-proc")
    with pytest.raises(ValueError, match="Linux"):
        lane.require_linux_host()


def test_another_process_is_refused_while_the_lock_is_held(tmp_path):
    with held_elsewhere(tmp_path, "friday"):
        with pytest.raises(ValueError, match="Another live command is running"):
            with lane.command_lock(tmp_path, "friday"):
                pass
        assert not acquired_elsewhere(tmp_path, "friday")
    assert acquired_elsewhere(tmp_path, "friday")


def test_the_holding_process_may_take_the_lock_again_and_keeps_it(tmp_path):
    with lane.command_lock(tmp_path, "friday"):
        with lane.command_lock(tmp_path / "02-friday-frenzy" / "..", "friday"):
            assert not acquired_elsewhere(tmp_path, "friday")
        assert not acquired_elsewhere(tmp_path, "friday"), "the inner end must not release it"
    assert acquired_elsewhere(tmp_path, "friday")


def test_the_lock_file_names_the_command_while_it_is_held_and_clears_after(tmp_path):
    lock = tmp_path / "02-friday-frenzy" / "live" / ".command.lock"
    with lane.command_lock(tmp_path, "friday", "live friday finish"):
        with lane.command_lock(tmp_path, "friday"):
            pass
        assert lock.read_text() == "live friday finish"
    assert lock.read_text() == ""


def test_a_command_that_gave_no_name_leaves_the_lock_file_empty(tmp_path):
    with lane.command_lock(tmp_path, "friday"):
        assert (tmp_path / "02-friday-frenzy" / "live" / ".command.lock").read_text() == ""


def test_java_properties_escape_separators_and_newlines():
    text = lane.properties({"password": "a:b=c d\\e\nf", "port": 18101})
    assert text == "password=a\\:b\\=c\\ d\\\\e\\nf\nport=18101\n"


# --- the compiled runtime -------------------------------------------------------------


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    repository = tmp_path / "repository"
    source = repository / "experiments/scenarios/live-week/Worker.java"
    source.parent.mkdir(parents=True)
    source.write_text("class Worker {}")
    installed = tmp_path / "runtime"
    installed.mkdir()
    (installed / "dependency.jar").write_bytes(b"jar")
    manifest = {
        "sources": {
            "experiments/scenarios/live-week/Worker.java": hashlib.sha256(
                source.read_bytes()
            ).hexdigest()
        },
        "dependencies": {"dependency.jar": hashlib.sha256(b"jar").hexdigest()},
    }
    (installed / "runtime-manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(lane, "ROOT", repository)
    return SimpleNamespace(source=source, installed=installed, manifest=manifest)


def test_a_matching_runtime_is_accepted(runtime):
    required = ("experiments/scenarios/live-week/Worker.java",)
    assert lane.verify_runtime(runtime.installed, required) == runtime.manifest


def test_a_runtime_compiled_from_other_source_is_refused(runtime):
    runtime.source.write_text("class Worker { int changed; }")
    with pytest.raises(ValueError, match="differs from this source revision"):
        lane.verify_runtime(runtime.installed, ())


def test_a_runtime_without_a_required_source_is_refused(runtime):
    with pytest.raises(ValueError, match="does not include"):
        lane.verify_runtime(runtime.installed, ("experiments/scenarios/live-week/Other.java",))


def test_a_changed_dependency_is_refused(runtime):
    (runtime.installed / "dependency.jar").write_bytes(b"changed")
    with pytest.raises(ValueError, match="dependency has changed"):
        lane.verify_runtime(runtime.installed, ())


def test_a_manifest_source_outside_the_repository_is_refused(runtime):
    manifest = dict(runtime.manifest, sources={"../outside.java": "0" * 64})
    (runtime.installed / "runtime-manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="outside the repository"):
        lane.verify_runtime(runtime.installed, ())


# --- free text: sanitized by construction, refused as the importer refuses -------------

#: One example of every text class the AgentEats importer refuses, plus the JavaScript
#: whitespace cases where Python's ASCII \s would differ.
IMPORTER_REFUSES = [
    "account 123456789012 owns it",
    "x arn:aws:iam::role/x",
    "ARN:AWS:rds",
    "db.cluster-x.us-east-1.rds.amazonaws.com",
    "key " + "AKIA" + "B" * 16,
    "password = hunter2",
    "pwd:x",
    "api_key=abc",
    "access-key: abc",
    "secret_value=1",
    "token\u00a0=\u00a0abc",
    "see https://example.test/x",
    "postgresql://user@db/workshop",
    "host=db port=5432",
    "hostaddr = 10.0.0.1",
    "reached 10.0.0.5",
    "reached 10.0.0.5:5432",
    "db.example:5432",
    "writer.cluster.example",
    "foo.internal",
    "Proxy.COM",
    "localhost",
    "open /etc/passwd",
    "open\u00a0/tmp/x",
    "cd ~/x",
    "./run.sh",
    "../up",
    "(.local/participant",
    "workshop/live/lane.py",
]
IMPORTER_ACCEPTS = [
    "p50/p95 latency",
    "2026/09/26",
    "PostgreSQL 18.4.1",
    "key:value",
    "ValueError",
    "4001 of 4001 accepted orders committed; 0 missing, 0 ambiguous, 0 unexpected",
    "evaluator.py changed during evaluation",
]


@pytest.mark.parametrize("text", IMPORTER_REFUSES)
def test_every_text_class_the_importer_refuses_is_refused(workspace, text):
    with pytest.raises(lane.InvalidReceipt):
        lane.write_receipt(workspace, **arguments(scope=text))


@pytest.mark.parametrize("text", IMPORTER_ACCEPTS)
def test_ordinary_text_the_importer_accepts_is_written(workspace, text):
    lane.write_receipt(workspace, **arguments(scope=text))


@pytest.mark.parametrize("text", IMPORTER_REFUSES)
def test_mechanical_section_sanitizes_every_refused_class(workspace, text):
    section = lane.mechanical_section({"fresh_checkout": True}, {"fresh_checkout": text})
    lane.write_receipt(workspace, **arguments(mechanical=section))


def test_redaction_runs_to_a_fixpoint(monkeypatch):
    import re

    # The second pattern's replacement creates a match for the first; one pass is not enough.
    monkeypatch.setattr(lane, "_FORBIDDEN", (re.compile(r"\]b"), re.compile("Q")))
    assert lane._safe_text("Qb", 100) == "[redacted[redacted]"


def test_sanitized_text_is_stable_under_another_pass():
    for text in IMPORTER_REFUSES:
        once = lane._safe_text(text, 200)
        assert lane._safe_text(once, 200) == once


def test_clipping_that_creates_an_identifier_falls_back_to_fixed_text():
    text = lane._safe_text("a 1234567890123", 14)
    assert lane._text_problem(text, 14) is None and "123456789012" not in text


def test_length_is_measured_in_utf16_units_like_the_importer(workspace):
    wide = "\U0001f600" * 150
    with pytest.raises(lane.InvalidReceipt):
        lane.write_receipt(workspace, **arguments(scope=wide + "x" * 201))
    section = lane.mechanical_section({"fresh_checkout": True}, {"fresh_checkout": wide})
    assert section["checks"][0]["detail"] == "\U0001f600" * 100


def test_arbitrary_text_through_the_lane_always_passes_the_validator(workspace):
    import random

    fragments = [
        *IMPORTER_REFUSES,
        "1",
        "12",
        "0",
        ".",
        "/",
        ":",
        "=",
        "-",
        "_",
        " ",
        "\u00a0",
        "\u2028",
        "\ufeff",
        "\U0001f600",
        "\udcff",
        "arn",
        "aws",
        "com",
        "local",
        "AKIA",
        "token",
        "host",
        "[redacted]",
        "a",
        "Z",
        "~",
        "..",
        "://",
        "@",
        "'",
        '"',
        "(",
        "[",
        ",",
        "\t",
        "\n",
    ]
    generator = random.Random(20260926)  # noqa: S311 - a reproducible fuzz, not a secret
    for _ in range(3000):
        text = "".join(generator.choice(fragments) for _ in range(generator.randint(0, 40)))
        detail = lane._safe_text(text, lane.MAX_DETAIL)
        error = lane._safe_text(text, lane.MAX_ERROR)
        assert lane._text_problem(detail, lane.MAX_DETAIL) is None, text
        assert lane._text_problem(error, lane.MAX_ERROR) is None, text
        lane.validate_receipt(
            {
                "schema_version": lane.RECEIPT_SCHEMA,
                "evidence_kind": lane.EVIDENCE_KIND,
                "scenario": "friday",
                "run_id": RUN,
                "source_revision": REVISION,
                "started_at": "2026-09-26T20:15:00Z",
                "finished_at": "2026-09-26T20:31:07Z",
                "mechanical": lane.mechanical_section({"abc": True}, {"abc": text}),
                "participant_gate": gate(False, True, error),
                "authorizations": [],
                "recovered": False,
                "scope": "Participant-operated lane.",
            }
        )


def receipt_with(mechanical):
    return {
        "schema_version": lane.RECEIPT_SCHEMA,
        "evidence_kind": lane.EVIDENCE_KIND,
        "scenario": "friday",
        "run_id": RUN,
        "source_revision": REVISION,
        "started_at": "2026-09-26T20:15:00Z",
        "finished_at": "2026-09-26T20:31:07Z",
        "mechanical": mechanical,
        "participant_gate": gate(True, True, None),
        "authorizations": [],
        "recovered": mechanical["passed"],
        "scope": "Participant-operated lane.",
    }


def test_a_check_carries_its_whole_counts_only_where_it_computed_them():
    section = lane.mechanical_section(
        {"settlement_paid_once": False, "abc": True},
        {"settlement_paid_once": "1 obligations, 2 effective payments", "abc": "x"},
        {"settlement_paid_once": {"obligations": 1, "payments": 2}},
    )
    first, second = section["checks"]
    assert first["measures"] == {"obligations": 1, "payments": 2}
    assert "measures" not in second
    lane.validate_receipt(receipt_with(section))


@pytest.mark.parametrize(
    "measures",
    [
        {},
        {"Payments": 2},
        {"payments": -1},
        {"payments": 1.5},
        {"payments": True},
        {"payments": "2"},
        {"payments": lane.MAX_MEASURE + 1},
        {f"count_{n}": n for n in range(lane.MAX_MEASURES + 1)},
    ],
)
def test_a_receipt_refuses_counts_that_are_not_whole_named_numbers(measures):
    section = lane.mechanical_section({"abc": True}, {"abc": "x"})
    section["checks"][0]["measures"] = measures
    with pytest.raises(lane.InvalidReceipt, match="measure"):
        lane.validate_receipt(receipt_with(section))


def test_any_base_exception_the_evaluator_raises_fails_the_gate(tmp_path):
    evaluator(tmp_path, "def recovered(evidence):\n    raise GeneratorExit('x')\n")
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert result["passed"] is False and result["error"].startswith("GeneratorExit")
    # KeyboardInterrupt raised by the evaluator is its own failure, not the participant's
    # Ctrl-C, so it fails the gate too.
    evaluator(tmp_path, "def recovered(evidence):\n    raise KeyboardInterrupt\n")
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert result["passed"] is False and result["error"]


@pytest.mark.parametrize(
    "body",
    [
        "def recovered(evidence):\n    return type('/etc/passwd', (), {})()\n",
        "def recovered(evidence):\n    return type('C' * 400, (), {})()\n",
        "def recovered(evidence):\n    raise type('/etc/x', (Exception,), {})('/workshop/a/b')\n",
        "class E(Exception):\n    def __str__(self):\n        raise ValueError('no')\n"
        "def recovered(evidence):\n    raise E()\n",
        "def recovered(evidence):\n    raise ValueError('x_arn:aws:iam::123456789012:role/x')\n",
        "def recovered(evidence):\n    raise ValueError('\\U0001f600' * 300)\n",
        # Clipping this class name leaves 12 digits, so only the fixed fallback text is safe.
        "def recovered(evidence):\n"
        "    raise type('C' * 287 + ' 1234567890123', (Exception,), {})()\n",
        # A safe type name whose composed fallback ("InvalidToken: message withheld: ...")
        # reads as a credential assignment; clipping the message leaves 12 digits.
        "class InvalidToken(Exception):\n    pass\n"
        "def recovered(evidence):\n"
        "    raise InvalidToken('a ' + 'x' * 269 + ' ' + '1234567890123')\n",
    ],
    ids=[
        "path-type",
        "long-type",
        "path-exception",
        "unprintable",
        "arn",
        "astral",
        "clipped-type",
        "credential-type",
    ],
)
def test_hostile_gate_errors_always_make_a_valid_receipt(tmp_path, body):
    evaluator(tmp_path, body)
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert result["passed"] is False and result["error"]
    (tmp_path / "02-friday-frenzy/live" / RUN).mkdir(parents=True)
    lane.write_receipt(tmp_path, **arguments(participant_gate=result))


# --- checks that run before anything irreversible --------------------------------------


def test_preflight_accepts_a_run_whose_receipt_will_be_valid(workspace):
    lane.preflight_receipt(
        workspace,
        scenario="friday",
        run_id=RUN,
        source_revision=REVISION,
        started_at="2026-09-26T20:15:00Z",
        scope="Participant-operated lane.",
    )
    assert list((workspace / "02-friday-frenzy/live" / RUN).iterdir()) == []


@pytest.mark.parametrize(
    "overrides",
    [{"source_revision": "abc"}, {"scope": "writer at localhost"}, {"started_at": "yesterday"}],
    ids=["revision", "scope", "started"],
)
def test_preflight_refuses_what_write_receipt_would_refuse(workspace, overrides):
    values = {
        "scenario": "friday",
        "run_id": RUN,
        "source_revision": REVISION,
        "started_at": "2026-09-26T20:15:00Z",
        "scope": "Participant-operated lane.",
        **overrides,
    }
    with pytest.raises(lane.InvalidReceipt):
        lane.preflight_receipt(workspace, **values)


def test_preflight_refuses_a_run_folder_it_cannot_write(workspace):
    folder = workspace / "02-friday-frenzy/live" / RUN
    folder.chmod(0o500)
    try:
        with pytest.raises(PermissionError):
            lane.preflight_receipt(
                workspace,
                scenario="friday",
                run_id=RUN,
                source_revision=REVISION,
                started_at="2026-09-26T20:15:00Z",
                scope="Participant-operated lane.",
            )
    finally:
        folder.chmod(0o700)


def test_a_verb_that_needs_more_lifetime_than_remains_is_refused(tmp_path):
    run = fresh_run(tmp_path)
    run.begin()
    started(run, 14_300)
    with pytest.raises(ValueError, match=r"Only \d+ s .* finish needs 130 s"):
        run.require_lifetime(130, "finish")
    assert 98 <= run.require_lifetime(90, "finish") <= 100


def test_a_worker_name_already_running_is_not_launched_again(tmp_path, monkeypatch, linux):
    run = fresh_run(tmp_path)
    run.begin()
    run.state["pids"]["checkout"] = {"pid": 4242, "birth": "777", "identity": "x"}
    monkeypatch.setattr(lane.subprocess, "Popen", lambda *a, **k: pytest.fail("launched"))
    with pytest.raises(ValueError, match="already running"):
        run.launch_worker("checkout", ["x"], identity="x", ready=dict)


@pytest.mark.parametrize(("owned", "stopped"), [(True, True), (False, False)])
def test_a_legacy_integer_pid_is_stopped_by_its_properties_path(
    tmp_path, monkeypatch, linux, owned, stopped
):
    run = fresh_run(tmp_path)
    run.begin()
    run.state["pids"]["a"] = 4242
    identity = str(run.folder / "worker-a.properties").encode() if owned else b"other"
    monkeypatch.setattr(lane, "process_arguments", lambda pid: [b"java", identity])
    monkeypatch.setattr(lane, "process_birth", lambda pid: "777")
    monkeypatch.setattr(lane, "process_state", lambda pid: None)
    signals = []
    monkeypatch.setattr(lane.os, "killpg", lambda pid, sig: signals.append(pid))
    if stopped:
        run.stop_worker("a")
        assert signals == [4242] and run.state["pids"] == {}
    else:
        with pytest.raises(ValueError, match="PID identity changed"):
            run.stop_worker("a")
        assert signals == []


@pytest.mark.parametrize("verb", ["begin", "load"])
def test_begin_and_load_need_the_account_from_connect_aws(tmp_path, verb):
    run = object.__new__(Run)
    run.base = tmp_path / "02-friday-frenzy/live"
    run.base.mkdir(parents=True)
    run.region, run.source = "us-east-1", REVISION
    with pytest.raises(ValueError, match="connect_aws"):
        getattr(run, verb)()


# --- the gate runs in a child process ---------------------------------------------------


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (
            "import os\ndef recovered(evidence):\n    os._exit(3)\n",
            "your recovery check exited with status 3",
        ),
        (
            "import os\ndef recovered(evidence):\n    os._exit(0)\n",
            "your recovery check produced no valid result",
        ),
        (
            "import os, signal\ndef recovered(evidence):\n    os.kill(os.getpid(), signal.SIGKILL)\n",
            "your recovery check exited with status 137"
            if sys.platform == "linux"
            else "your recovery check was ended by signal 9",
        ),
        (
            "import os\ndef recovered(evidence):\n    os.write(1, b'not json\\n')\n    return True\n",
            "your recovery check produced no valid result",
        ),
    ],
    ids=["exit-3", "exit-0-without-result", "killed", "garbage-output"],
)
def test_a_gate_process_that_does_not_report_fails_by_class(tmp_path, body, error):
    evaluator(tmp_path, body)
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert (result["passed"], result["error"], result["unchanged"]) == (False, error, True)


def test_a_gate_that_never_returns_is_stopped(tmp_path, monkeypatch):
    import time

    monkeypatch.setattr(lane, "GATE_TIMEOUT_SECONDS", 1)
    evaluator(tmp_path, "def recovered(evidence):\n    while True: pass\n")
    began = time.monotonic()
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert time.monotonic() - began < 15
    assert (result["passed"], result["error"]) == (False, "recovered() timed out after 1 s")


def test_evaluator_prints_do_not_corrupt_the_result(tmp_path):
    evaluator(
        tmp_path, "def recovered(evidence):\n    print('checking', evidence)\n    return True\n"
    )
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert result["passed"] is True and result["error"] is None


def test_an_isolated_gate_imports_week_proof_from_this_repository(tmp_path):
    proof_hash = hashlib.sha256(
        (lane.ROOT / "backend/workshop_backend/week_proof.py").read_bytes()
    ).hexdigest()
    evaluator(
        tmp_path,
        "import hashlib\nfrom pathlib import Path\nimport workshop_backend.week_proof as proof\n"
        "def recovered(evidence):\n"
        f"    return hashlib.sha256(Path(proof.__file__).read_bytes()).hexdigest() == {proof_hash!r} and "
        "proof.checkout_proof(evidence['checkout'])['passed']\n",
    )
    evidence = {
        "checkout": {
            "accepted_order_ids": ["a"],
            "failed_order_ids": [],
            "committed_order_ids": ["a"],
        }
    }
    result = lane.apply_participant_gate(tmp_path, "friday", evidence)
    assert result == {**result, "passed": True, "error": None}


def test_ctrl_c_while_waiting_stops_the_gate_process_and_propagates(tmp_path, monkeypatch):
    evaluator(tmp_path, "import time\ndef recovered(evidence):\n    time.sleep(60)\n")
    started = []
    real_popen = lane.subprocess.Popen

    class Interrupted(real_popen):
        def communicate(self, *args, **kwargs):
            started.append(self)
            raise KeyboardInterrupt

    monkeypatch.setattr(lane.subprocess, "Popen", Interrupted)
    with pytest.raises(KeyboardInterrupt):
        lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    [child] = started
    assert child.wait(timeout=10) is not None


# --- re-review: bounded, always-safe text and no processes left behind -------------------


def test_an_unsafe_fallback_is_replaced_by_fixed_safe_text():
    # Clipping to 40 leaves 12 digits, and the fallback reads as a credential assignment.
    text = lane._safe_text(
        "a " + "x" * 25 + " " + "1" * 13, 40, fallback="InvalidToken: message withheld"
    )
    assert text == "message withheld"


def fallback_padding(name):
    """Padding for which "<name>: a <x * padding> 1234567890123" needs the fallback."""
    for padding in range(150, 300):
        text = f"{name}: a {'x' * padding} 1234567890123"
        for _ in range(lane._REDACTION_PASSES):
            for pattern in lane._FORBIDDEN:
                text = pattern.sub(lane._REDACTED, text)
        if lane._text_problem(lane._clip(text, lane.MAX_ERROR), lane.MAX_ERROR):
            return padding
    raise AssertionError(f"no padding forces the fallback for {name}")


@pytest.mark.parametrize(
    "name", ["InvalidToken", "BadPassword", "ApiKey", "AccessKey", "Secret_", "HostName"]
)
def test_no_exception_type_can_make_the_gate_error_refusable(tmp_path, name):
    # Clipping leaves exactly 12 digits, which forces the fallback, and a fallback such as
    # "InvalidToken: message withheld" reads as a credential assignment.
    padding = fallback_padding(name)
    evaluator(
        tmp_path,
        f"class {name}(Exception):\n    pass\n"
        "def recovered(evidence):\n"
        f"    raise {name}('a ' + 'x' * {padding} + ' ' + '1234567890123')\n",
    )
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert "withheld" in result["error"]
    (tmp_path / "02-friday-frenzy/live" / RUN).mkdir(parents=True)
    lane.write_receipt(tmp_path, **arguments(participant_gate=result))


def test_sanitizing_huge_text_takes_bounded_time():
    import time

    began = time.monotonic()
    text = lane._safe_text("a." * 16000, lane.MAX_ERROR)
    assert time.monotonic() - began < 1
    assert lane._text_problem(text, lane.MAX_ERROR) is None


def test_a_huge_gate_error_does_not_stall_finish(tmp_path):
    import time

    evaluator(tmp_path, "def recovered(evidence):\n    raise ValueError('a.' * 16000)\n")
    began = time.monotonic()
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert time.monotonic() - began < 5
    assert result["passed"] is False and result["error"].startswith("ValueError")


def test_the_pre_clip_drops_a_token_it_cut():
    # Redaction can shorten text enough that material past the pre-clip boundary reaches
    # the field; a fragment of a token cut at that boundary must not.
    # The 1,200-unit pre-clip cuts the digit run; redacting the path then pulls the rest of
    # that run into the 300-unit field unless the cut token is dropped.
    text = lane._safe_text("/x" * 400 + " " + "9" * 1000, 300)
    assert "9" not in text


def gone(pid, seconds=10.0):
    import time

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


HELPER = (
    "import os, subprocess, sys\n"
    "def start_helper(marker):\n"
    "    helper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],\n"
    "                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
    "    open(marker, 'w').write(f'{os.getpid()} {helper.pid}')\n"
)


def test_an_evaluator_cannot_start_helpers(tmp_path):
    marker = tmp_path / "pids"
    evaluator(
        tmp_path,
        HELPER + f"def recovered(evidence):\n    start_helper({str(marker)!r})\n    return True\n",
    )
    result = lane.apply_participant_gate(tmp_path, "friday", EVIDENCE)
    assert result["passed"] is False and result["error"]
    assert not marker.exists()


def test_a_killed_lane_leaves_no_sandbox_process_running(tmp_path):
    import signal
    import time

    marker = tmp_path / "sandbox.pid"
    evaluator(tmp_path, "import time\ndef recovered(evidence): time.sleep(60)\n")
    # The trusted parent records its child; authored code cannot write a marker on the host.
    parent = """import pathlib, subprocess, sys
sys.path.insert(0, sys.argv[1])
import lane
original = subprocess.Popen
class Recording(original):
    def __init__(self, command, *args, **kwargs):
        super().__init__(command, *args, **kwargs)
        if 'gate_child.py' in ' '.join(command):
            pathlib.Path(sys.argv[3]).write_text(str(self.pid))
subprocess.Popen = Recording
lane.apply_participant_gate(pathlib.Path(sys.argv[2]), 'friday', {})
"""
    lane_process = subprocess.Popen(  # noqa: S603 - fixed trusted parent
        [sys.executable, "-c", parent, str(ROOT / "workshop/live"), str(tmp_path), str(marker)]
    )
    try:
        deadline = time.monotonic() + 10
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        child = int(marker.read_text())
        time.sleep(1)  # allow the interpreter to enter the sleeping submission
        processes = subprocess.check_output(["/bin/ps", "-axo", "pid=,ppid="], text=True)
        tree = {child}
        pairs = [tuple(map(int, line.split())) for line in processes.splitlines()]
        while children := {pid for pid, parent in pairs if parent in tree} - tree:
            tree.update(children)
        lane_process.send_signal(signal.SIGKILL)
        lane_process.wait(timeout=10)
        assert all(gone(pid) for pid in tree), "a sandbox process outlived the killed lane"
    finally:
        if lane_process.poll() is None:
            lane_process.kill()
            lane_process.wait()


# --- the frozen gate ------------------------------------------------------------------


def practice_engine():
    sys.path.insert(0, str(ROOT / "workshop/exercises"))
    import gate as practice

    return practice


def reference_source(lab="friday"):
    return (ROOT / lab_manifest.load_manifest(ROOT, lab)["gate"]["reference"]["path"]).read_text()


def frozen(tmp_path, lab="friday", source=None, regression=True):
    """A lab folder frozen with ``gate.freeze`` and, by default, regression-checked under
    that freeze, as ``workshop.py submit`` does both; returns the evaluator's hash."""
    practice = practice_engine()
    source = reference_source(lab) if source is None else source
    folder = lane.lab_dir(tmp_path, lab)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "evaluator.py").write_text(source)
    (folder / "SKILL.md").write_text("# skill\n")
    record = practice.freeze(ROOT, folder, lab)
    if regression:
        practice.run_suite(ROOT, folder, lab, "regression", record)
    return hashlib.sha256(source.encode()).hexdigest()


def test_the_frozen_evaluator_matches_its_freeze(tmp_path):
    digest = frozen(tmp_path)
    matched, detail = lane.freeze_match(tmp_path, "friday", digest)
    assert matched is True
    assert detail == (
        f"evaluator.py sha256 {digest[:8]} ran: the current freeze names it, and its regression "
        "run passed"
    )


def test_a_frozen_evaluator_without_a_passing_regression_does_not_match(tmp_path):
    digest = frozen(tmp_path, regression=False)
    matched, detail = lane.freeze_match(tmp_path, "friday", digest)
    assert matched is False and "no passing regression run for the current freeze" in detail


def test_a_frozen_evaluator_that_failed_regression_does_not_match(tmp_path):
    always = "def recovered(evidence):\n    return True\n"
    digest = frozen(tmp_path, source=always)
    results = sorted((tmp_path / "02-friday-frenzy").glob("result-regression-*.json"))
    assert [json.loads(path.read_text())["passed"] for path in results] == [False]
    matched, detail = lane.freeze_match(tmp_path, "friday", digest)
    assert matched is False and "no passing regression run for the current freeze" in detail


def test_a_regression_pass_for_an_earlier_freeze_does_not_count(tmp_path):
    digest = frozen(tmp_path)
    practice_engine().freeze(ROOT, tmp_path / "02-friday-frenzy", "friday")
    matched, detail = lane.freeze_match(tmp_path, "friday", digest)
    assert matched is False and "no passing regression run for the current freeze" in detail


def test_a_freeze_whose_hash_shares_only_a_prefix_does_not_match(tmp_path):
    digest = frozen(tmp_path)
    folder = tmp_path / "02-friday-frenzy"
    name = (folder / "current-freeze.txt").read_text().strip()
    record = json.loads((folder / name).read_text())
    record["artifacts"]["evaluator.py"] = digest[:8] + ("0" if digest[8] != "0" else "1") * 56
    (folder / name).write_text(json.dumps(record))
    matched, detail = lane.freeze_match(tmp_path, "friday", digest)
    assert matched is False and "changed after the current freeze" in detail


def test_an_evaluator_changed_after_freeze_does_not_match(tmp_path):
    before = frozen(tmp_path)
    after = hashlib.sha256(b"def recovered(evidence):\n    return 1 == 1\n").hexdigest()
    matched, detail = lane.freeze_match(tmp_path, "friday", after)
    assert matched is False
    assert f"sha256 {after[:8]}) changed after the current freeze (sha256 {before[:8]})" in detail


def point(folder, record):
    """Point the freeze pointer at a freeze record with this content."""
    (folder / "freeze-bad.json").write_text(json.dumps(record))
    (folder / "current-freeze.txt").write_text("freeze-bad.json\n")


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        (lambda folder: (folder / "current-freeze.txt").unlink(), "no freeze recorded"),
        (lambda folder: (folder / "current-freeze.txt").write_text("../x\n"), "pointer is invalid"),
        (lambda folder: (folder / "current-freeze.txt").write_text("freeze-gone.json\n"), "cannot"),
        (lambda folder: point(folder, {"artifacts": {}}), "cannot be read"),
        (lambda folder: point(folder, {"artifacts": {"evaluator.py": None}}), "no evaluator hash"),
    ],
    ids=["no-freeze", "escaping-pointer", "missing-record", "no-artifacts", "no-hash"],
)
def test_no_usable_freeze_never_matches(tmp_path, damage, reason):
    digest = frozen(tmp_path)
    damage(tmp_path / "02-friday-frenzy")
    matched, detail = lane.freeze_match(tmp_path, "friday", digest)
    assert matched is False and reason in detail


def test_judge_adds_the_freeze_check_last_and_a_missing_freeze_is_not_recovered(workspace):
    sys.path.insert(0, str(ROOT / "workshop/exercises"))
    from cases import cases

    source = reference_source()
    (workspace / "02-friday-frenzy/evaluator.py").write_text(source)
    verdict = {
        "checks": {"independent_reconciliation": True},
        "details": {"independent_reconciliation": "412 of 412"},
        "gate_evidence": cases("friday")[0]["evidence"],
    }
    mechanical_block, gate_block = lane.judge(workspace, "friday", verdict)
    assert gate_block["passed"] is True and gate_block["unchanged"] is True
    assert [c["id"] for c in mechanical_block["checks"]] == [
        "independent_reconciliation",
        "evaluator_matches_freeze",
    ]
    assert mechanical_block["passed"] is False
    path = lane.write_receipt(
        workspace, **arguments(mechanical=mechanical_block, participant_gate=gate_block)
    )
    assert json.loads(path.read_text())["recovered"] is False
    frozen(workspace, source=source)
    mechanical_block, gate_block = lane.judge(workspace, "friday", verdict)
    assert mechanical_block["passed"] is True
    path = lane.write_receipt(
        workspace, **arguments(mechanical=mechanical_block, participant_gate=gate_block)
    )
    assert json.loads(path.read_text())["recovered"] is True


def test_stop_workers_tries_every_worker_and_names_the_ones_that_did_not_stop(
    tmp_path, capsys, monkeypatch
):
    run = fresh_run(tmp_path)
    run.begin()
    run.state["pids"] = {name: {} for name in ("provider", "r42", "settlement", "eta")}
    tried = []

    waited = []

    def signal_worker(name):
        tried.append(name)
        if name == "eta":
            raise ValueError("PID identity changed; refusing to stop an unrelated process")
        return {"r42": 42, "settlement": 43, "provider": 44}[name]

    def await_exit(pid, name):
        waited.append(name)
        if name == "r42":
            raise TimeoutError("Service r42 did not drain; no forced kill was sent")

    run.signal_worker = signal_worker
    monkeypatch.setattr(lane, "_await_exit", await_exit)
    assert lane.stop_workers(run, ("r42", "settlement")) == ["r42", "eta"]
    assert tried == ["r42", "settlement", "provider", "eta"]
    assert waited == ["r42", "settlement", "provider"]
    assert set(run.state["pids"]) == {"r42", "eta"}
    out = capsys.readouterr().out
    assert "Worker r42 did not stop: Service r42 did not drain" in out
    assert "Worker eta did not stop: PID identity changed" in out


def test_stop_workers_signals_every_worker_before_waiting_for_any(tmp_path, monkeypatch):
    run = fresh_run(tmp_path)
    run.begin()
    run.state["pids"] = {name: {} for name in ("r42", "settlement", "provider")}
    events = []

    def signal_worker(name):
        events.append(("signal", name))
        return len(events)

    monkeypatch.setattr(lane, "_await_exit", lambda pid, name: events.append(("wait", name)))
    run.signal_worker = signal_worker
    assert lane.stop_workers(run, ("r42", "settlement")) == []
    assert events == [
        ("signal", "r42"),
        ("signal", "settlement"),
        ("signal", "provider"),
        ("wait", "r42"),
        ("wait", "settlement"),
        ("wait", "provider"),
    ]
    assert run.state["pids"] == {}


def logged_window_clock(monkeypatch, begin, *offsets):
    """``lane.now`` answers ``begin + offset`` seconds in turn; ``sleep`` is recorded."""
    stamps = iter(offsets)
    slept = []
    monkeypatch.setattr(
        lane, "now", lambda: lane.utc_stamp(begin + timedelta(seconds=next(stamps)))
    )
    monkeypatch.setattr(lane.time, "sleep", slept.append)
    return slept


def test_a_logged_window_with_enough_traffic_does_not_wait(monkeypatch):
    begin = datetime(2026, 10, 24, 10, 0, tzinfo=UTC)
    slept = logged_window_clock(monkeypatch, begin, 200)
    window = lane.measure_logged_window(60, lane.utc_stamp(begin))
    assert slept == []
    assert window == {"started_at": "2026-10-24T10:02:20Z", "finished_at": "2026-10-24T10:03:20Z"}


def test_a_logged_window_waits_only_for_the_part_not_yet_logged(monkeypatch):
    begin = datetime(2026, 10, 24, 10, 0, tzinfo=UTC)
    slept = logged_window_clock(monkeypatch, begin, 25, 75.1)
    window = lane.measure_logged_window(60, lane.utc_stamp(begin))
    assert len(slept) == 1 and slept[0] == pytest.approx(50.05)
    assert window == {"started_at": "2026-10-24T10:00:15Z", "finished_at": "2026-10-24T10:01:15Z"}


def test_a_logged_window_never_includes_the_services_warm_up(monkeypatch):
    """Pressed 70 s after the traffic began, the minute still starts after the first 15 s."""
    begin = datetime(2026, 10, 24, 10, 0, tzinfo=UTC)
    slept = logged_window_clock(monkeypatch, begin, 70, 75.1)
    window = lane.measure_logged_window(60, lane.utc_stamp(begin))
    assert len(slept) == 1 and slept[0] == pytest.approx(5.05)
    assert lane.WARMUP_SECONDS == 15
    assert window["started_at"] == "2026-10-24T10:00:15Z"


def test_a_logged_window_without_a_traffic_start_waits_the_whole_window(monkeypatch):
    begin = datetime(2026, 10, 24, 10, 0, tzinfo=UTC)
    slept = logged_window_clock(monkeypatch, begin, 0, 0, 75.1)
    window = lane.measure_logged_window(60, None)
    assert slept and sum(slept) == pytest.approx(75.05)
    assert window["finished_at"] == "2026-10-24T10:01:15Z"


@pytest.mark.parametrize("state", ["no-freeze", "edited-after-freeze", "no-regression"])
def test_finish_is_refused_before_anything_stops_unless_the_evaluator_is_frozen(tmp_path, state):
    frozen(tmp_path, regression=state != "no-regression")
    folder = tmp_path / "02-friday-frenzy"
    if state == "no-freeze":
        (folder / "current-freeze.txt").unlink()
    elif state == "edited-after-freeze":
        (folder / "evaluator.py").write_text("def recovered(evidence):\n    return 1 == 1\n")
    with pytest.raises(ValueError) as refused:
        lane.require_frozen(tmp_path, "friday")
    message = str(refused.value)
    assert "Nothing was stopped" in message and "workshop.py submit friday" in message
    assert "live friday finish again" in message
    assert "workshop.py solution friday" in message and "fix evaluator.py" in message


def test_a_frozen_evaluator_may_finish(tmp_path):
    frozen(tmp_path)
    lane.require_frozen(tmp_path, "friday")


def finishing_run(tmp_path):
    run = object.__new__(lane.LaneRun)
    run.folder = tmp_path
    run.state = {"run_id": RUN, "pids": {}}
    return run


def saved_state(tmp_path):
    return json.loads((tmp_path / "state.json").read_text())


def test_finish_marks_the_run_finishing_until_its_receipt(tmp_path):
    """The mark is saved before Finish stops a worker, so ``status`` never reads the run as
    stopped while its receipt is still being written (8 November 2026 test event)."""
    run = finishing_run(tmp_path)
    with run.finishing():
        assert "finishing_at" in saved_state(tmp_path), "saved before the workers stop"
    assert lane.instant(saved_state(tmp_path)["finishing_at"]) <= datetime.now(UTC)


def test_a_finish_that_fails_clears_its_mark(tmp_path):
    run = finishing_run(tmp_path)
    with pytest.raises(ValueError, match="judge failed"), run.finishing():
        raise ValueError("judge failed")
    assert "finishing_at" not in saved_state(tmp_path), "the run then reads stopped, as it is"


STOPPED_FINISH_CHILD = """
import os
import signal
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import lane

run = object.__new__(lane.LaneRun)
run.folder = Path(sys.argv[2])
run.state = {"run_id": "friday-20260101T000000Z-00000000", "pids": {}}
with run.finishing():
    os.kill(os.getpid(), signal.SIGTERM)
    print("survived", flush=True)
"""


def test_a_finish_stopped_by_sigterm_clears_its_mark_and_keeps_its_state(tmp_path):
    """The app stops a command at its time limit, and a shutdown stops it, with SIGTERM; the
    run must then read stopped, not as an incident for ``FINISHING_SECONDS`` more."""
    (tmp_path / "state.json").write_text("{}")
    child = subprocess.run(  # noqa: S603 - this interpreter and a fixed test program
        [sys.executable, "-c", STOPPED_FINISH_CHILD, str(ROOT / "workshop/live"), str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert child.returncode == 143, child.stderr
    assert "survived" not in child.stdout
    kept = saved_state(tmp_path)
    assert "finishing_at" not in kept
    assert kept["run_id"] == "friday-20260101T000000Z-00000000" and kept["pids"] == {}
    assert "STOP: The command was stopped before it finished." in child.stderr


PARITY_RUN = "friday-20260101T000000Z-00000000"


@pytest.mark.parametrize(
    ("record", "arguments", "birth", "running"),
    [
        (WORKER, ("java", "worker.properties"), "777", True),
        (WORKER, ("java", "worker.properties"), "778", False),
        (WORKER, ("sleep", "100"), "777", False),
        (WORKER, (), "777", False),
        ({"pid": 4242, "identity": "worker.properties"}, ("java", "worker.properties"), "1", False),
        ({**WORKER, "birth": None}, ("java", "worker.properties"), "1", True),
        ({"pid": "4242", "birth": None, "identity": "x"}, ("x",), "1", True),
        ({"birth": None, "identity": "x"}, ("x",), "1", False),
        (4242, ("java", f"RUNDIR/{PARITY_RUN}/worker-w.properties"), "1", True),
        (4242, ("java", f"RUNDIR/{PARITY_RUN}/worker-other.properties"), "1", False),
        (4242, ("java",), "1", False),
    ],
)
def test_the_backends_process_check_agrees_with_the_lanes(
    tmp_path, monkeypatch, record, arguments, birth, running
):
    """``worker_processes`` is the backend's copy of ``running_workers``' test: same answers."""
    from workshop_backend import worker_processes

    folder = tmp_path / "03-lab/live" / PARITY_RUN
    arguments = tuple(a.replace("RUNDIR", str(folder.parent)) for a in arguments)
    proc = tmp_path / "proc"
    (proc / "self").mkdir(parents=True)
    (proc / "4242").mkdir()
    fields = ["S", *["0"] * 18, birth, "0"]
    (proc / "4242/stat").write_text("4242 (java) " + " ".join(fields))
    (proc / "4242/cmdline").write_bytes(b"\0".join(a.encode() for a in arguments))
    monkeypatch.setattr(lane, "PROC", proc)
    monkeypatch.setattr(worker_processes, "PROC", proc)
    assert bool(lane._running_among(folder, {"w": record})) is running
    assert worker_processes.workers_running(PARITY_RUN, {"w": record}) is running


REPEATED_SIGTERM_CHILD = STOPPED_FINISH_CHILD.replace(
    "with run.finishing():",
    """saved = run.persist
calls = []


def persist():
    calls.append(1)
    if len(calls) == 2:
        os.kill(os.getpid(), signal.SIGTERM)  # a second SIGTERM lands during the clean-up
    saved()


run.persist = persist
with run.finishing():""",
)


def test_a_second_sigterm_during_the_clean_up_does_not_stop_it(tmp_path):
    (tmp_path / "state.json").write_text("{}")
    child = subprocess.run(  # noqa: S603 - this interpreter and a fixed test program
        [sys.executable, "-c", REPEATED_SIGTERM_CHILD, str(ROOT / "workshop/live"), str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert child.returncode == 143, child.stderr
    assert "finishing_at" not in saved_state(tmp_path)
    assert child.stderr.count("STOP: The command was stopped before it finished.") == 1


def test_the_journal_record_of_a_sigterm_stopped_command_carries_its_stop_reason(tmp_path):
    import signal

    from workshop_backend import run_journal

    run = finishing_run(tmp_path)
    (tmp_path / "state.json").write_text("{}")
    with run_journal.Entry(
        tmp_path, "friday", ["live", "friday", "finish"], locked=False, snapshot=False, live=False
    ) as entry:
        with pytest.raises(SystemExit) as stopped, run.finishing():
            os.kill(os.getpid(), signal.SIGTERM)
        entry.exit_code = stopped.value.code
    (record,) = (tmp_path / "journal").glob("*.json")
    written = json.loads(record.read_text())
    assert written["stop"] == "The command was stopped before it finished."
    assert written["exit_code"] == 143


@contextmanager
def writes_seen():
    """The paths ``Path.write_text`` opens for writing, so a test can tell an in-place write
    (which truncates, and a poll can read empty) from a replace."""
    opened = []
    original = Path.write_text

    def spy(self, *args, **kwargs):
        opened.append(self)
        return original(self, *args, **kwargs)

    with patch.object(Path, "write_text", spy):
        yield opened


def test_begin_replaces_current_txt_rather_than_rewriting_it(tmp_path):
    run = fresh_run(tmp_path)
    first = run.begin()
    pointer = run.base / "current.txt"
    run.state["pids"] = {}
    run.persist()
    with writes_seen() as opened:
        second = run.begin()
    assert pointer not in opened, "an in-place write leaves the file empty for an instant"
    assert pointer.read_text() == second + "\n" and second != first
    assert not [path for path in run.base.iterdir() if path.name.endswith(".tmp")]


def test_freeze_replaces_current_freeze_txt_rather_than_rewriting_it(tmp_path):
    practice = practice_engine()
    folder = lane.lab_dir(tmp_path, "friday")
    folder.mkdir(parents=True)
    (folder / "evaluator.py").write_text(reference_source())
    (folder / "SKILL.md").write_text("# skill\n")
    first = practice.freeze(ROOT, folder, "friday")
    pointer = folder / "current-freeze.txt"
    with writes_seen() as opened:
        second = practice.freeze(ROOT, folder, "friday")
    assert pointer not in opened, "an in-place write leaves the file empty for an instant"
    assert pointer.read_text() == second.name + "\n" and second != first
    assert not [path for path in folder.iterdir() if path.name.endswith(".tmp")]


def test_a_failed_pointer_write_leaves_no_temporary_file(tmp_path):
    run = fresh_run(tmp_path)
    with patch("os.replace", side_effect=OSError("disk full")), pytest.raises(OSError):
        run.begin()
    assert not [path for path in run.base.iterdir() if path.name.endswith(".tmp")]
    practice = practice_engine()
    folder = lane.lab_dir(tmp_path, "midweek")
    folder.mkdir(parents=True)
    (folder / "evaluator.py").write_text(reference_source("midweek"))
    (folder / "SKILL.md").write_text("# skill\n")
    with patch("os.replace", side_effect=OSError("disk full")), pytest.raises(OSError):
        practice.freeze(ROOT, folder, "midweek")
    assert not [path for path in folder.iterdir() if path.name.endswith(".tmp")]
