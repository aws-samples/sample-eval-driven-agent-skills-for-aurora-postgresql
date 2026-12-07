"""The mechanism route: the waterfall from the participant's files, for verified sign-in only."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_workspace_files import REFUSED, build, folder_for, get

REPO = Path(__file__).resolve().parents[2]
RUN = "midweek-20261007T120000Z-1a2b3c4d"


@pytest.fixture
def client(monkeypatch, tmp_path):
    app = build(monkeypatch, tmp_path)
    with TestClient(app) as opened:
        app.state.live_comparisons.participant = tmp_path / "participant"
        yield opened


def incident(folder):
    run = folder / "live" / RUN
    run.mkdir(parents=True)
    (folder / "live/current.txt").write_text(RUN + "\n")
    state = {
        "run_id": RUN,
        "started_at": datetime.now(UTC).isoformat(),
        "pids": {"a": {"pid": 1}},
        "injection_started_at": datetime.now(UTC).isoformat(),
        "incident_established": True,
    }
    (run / "state.json").write_text(json.dumps(state))
    failed = {
        "type": "checkout",
        "outcome": "ERROR",
        "message": "SQLTransientConnectionException: timed out",
        "acquire_ms": 2001.0,
        "total_ms": 2001.2,
        "started_at": datetime.now(UTC).isoformat(),
    }
    (run / "events-b.jsonl").write_text(json.dumps(failed) + "\n")
    return run


@pytest.mark.parametrize(
    "overrides", [{"api_key": None}, {"access": "invalid"}, {"client_id": "local:anonymous"}]
)
def test_the_mechanism_needs_the_verified_participant(client, overrides):
    folder_for(client, "midweek")
    assert get(client, "mechanism", "midweek", **overrides).status_code in {401, 403}


def test_the_mechanism_answers_the_waterfall_of_the_current_run(client):
    incident(folder_for(client, "midweek"))
    answer = get(client, "mechanism", "midweek")
    assert answer.status_code == 200
    view = answer.json()
    assert (view["schema_version"], view["run_id"], view["phase"]) == (
        "mechanism-v1",
        RUN,
        "incident",
    )
    service_b = view["paths"][0]
    assert [hop["state"] for hop in service_b["hops"]] == [
        "ok",
        "failed",
        "failed",
        "skipped",
        "failed",
    ]


def test_before_init_the_mechanism_has_no_run(client):
    view = get(client, "mechanism", "superbowl").json()
    assert (view["phase"], view["run_id"]) == ("none", None)


def test_a_linked_record_file_is_refused(client, tmp_path):
    run = incident(folder_for(client, "midweek"))
    (run / "events-b.jsonl").unlink()
    (tmp_path / "elsewhere.jsonl").write_text("{}\n")
    (run / "events-b.jsonl").symlink_to(tmp_path / "elsewhere.jsonl")
    answer = get(client, "mechanism", "midweek")
    assert (answer.status_code, answer.json()) == (404, REFUSED)


def test_an_unknown_lab_is_not_found(client):
    assert get(client, "mechanism", "saturday").status_code == 404


def test_the_backend_loads_observe_without_the_lanes_on_its_path(tmp_path):
    program = (
        "import pathlib, sys\n"
        "from workshop_backend.workspace_mechanism import observe_module\n"
        "view = observe_module().mechanism_view(pathlib.Path(sys.argv[1]), 'friday')\n"
        "assert view['phase'] == 'none', view\n"
        "assert 'lane' not in sys.modules and 'week_host' not in sys.modules\n"
    )
    result = subprocess.run(  # noqa: S603 - this interpreter and a fixed test program
        [sys.executable, "-c", program, str(tmp_path)],
        capture_output=True,
        text=True,
        cwd=REPO / "backend",
    )
    assert result.returncode == 0, result.stderr


FIXTURE = Path(__file__).with_name("mechanism-views.json")
NOW = datetime(2026, 10, 7, 12, 10, tzinfo=UTC)
STARTED = "2026-10-07T12:00:00+00:00"


FOLDERS = {
    "midweek": "01-midweek-munch",
    "friday": "02-friday-frenzy",
    "superbowl": "03-super-bowl-sunday",
}


def pinned_run(root, lab, state, files, receipt=None):
    run = f"{lab}-20261007T120000Z-1a2b3c4d"
    live = root / FOLDERS[lab] / "live"
    (live / run).mkdir(parents=True)
    (live / "current.txt").write_text(run + "\n")
    body = {"run_id": run, "started_at": STARTED, "pids": {"w": {"pid": 1}}, **state}
    (live / run / "state.json").write_text(json.dumps(body))
    for name, text in files.items():
        (live / run / name).write_text(text)
    if receipt is not None:
        receipt_file = root / FOLDERS[lab] / "live-receipt.json"
        receipt_file.write_text(json.dumps({"run_id": run, **receipt}))


def midweek_rows():
    timeout = {
        "type": "checkout",
        "outcome": "ERROR",
        "version": 1,
        "redundant_set": False,
        "message": "SQLTransientConnectionException: timed out",
        "acquire_ms": 2001.4,
        "total_ms": 2001.6,
        "started_at": "2026-10-07T12:09:59.500Z",
    }
    pinned = timeout | {
        "outcome": "COMMITTED",
        "redundant_set": True,
        "acquire_ms": 0.031,
        "total_ms": 1.2,
        "message": None,
    }
    return timeout, pinned


FRIDAY_PROBE = {
    "started_at": "2026-10-07T12:09:30+00:00",
    "finished_at": "2026-10-07T12:09:55.100000+00:00",
    "outcome": "ERROR",
    "sqlstate": "57014",
}
SUNDAY_WAIT = {"elapsed": 0.0, "probe_queued": False, "probe_ticketed": False}
SUNDAY_PROBE = {
    "at": STARTED,
    "outcome": "COMMITTED",
    "database_rows": 1,
    "tickets": 0,
    "wait": {"samples": [SUNDAY_WAIT]},
}
RECEIPT = {"recovered": True, "mechanical": {"checks": [{"passed": True}] * 15}}
SUNDAY_EVENTS = {"checkout_events": {"checkout": ["events-checkout.jsonl"]}}


def sunday_backlog(committed, tickets):
    """The checkout worker's events, with a failed checkout among them, and the kitchen's state."""
    order = {"type": "checkout", "outcome": "COMMITTED"}
    rows = [{"type": "process_start"}, order | {"outcome": "ERROR"}] + [order] * committed
    return {
        "events-checkout.jsonl": lines(*rows),
        "kitchen-state.json": json.dumps({"status": "IDLE", "tickets_total": tickets}),
    }


def lines(*rows):
    return "".join(json.dumps(row) + "\n" for row in rows)


REPAIRED_AT = "2026-10-07T12:09:58+00:00"
#: Sunday's dead tuples as its lane records them: the healthy window's VACUUM, two VACUUM
#: passes the export held back, the count at the release, and a VACUUM after it, matching the
#: pinned receipt's counts (41,000 at the release, 120 after).
SUNDAY_HELD = {
    "baseline": {"finished_at": "2026-10-07T12:01:00+00:00", "vacuum": {"n_dead_tup": 40}},
    "incident": {
        "established": True,
        "held_passes": [
            {
                "dead_after_churn": 21_400,
                "dead_after_held_vacuum": 21_000,
                "at": "2026-10-07T12:03:00+00:00",
            },
            {
                "dead_after_churn": 32_300,
                "dead_after_held_vacuum": 32_000,
                "at": "2026-10-07T12:03:05+00:00",
            },
        ],
    },
}
SUNDAY_RELEASED = {
    "release": {
        "attempted_at": "2026-10-07T12:07:59+00:00",
        "released_at": "2026-10-07T12:08:00+00:00",
        "dead_at_release": 41_000,
    },
    "vacuum_passes": [
        {
            "released": True,
            "started_at": "2026-10-07T12:09:57+00:00",
            "finished_at": REPAIRED_AT,
            "n_dead_tup": 120,
        }
    ],
}


def write_incidents(root):
    timeout, pinned = midweek_rows()
    pinning = {"pinning_samples": [{"timestamp": STARTED, "value": 24.0}]}
    pinned_run(
        root / "midweek",
        "midweek",
        {"injection_started_at": STARTED, "incident_established": True, "incident": pinning},
        {"events-b.jsonl": lines(timeout), "events-a.jsonl": lines(pinned)},
    )
    pinned_run(
        root / "friday",
        "friday",
        {
            "injected_at": STARTED,
            "incident_established": True,
            "probes": [FRIDAY_PROBE],
            "incident": {"blocker": {"owner": "settlement"}},
        },
        {},
    )
    pinned_run(
        root / "superbowl",
        "superbowl",
        SUNDAY_HELD | SUNDAY_EVENTS | {"probes": [SUNDAY_PROBE]},
        {
            "consumer-state.json": json.dumps({"status": "SCHEMA_MISMATCH"}),
            **sunday_backlog(120, 31),
        },
    )


def write_other_phases(root):
    """A healthy Midweek run, a Friday incident that is starting, a stopped Friday run and a
    recovered Sunday run: the shapes the incident views leave out."""
    _, pinned = midweek_rows()
    healthy = pinned | {"redundant_set": False}
    pinned_run(
        root / "midweek_healthy",
        "midweek",
        {},
        {"events-b.jsonl": lines(healthy), "events-a.jsonl": lines(healthy)},
    )
    pinned_run(
        root / "friday_starting",
        "friday",
        {"injected_at": STARTED, "probes": [FRIDAY_PROBE]},
        {},
    )
    pinned_run(
        root / "friday_stopped",
        "friday",
        {"injected_at": STARTED, "incident_established": True, "pids": {}},
        {},
    )
    ticketed = {**SUNDAY_WAIT, "elapsed": 4.0, "probe_queued": True, "probe_ticketed": True}
    done = SUNDAY_PROBE | {"tickets": 1, "wait": {"samples": [SUNDAY_WAIT, ticketed]}}
    write_repaired(root)
    pinned_run(
        root / "superbowl_recovered",
        "superbowl",
        SUNDAY_HELD | SUNDAY_RELEASED | SUNDAY_EVENTS | {"probes": [done]},
        {"consumer-state.json": json.dumps({"status": "RUNNING"}), **sunday_backlog(169, 170)},
        RECEIPT,
    )


def write_repaired(root):
    """Each lab right after its repair, with only the order from before it: the view draws no
    order, because that order is not the repaired run's. Friday also with a newer order."""
    timeout, pinned = midweek_rows()
    pinned_run(
        root / "midweek_recycled",
        "midweek",
        {
            "injection_started_at": STARTED,
            "incident_established": True,
            "recycled_at": "2026-10-07T12:10:00+00:00",
        },
        {"events-b.jsonl": lines(timeout), "events-a.jsonl": lines(pinned)},
    )
    friday = {
        "injected_at": STARTED,
        "incident_established": True,
        "probes": [FRIDAY_PROBE],
        "incident": {"blocker": {"owner": "settlement"}},
        "recovery": {"released_at": REPAIRED_AT},
    }
    pinned_run(root / "friday_repaired", "friday", friday, {})
    after = FRIDAY_PROBE | {
        "started_at": "2026-10-07T12:09:59+00:00",
        "finished_at": "2026-10-07T12:09:59.400000+00:00",
        "outcome": "COMMITTED",
        "sqlstate": None,
    }
    pinned_run(
        root / "friday_repaired_order", "friday", friday | {"probes": [FRIDAY_PROBE, after]}, {}
    )
    pinned_run(
        root / "friday_recovered",
        "friday",
        friday | {"probes": [FRIDAY_PROBE, after]},
        {},
        RECEIPT,
    )
    pinned_run(
        root / "superbowl_repaired",
        "superbowl",
        SUNDAY_HELD
        | SUNDAY_RELEASED
        | SUNDAY_EVENTS
        | {
            "probes": [SUNDAY_PROBE],
            "authorizations": [{"tool": "resume_consumer", "decision": "ALLOW", "consumed": True}],
        },
        {"consumer-state.json": json.dumps({"status": "RUNNING"}), **sunday_backlog(142, 98)},
    )


PINNED_LABS = {
    "midweek": "midweek",
    "friday": "friday",
    "superbowl": "superbowl",
    "midweek_healthy": "midweek",
    "friday_starting": "friday",
    "friday_stopped": "friday",
    "superbowl_recovered": "superbowl",
    "midweek_recycled": "midweek",
    "friday_repaired": "friday",
    "friday_repaired_order": "friday",
    "friday_recovered": "friday",
    "superbowl_repaired": "superbowl",
}


def pinned_views(root):
    """The labs' incidents, and the other phases' shapes, as the app's tests read them."""
    from workshop_backend.workspace_mechanism import observe_module

    write_incidents(root)
    write_other_phases(root)
    return {
        name: observe_module().mechanism_view(root / name, lab, NOW)
        for name, lab in PINNED_LABS.items()
    }


def test_the_pinned_views_cover_every_phase_shape(tmp_path):
    views = pinned_views(tmp_path)
    assert {(name, v["phase"], v["established"]) for name, v in views.items()} >= {
        ("midweek_healthy", "healthy", False),
        ("friday_starting", "incident", False),
        ("friday_stopped", "none", True),
        ("superbowl_recovered", "recovered", True),
        ("friday_recovered", "recovered", True),
    }
    assert views["superbowl_recovered"]["receipt"] == {
        "recovered": True,
        "checks_passed": 15,
        "checks_total": 15,
    }


def test_sunday_views_carry_the_dead_tuples_their_run_recorded(tmp_path):
    views = pinned_views(tmp_path)
    held = [(item["kind"], item["value"]) for item in views["superbowl"]["series"]["samples"]]
    assert held == [("healthy", 40), ("held", 21_000), ("held", 32_000)]
    assert views["superbowl"]["series"]["rule"] is None
    recovered = views["superbowl_recovered"]["series"]
    assert [item["value"] for item in recovered["samples"]][-2:] == [41_000, 120]
    assert recovered["rule"] == 20_500
    assert all(
        views[name]["series"] is None for name in PINNED_LABS if PINNED_LABS[name] != "superbowl"
    )


def test_sunday_views_count_the_orders_still_without_a_ticket(tmp_path):
    views = pinned_views(tmp_path)
    assert views["superbowl"]["backlog"] == {"committed": 120, "ticketed": 31}
    assert views["superbowl_repaired"]["backlog"] == {"committed": 142, "ticketed": 98}
    assert views["superbowl_recovered"]["backlog"] == {"committed": 169, "ticketed": 170}
    assert all(
        views[name]["backlog"] is None for name in PINNED_LABS if PINNED_LABS[name] != "superbowl"
    )


def test_the_backlog_counts_only_what_the_worker_appended_since_the_last_read(tmp_path):
    from workshop_backend.workspace_mechanism import observe_module

    observe = observe_module()
    order = json.dumps({"type": "checkout", "outcome": "COMMITTED"}) + "\n"
    pinned_run(tmp_path, "superbowl", SUNDAY_HELD | SUNDAY_EVENTS, sunday_backlog(3, 0))
    (events,) = tmp_path.glob("*/live/*/events-checkout.jsonl")

    def committed():
        return observe.mechanism_view(tmp_path, "superbowl", NOW)["backlog"]["committed"]

    assert committed() == 3
    with events.open("a") as stream:
        stream.write(order * 2 + order[:20])
    assert committed() == 5, "a torn last line waits for the rest"
    key = (events.stat().st_dev, events.parent.stat().st_ino, events.stat().st_ino, events.name)
    tally = observe.TALLIES[key]
    assert tally.offset == events.stat().st_size - 20, "the next read starts at the torn line"
    with events.open("a") as stream:
        stream.write(order[20:])
    assert committed() == 6
    replaced = events.with_name("replacement")
    replaced.write_text(order)
    replaced.replace(events)
    assert committed() == 1, "a file replaced in place is counted afresh"
    inode = events.stat().st_ino
    other = json.dumps({"type": "process_start", "run_id": "another"}) + "\n"
    events.write_text(other + order * 9)
    assert events.stat().st_ino == inode
    assert committed() == 9, "the same inode starting differently is counted afresh"


def test_the_backlog_is_unknown_without_a_count_and_refuses_a_link(tmp_path):
    from workshop_backend.workspace_mechanism import observe_module

    observe = observe_module()
    pinned_run(tmp_path / "unlisted", "superbowl", SUNDAY_HELD, sunday_backlog(500, 400))
    assert observe.mechanism_view(tmp_path / "unlisted", "superbowl", NOW)["backlog"] is None
    odd = SUNDAY_HELD | {"checkout_events": {"checkout": ["../state.json"]}}
    pinned_run(tmp_path / "odd", "superbowl", odd, sunday_backlog(5, 4))
    assert observe.mechanism_view(tmp_path / "odd", "superbowl", NOW)["backlog"] is None
    pinned_run(tmp_path / "unstarted", "superbowl", SUNDAY_HELD | SUNDAY_EVENTS, {})
    assert observe.mechanism_view(tmp_path / "unstarted", "superbowl", NOW)["backlog"] is None
    pinned_run(tmp_path / "linked", "superbowl", SUNDAY_HELD | SUNDAY_EVENTS, sunday_backlog(5, 4))
    (events,) = (tmp_path / "linked").glob("*/live/*/events-checkout.jsonl")
    os.link(events, events.with_name("copy.jsonl"))
    with pytest.raises(observe.Linked):
        observe.mechanism_view(tmp_path / "linked", "superbowl", NOW)


def test_a_repaired_run_draws_no_order_from_before_its_repair(tmp_path):
    views = pinned_views(tmp_path)
    for name in ("midweek_recycled", "friday_repaired", "superbowl_repaired"):
        view = views[name]
        assert view["phase"] == "not_proven", name
        for drawn in view["paths"]:
            assert (drawn["order"], drawn["hops"]) == (None, []), f"{name}: {drawn['id']}"
    (newer,) = views["friday_repaired_order"]["paths"]
    assert newer["order"] == {"at": "2026-10-07T12:09:59+00:00", "outcome": "COMMITTED"}
    assert newer["hops"], "an order after the repair is drawn"


def slot_stalled(tmp_path, consumer, incident=None):
    """The slot hop's ``stalled`` fact for a Sunday run with this consumer and incident."""
    from workshop_backend.workspace_mechanism import observe_module

    held = SUNDAY_HELD | ({"incident": incident} if incident is not None else {})
    pinned_run(
        tmp_path,
        "superbowl",
        held | SUNDAY_EVENTS | {"probes": [SUNDAY_PROBE]},
        {"consumer-state.json": json.dumps({"status": consumer}), **sunday_backlog(120, 31)},
    )
    view = observe_module().mechanism_view(tmp_path, "superbowl", NOW)
    (slot,) = [hop for hop in view["paths"][0]["hops"] if hop["id"] == "slot_recorded"]
    return slot["facts"]["stalled"]


@pytest.mark.parametrize(
    ("consumer", "incident", "stalled"),
    [
        ("SCHEMA_MISMATCH", None, True),
        ("UNAVAILABLE", None, True),
        ("UNCERTAIN", None, False),
        ("ADVANCED", None, False),
        # The slot's position was not yet seen unchanged: the incident is still forming.
        ("SCHEMA_MISMATCH", {"established": False, "held_passes": []}, False),
        ("SCHEMA_MISMATCH", {"held_passes": []}, False),
    ],
)
def test_a_slot_stall_needs_a_stuck_owner_and_an_established_incident(
    tmp_path, consumer, incident, stalled
):
    assert slot_stalled(tmp_path, consumer, incident) is stalled


def test_a_consumer_that_faults_again_after_the_repair_is_not_a_slot_stall(tmp_path):
    """The established stall was seen before the repair; a later fault says nothing of the slot."""
    from workshop_backend.workspace_mechanism import observe_module

    newer = SUNDAY_PROBE | {"at": "2026-10-07T12:09:59+00:00"}
    resumed = [{"tool": "resume_consumer", "decision": "ALLOW", "consumed": True}]
    pinned_run(
        tmp_path,
        "superbowl",
        SUNDAY_HELD
        | SUNDAY_RELEASED
        | SUNDAY_EVENTS
        | {"probes": [newer], "authorizations": resumed},
        {"consumer-state.json": json.dumps({"status": "UNAVAILABLE"}), **sunday_backlog(142, 98)},
    )
    view = observe_module().mechanism_view(tmp_path, "superbowl", NOW)
    assert view["phase"] == "not_proven"
    (slot,) = [hop for hop in view["paths"][0]["hops"] if hop["id"] == "slot_recorded"]
    assert slot["facts"]["stalled"] is False


def test_the_pinned_views_are_what_observe_writes(tmp_path):
    written = json.dumps(pinned_views(tmp_path), indent=2) + "\n"
    if os.environ.get("DAT432_WRITE_MECHANISM_FIXTURE") == "1":
        FIXTURE.write_text(written, encoding="utf-8")
    assert FIXTURE.read_text(encoding="utf-8") == written, (
        "rewrite with DAT432_WRITE_MECHANISM_FIXTURE=1 and review the diff"
    )


def test_a_stuck_consumer_is_still_a_slot_stall_after_the_export_is_released_first(tmp_path):
    """Releasing the horizon before the consumer's resume moves the phase on, but the consumer
    still delivers nothing and the slot the lane saw frozen has not moved."""
    from workshop_backend.workspace_mechanism import observe_module

    pinned_run(
        tmp_path,
        "superbowl",
        SUNDAY_HELD | SUNDAY_RELEASED | SUNDAY_EVENTS | {"probes": [SUNDAY_PROBE]},
        {
            "consumer-state.json": json.dumps({"status": "SCHEMA_MISMATCH"}),
            **sunday_backlog(120, 31),
        },
    )
    view = observe_module().mechanism_view(tmp_path, "superbowl", NOW)
    assert view["phase"] != "incident", "the release moved the phase on"
    (slot,) = [hop for hop in view["paths"][0]["hops"] if hop["id"] == "slot_recorded"]
    assert slot["facts"]["stalled"] is True
