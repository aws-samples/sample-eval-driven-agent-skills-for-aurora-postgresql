"""The request waterfall: one tagged order's hops per lab and phase, from files alone."""

import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import observe  # noqa: E402
from workshop_backend.workspace_files import Refused  # noqa: E402

NOW = datetime(2026, 10, 7, 12, 10, tzinfo=UTC)
STARTED = (NOW - timedelta(minutes=10)).isoformat()
RUNS = {
    "midweek": "midweek-20261007T120000Z-1a2b3c4d",
    "friday": "friday-20261007T120000Z-1a2b3c4d",
    "superbowl": "superbowl-20261007T120000Z-1a2b3c4d",
}
FOLDERS = {
    "midweek": "01-midweek-munch",
    "friday": "02-friday-frenzy",
    "superbowl": "03-super-bowl-sunday",
}
TIMEOUT = (
    "SQLTransientConnectionException: checkout-service - Connection is not available, "
    "request timed out after 2001ms (total=8, active=8, idle=0, waiting=13) /workshop/.env"
)


def run_folder(workspace, lab, **state):
    """A lab's current run with ``state`` and live workers, as the lane writes it."""
    base = workspace / FOLDERS[lab] / "live"
    folder = base / RUNS[lab]
    folder.mkdir(parents=True)
    (base / "current.txt").write_text(RUNS[lab] + "\n")
    record = {"run_id": RUNS[lab], "started_at": STARTED, "pids": {"w": {"pid": 1}}, **state}
    (folder / "state.json").write_text(json.dumps(record))
    return folder


def checkout(outcome="COMMITTED", version=0, redundant=False, acquire=0.022, total=0.95):
    row = {
        "type": "checkout",
        "service": "checkout-service",
        "order_id": "midweek-order",
        "version": version,
        "redundant_set": redundant,
        "started_at": "2026-10-07T12:09:59.500Z",
        "outcome": outcome,
        "acquire_ms": acquire,
        "total_ms": total,
        "finished_at": "2026-10-07T12:10:00Z",
    }
    if outcome == "ERROR":
        row.update(sqlstate="null", message=TIMEOUT)
    return row


def events(folder, name, *rows):
    lines = [json.dumps({"type": "process_start", "run_id": "x"})] + [json.dumps(r) for r in rows]
    (folder / f"events-{name}.jsonl").write_text("\n".join(lines) + "\n")


def states(path):
    return [item["state"] for item in path["hops"]]


def hop(path, hop_id):
    return next(item for item in path["hops"] if item["id"] == hop_id)


def view(workspace, lab):
    return observe.mechanism_view(workspace, lab, NOW)


INCIDENT = {
    "injection_started_at": STARTED,
    "incident_established": True,
    "incident": {"pinning_samples": [{"timestamp": STARTED, "value": 24.0}]},
}


def test_without_a_lab_folder_or_run_there_is_no_phase_and_no_hops(tmp_path):
    for lab in observe.PATHS:
        answer = view(tmp_path, lab)
        assert (answer["phase"], answer["run_id"], answer["receipt"]) == ("none", None, None)
        assert all(path["hops"] == [] and path["order"] is None for path in answer["paths"])
    assert [path["id"] for path in view(tmp_path, "midweek")["paths"]] == ["b", "a"]


def test_midweek_healthy_hops_carry_the_services_own_times(tmp_path):
    folder = run_folder(tmp_path, "midweek")
    events(folder, "b", checkout())
    events(folder, "a", checkout())
    answer = view(tmp_path, "midweek")
    b = answer["paths"][0]
    assert answer["phase"] == "healthy"
    assert states(b) == ["ok"] * 5
    assert (hop(b, "pool_wait")["ms"], hop(b, "pool_wait")["scope"]) == (0.022, "hop")
    assert hop(b, "commit")["ms"] == pytest.approx(0.928)
    assert hop(b, "proxy_borrow")["ms"] is None, "no borrow time is recorded per order"
    assert b["order"] == {"at": "2026-10-07T12:09:59.500000+00:00", "outcome": "COMMITTED"}


def test_midweek_incident_fails_service_b_at_the_pool_while_service_a_looks_healthy(tmp_path):
    folder = run_folder(tmp_path, "midweek", **INCIDENT)
    events(folder, "b", checkout(), checkout("ERROR", 1, acquire=2001.4, total=2001.6))
    events(folder, "a", checkout("COMMITTED", 1, redundant=True))
    answer = view(tmp_path, "midweek")
    b, a = answer["paths"]
    assert (answer["phase"], answer["established"]) == ("incident", True)
    assert states(b) == ["ok", "failed", "failed", "skipped", "failed"]
    assert (hop(b, "pool_wait")["ms"], hop(b, "pool_wait")["facts"]) == (
        2001.4,
        {"timeout_ms": 2000},
    )
    assert hop(b, "proxy_borrow")["facts"] == {"pinned": 24.0, "pinned_session": False}
    assert hop(b, "commit")["ms"] is None
    assert states(a) == ["ok", "ok", "warn", "ok", "ok"]
    assert "/workshop" not in json.dumps(answer), "free text from the record never leaves"


def test_a_midweek_order_that_failed_after_its_connection_fails_at_the_commit(tmp_path):
    folder = run_folder(tmp_path, "midweek", **INCIDENT)
    late = checkout("ERROR", 1, acquire=0.04, total=5001.0)
    late.update(sqlstate="57014", message="PSQLException: ERROR: canceling statement")
    events(folder, "b", late)
    (b, _) = view(tmp_path, "midweek")["paths"]
    assert states(b) == ["ok", "ok", "ok", "failed", "failed"]
    assert hop(b, "commit")["ms"] == pytest.approx(5000.96)
    assert hop(b, "commit")["facts"] == {"sqlstate": "57014"}


def test_a_proxy_borrow_timeout_fails_at_the_proxy_and_never_reaches_aurora(tmp_path):
    """RDS Proxy's own refusal, as the event's workers recorded it on 11 October 2026: the pool
    hands over a connection at once, then the Proxy lends no backend for 10 seconds."""
    folder = run_folder(tmp_path, "midweek", **INCIDENT)
    refused = checkout("ERROR", 1, redundant=True, acquire=0.038, total=10003.04)
    refused.update(
        sqlstate="08000",
        message="PSQLException: ERROR: Timed-out waiting to acquire database connection.",
    )
    events(folder, "a", refused)
    (_, a) = view(tmp_path, "midweek")["paths"]
    assert states(a) == ["ok", "ok", "failed", "skipped", "failed"]
    assert (hop(a, "proxy_borrow")["ms"], hop(a, "proxy_borrow")["scope"]) == (
        pytest.approx(10003.0),
        "hop",
    )
    assert hop(a, "commit")["ms"] is None


def test_midweek_fix_saved_waits_for_both_services_on_the_fixed_version(tmp_path):
    folder = run_folder(tmp_path, "midweek", **INCIDENT)
    events(folder, "b", checkout("ERROR", 2, acquire=2000.9, total=2001.0))
    events(folder, "a", checkout("COMMITTED", 1, redundant=True))
    assert view(tmp_path, "midweek")["phase"] == "incident", "service A still runs the SET"
    events(folder, "a", checkout("COMMITTED", 2, redundant=False))
    answer = view(tmp_path, "midweek")
    assert answer["phase"] == "fix_saved"
    assert hop(answer["paths"][0], "confirmed")["state"] == "failed"


def test_midweek_recycled_orders_are_done_but_not_proven_until_the_receipt(tmp_path):
    folder = run_folder(tmp_path, "midweek", recycled_at=STARTED, **INCIDENT)
    events(folder, "b", checkout("COMMITTED", 2))
    events(folder, "a", checkout("COMMITTED", 2))
    answer = view(tmp_path, "midweek")
    assert answer["phase"] == "not_proven"
    assert hop(answer["paths"][0], "confirmed")["state"] == "warn"
    earlier = {"run_id": "midweek-20261006T120000Z-0f0f0f0f", "recovered": True}
    (tmp_path / FOLDERS["midweek"] / "live-receipt.json").write_text(json.dumps(earlier))
    answer = view(tmp_path, "midweek")
    assert (answer["phase"], answer["receipt"]) == ("not_proven", None), "another run's receipt"
    receipt = {
        "run_id": RUNS["midweek"],
        "recovered": True,
        "mechanical": {"checks": [{"id": "a", "passed": True}, {"id": "b", "passed": True}]},
    }
    (tmp_path / FOLDERS["midweek"] / "live-receipt.json").write_text(json.dumps(receipt))
    answer = view(tmp_path, "midweek")
    assert answer["phase"] == "recovered"
    assert answer["receipt"] == {"recovered": True, "checks_passed": 2, "checks_total": 2}
    assert hop(answer["paths"][0], "confirmed")["state"] == "ok"


def friday_probe(outcome, seconds, sqlstate=None):
    begun = NOW - timedelta(seconds=seconds + 5)
    probe = {
        "order_id": "friday-order",
        "phase": "manual",
        "started_at": begun.isoformat(),
        "finished_at": (begun + timedelta(seconds=seconds)).isoformat(),
        "outcome": outcome,
    }
    return probe | ({"sqlstate": sqlstate} if sqlstate else {})


FRIDAY_INCIDENT = {
    "injected_at": STARTED,
    "incident_established": True,
    "incident": {"blocker": {"owner": "settlement", "worker_run": "settlement-1a2b3c4d"}},
}


def test_friday_incident_puts_the_whole_order_on_the_row_update_behind_the_payout_job(tmp_path):
    run_folder(tmp_path, "friday", probes=[friday_probe("ERROR", 25.1, "57014")], **FRIDAY_INCIDENT)
    answer = view(tmp_path, "friday")
    (order,) = answer["paths"]
    assert answer["phase"] == "incident"
    assert states(order) == ["ok", "failed", "skipped", "failed"]
    update = hop(order, "update_row")
    assert (update["ms"], update["scope"]) == (25100.0, "order")
    assert update["facts"] == {
        "sqlstate": "57014",
        "blocker": "payout-job:weekly",
        "released": False,
    }


def test_friday_phases_follow_the_consumed_permit_and_the_observed_release(tmp_path):
    denied = {"tool": "terminate_backend", "decision": "DENIED", "consumed": False}
    unused = {"tool": "request_checkpoint", "decision": "ALLOW", "consumed": False}
    allowed = {"tool": "request_checkpoint", "decision": "ALLOW", "consumed": True}
    folder = run_folder(
        tmp_path,
        "friday",
        probes=[friday_probe("ERROR", 25.0, "57014")],
        authorizations=[denied, unused],
        **FRIDAY_INCIDENT,
    )
    assert view(tmp_path, "friday")["phase"] == "incident", "no consumed permit, no fix"
    state = json.loads((folder / "state.json").read_text())
    state["authorizations"].append(allowed)
    (folder / "state.json").write_text(json.dumps(state))
    assert view(tmp_path, "friday")["phase"] == "fix_saved"
    state["recovery"] = {"control": "request_checkpoint", "released_at": STARTED}
    state["probes"].append(friday_probe("COMMITTED", 0.4))
    (folder / "state.json").write_text(json.dumps(state))
    answer = view(tmp_path, "friday")
    (order,) = answer["paths"]
    assert answer["phase"] == "not_proven"
    assert states(order) == ["ok", "ok", "ok", "warn"]
    assert (hop(order, "confirmed")["ms"], hop(order, "confirmed")["scope"]) == (400.0, "order")


def sunday_probe(samples, tickets):
    return {
        "order_id": "superbowl-order",
        "at": STARTED,
        "outcome": "COMMITTED",
        "database_rows": 1,
        "tickets": tickets,
        "wait": {"cap_seconds": 480, "stopped_because": "x", "samples": samples},
    }


def sample(elapsed, queued, ticketed):
    return {"elapsed": elapsed, "probe_queued": queued, "probe_ticketed": ticketed}


def owner(folder, name, status):
    (folder / f"{name}-state.json").write_text(json.dumps({"status": status}))


def test_sunday_incident_commits_and_keeps_the_change_but_never_reaches_the_kitchen(tmp_path):
    probe = sunday_probe([sample(0.0, False, False), sample(30.1, False, False)], 0)
    folder = run_folder(tmp_path, "superbowl", probes=[probe], incident={"established": True})
    owner(folder, "consumer", "SCHEMA_MISMATCH")
    owner(folder, "kitchen", "IDLE")
    answer = view(tmp_path, "superbowl")
    (order,) = answer["paths"]
    assert (answer["phase"], answer["established"]) == ("incident", True)
    assert states(order) == ["ok", "ok", "failed", "skipped"]
    assert hop(order, "slot_recorded")["facts"] == {"stalled": True}
    assert hop(order, "forwarded")["facts"] == {"consumer_status": "SCHEMA_MISMATCH"}


def test_sunday_phases_need_every_repair_step_and_a_stopped_kitchen_resumed(tmp_path):
    def allow(tool):
        return {"tool": tool, "decision": "ALLOW", "consumed": True}

    probe = sunday_probe(
        [sample(0.0, False, False), sample(2.0, True, False), sample(4.5, True, True)], 1
    )
    incident = {"established": True, "kitchen_stopped": True}
    folder = run_folder(
        tmp_path, "superbowl", probes=[probe], incident=incident,
        authorizations=[allow("resume_consumer")],
    )  # fmt: skip
    owner(folder, "consumer", "RESUMED")
    assert view(tmp_path, "superbowl")["phase"] == "fix_saved"
    state = json.loads((folder / "state.json").read_text())
    state["release"] = {"released_at": STARTED}
    state["vacuum_passes"] = [{"released": True, "n_dead_tup": 10}]
    (folder / "state.json").write_text(json.dumps(state))
    assert view(tmp_path, "superbowl")["phase"] == "fix_saved", "the kitchen is still stopped"
    state["authorizations"].append(allow("resume_kitchen"))
    (folder / "state.json").write_text(json.dumps(state))
    answer = view(tmp_path, "superbowl")
    (order,) = answer["paths"]
    assert answer["phase"] == "not_proven"
    assert states(order) == ["ok", "ok", "ok", "warn"]
    assert (hop(order, "forwarded")["ms"], hop(order, "ticket")["ms"]) == (2000.0, 2500.0)


def at(minutes):
    return (NOW - timedelta(minutes=minutes)).isoformat()


def held(dead, minutes):
    return {"dead_after_churn": dead + 500, "dead_after_held_vacuum": dead, "at": at(minutes)}


def vacuum_pass(dead, minutes):
    return {"started_at": at(minutes + 0.1), "finished_at": at(minutes), "n_dead_tup": dead}


def test_sunday_draws_the_dead_tuples_its_run_recorded_against_finish_rule(tmp_path):
    run_folder(
        tmp_path,
        "superbowl",
        baseline={"finished_at": at(9), "vacuum": {"n_dead_tup": 40}},
        incident={"established": True, "held_passes": [held(10_000 * n, 9 - n / 2) for n in
                  range(1, 5)]},
        release={"attempted_at": at(4), "released_at": at(3.9), "dead_at_release": 41_001},
        vacuum_passes=[vacuum_pass(41_200, 5), vacuum_pass(9_000, 3.5), vacuum_pass(120, 3)],
    )  # fmt: skip
    series = view(tmp_path, "superbowl")["series"]
    assert [(item["kind"], item["value"]) for item in series["samples"]] == [
        ("healthy", 40),
        ("held", 30_000),
        ("held", 40_000),
        ("held", 41_200),
        ("release", 41_001),
        ("after", 9_000),
        ("after", 120),
    ], "the newest three VACUUM passes before the release, a vacuum run early among them"
    assert series["samples"][0]["at"] == at(9)
    assert (series["id"], series["rule"]) == ("dead_tuples", 20_500)


def test_a_dead_tuple_count_the_run_did_not_record_is_left_out_not_guessed(tmp_path):
    run_folder(
        tmp_path,
        "superbowl",
        baseline={"finished_at": at(9), "vacuum": {"n_dead_tup": None}},
        incident={"held_passes": [held(-1, 8), {"dead_after_held_vacuum": True, "at": at(7)},
                                  {"dead_after_held_vacuum": 1.5}, {"dead_after_held_vacuum": 7}]},
        vacuum_passes=[{"finished_at": at(5), "n_dead_tup": 9}],
    )  # fmt: skip
    series = view(tmp_path, "superbowl")["series"]
    assert series["samples"] == [
        {"kind": "held", "at": None, "value": 7},
        {"kind": "held", "at": at(5), "value": 9},
    ], "no release yet: a vacuum pass counts as held, and there is no rule"
    assert series["rule"] is None


def test_only_sunday_carries_a_series_and_only_with_a_sample(tmp_path):
    for lab in ("midweek", "friday"):
        run_folder(tmp_path / lab, lab, **INCIDENT)
        assert view(tmp_path / lab, lab)["series"] is None
    run_folder(tmp_path / "superbowl", "superbowl", incident={"established": True})
    assert view(tmp_path / "superbowl", "superbowl")["series"] is None
    assert view(tmp_path / "none", "superbowl")["series"] is None


def test_a_hop_seen_at_the_first_sample_has_no_bar(tmp_path):
    probe = sunday_probe([sample(0.0, True, True)], 1)
    run_folder(tmp_path, "superbowl", probes=[probe])
    (order,) = view(tmp_path, "superbowl")["paths"]
    assert [item["ms"] for item in order["hops"]] == [None, None, None, None]
    assert all(item["scope"] is None for item in order["hops"])


def test_only_the_tail_of_a_long_record_file_is_read_and_a_torn_line_is_skipped(tmp_path):
    folder = run_folder(tmp_path, "midweek")
    old = json.dumps(checkout("ERROR", 0, acquire=2000.5, total=2000.6)) + "\n"
    newest = json.dumps(checkout("COMMITTED", 0, acquire=0.031, total=1.0)) + "\n"
    (folder / "events-b.jsonl").write_text(
        old * (observe.TAIL_BYTES // len(old) + 50) + newest + '{"type": "checkout", "outc'
    )
    events(folder, "a", checkout())
    (b, _) = view(tmp_path, "midweek")["paths"]
    assert hop(b, "pool_wait")["ms"] == 0.031


@pytest.mark.parametrize("link", ["symbolic", "hard"])
@pytest.mark.parametrize("target", ["events-b.jsonl", "consumer-state.json"])
def test_a_linked_record_file_refuses_the_whole_view(tmp_path, target, link):
    lab = "midweek" if target.startswith("events") else "superbowl"
    folder = run_folder(tmp_path, lab)
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(checkout()) + "\n")
    if link == "symbolic":
        (folder / target).symlink_to(outside)
    else:
        os.link(outside, folder / target)
    with pytest.raises(Refused):
        view(tmp_path, lab)


def tree(root):
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    } | {"mtimes": [os.stat(p).st_mtime_ns for p in sorted(root.rglob("*"))]}


def test_reading_the_waterfall_writes_nothing(tmp_path):
    folder = run_folder(tmp_path, "midweek", **INCIDENT)
    events(folder, "b", checkout("ERROR", 1, acquire=2001.0, total=2001.1))
    events(folder, "a", checkout("COMMITTED", 1, redundant=True))
    before = tree(tmp_path)
    for lab in observe.PATHS:
        view(tmp_path, lab)
    assert tree(tmp_path) == before


def test_the_copied_constants_match_the_lanes():
    worker = (ROOT / "experiments/scenarios/live-midweek/MidweekWorker.java").read_text()
    assert re.search(r"setConnectionTimeout\((\d+)\)", worker)[1] == str(observe.HIKARI_TIMEOUT_MS)
    import friday_eta
    import friday_settlement
    import midweek_runtime
    import superbowl_evidence

    assert observe.BLOCKERS == {
        "settlement": friday_settlement.APPLICATION,
        "eta": friday_eta.APPLICATION,
    }
    assert observe.STUCK == superbowl_evidence.STUCK
    assert observe.MIN_RECLAIMED_FRACTION == superbowl_evidence.MIN_RECLAIMED_FRACTION
    assert observe.MIDWEEK_FIXED_VERSION == midweek_runtime.VERSION


@pytest.mark.parametrize("ending", ["stopped", "expired"])
def test_a_run_with_no_workers_and_no_receipt_names_no_phase(tmp_path, ending):
    """After Reset the run, or past the worker lifetime, nothing is running."""
    state = {"injection_started_at": STARTED}
    if ending == "stopped":
        state["pids"] = {}
    else:
        state["started_at"] = (NOW - timedelta(hours=5)).isoformat()
    folder = run_folder(tmp_path, "midweek", **state)
    events(folder, "b", checkout("COMMITTED", 1))
    answer = view(tmp_path, "midweek")
    assert answer["phase"] == "none"
    assert all(item["hops"] == [] and item["order"] is None for item in answer["paths"])


def test_a_hop_shorter_than_a_microsecond_keeps_no_time_instead_of_a_zero():
    assert observe.hop("commit", "ok", 0.0004)["ms"] is None
    assert observe.hop("commit", "ok", 0.0005)["ms"] == 0.001


def test_the_midweek_record_fields_are_the_ones_the_worker_writes():
    worker = (ROOT / "experiments/scenarios/live-midweek/MidweekWorker.java").read_text()
    literals = [
        '"checkout"',
        '"version"',
        '"redundant_set"',
        '"acquire_ms"',
        '"total_ms"',
        '"message"',
        'e.getClass().getSimpleName() + ": " + e.getMessage()',
    ]
    for literal in literals:
        assert literal in worker, literal
