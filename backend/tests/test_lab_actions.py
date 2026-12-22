"""The lab action relay: the registry's rules, retries, ambiguity and journal-built answers.

Commands are controlled stand-ins that write what the CLI writes (the run's state and one
journal record naming the request), except the last test, which runs the real CLI for a
command that needs no AWS. No test reaches AWS.
"""

import asyncio
import dataclasses
import json
import os
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_workspace_files import build, headers
from workshop_backend import lab_actions as actions
from workshop_backend import run_journal
from workshop_backend.lab_names import shown_lab

RUN = "friday-20261001T120000Z-12345678"
REASON = "The reserved check failed; keep the failure visible."


@pytest.fixture
def client(monkeypatch, tmp_path):
    app = build(monkeypatch, tmp_path)
    monkeypatch.setattr(actions, "enabled", lambda lab: True)
    with TestClient(app) as opened:
        app.state.live_comparisons.participant = tmp_path / "my-work"
        yield opened


def root_of(client):
    return client.app.state.live_comparisons.participant


def lab_folder(client, lab="friday"):
    folder = root_of(client) / actions.LANE_LAB_FOLDER[lab]
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def seed(client, lab="friday", *, incident=True, probes=None):
    run = RUN.replace("friday", lab)
    folder = lab_folder(client, lab) / "live"
    (folder / run).mkdir(parents=True, exist_ok=True)
    (folder / "current.txt").write_text(run)
    state = {
        "run_id": run,
        "started_at": datetime.now(UTC).isoformat(),
        "pids": {"a": 123},
        "incident_established": incident,
        "probes": probes or [],
    }
    (folder / run / "state.json").write_text(json.dumps(state))
    return folder / run / "state.json", state


def journal(root, job, code, **fields):
    """What the CLI writes for a relay request: one journal record naming its request ID."""
    folder = root / actions.LANE_LAB_FOLDER[job["lab"]]
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now(UTC).isoformat()
    record = {
        "schema_version": run_journal.SCHEMA,
        "lab": job["lab"],
        "request_id": job["request_id"],
        "argv": list(actions.REGISTRY[job["lab"]][job["action"]].argv),
        "locked": True,
        "started_at": now,
        "finished_at": now,
        "exit_code": code,
        "outcome": run_journal.OUTCOMES.get(code, "failed"),
        "stop": None,
        "policy_refusal": None,
        "summary": {},
        "files": [],
        "files_omitted": 0,
        "policy": [],
        "run_id": None,
        **fields,
    }
    return run_journal.write_record(folder / run_journal.JOURNAL, record)


def stand_in(monkeypatch, effect=None, code=0, reason=None, stop=None):
    """Replace the subprocess with ``effect`` and the journal record the CLI would write."""
    calls = []

    async def run(self, root, job, params):
        calls.append((job["action"], dict(params)))
        if effect is not None:
            effect(root, job)
        journal(root, job, code, stop=stop)
        return actions.CommandOutcome(code, reason)

    monkeypatch.setattr(actions.LabActions, "run_command", run)
    return calls


def post(
    client,
    *,
    action="live-checkout",
    run=RUN,
    request_id=None,
    lab="friday",
    params=None,
    require_idle=False,
    **overrides,
):
    return client.post(
        f"/agenteats/workspace/{lab}/actions",
        headers=headers(**overrides),
        json={
            "action": action,
            "expected_run_id": run,
            "request_id": request_id or str(uuid4()),
            "params": params or {},
            **({"require_idle": True} if require_idle else {}),
        },
    )


def poll(client, path, attempts=300):
    for _ in range(attempts):
        answer = client.get(path, headers=headers())
        if answer.status_code == 409:
            # An atomic replacement can unlink the old inode between open and fstat; the
            # confined reader refuses that transient read, so poll a fresh observation.
            time.sleep(0.01)
            continue
        assert answer.status_code == 200, answer.text
        yield answer.json()
        time.sleep(0.01)
    pytest.fail("The test command did not finish")


def wait_customer(client, lab="friday"):
    for value in poll(client, f"/agenteats/workspace/{lab}/customer"):
        if value["job"] and value["job"]["status"] != "running":
            return value


def wait_action(client, request_id, lab="friday", attempts=300):
    for value in poll(client, f"/agenteats/workspace/{lab}/actions/{request_id}", attempts):
        if value["status"] != "running":
            return value


def stored(name, **fields):
    """A request record exactly as ``LabActions`` writes it."""
    record = {
        "request_id": name,
        "lab": "friday",
        "action": "live-inject",
        "expected_run_id": RUN,
        "params_sha256": actions.params_digest({}),
        "status": "running",
        "checkout": None,
        "reason": None,
        "started_at": None,
        "finished_at": None,
        "journal": None,
    }
    return {**record, **fields}


def test_shutdown_awaits_a_cancelled_action():
    async def shutdown():
        started, cleaned_up = asyncio.Event(), asyncio.Event()

        async def command():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaned_up.set()

        service = actions.LabActions()
        task = asyncio.create_task(command())
        service.tasks.add(task)
        await started.wait()
        await service.close()
        assert task.done() and task.cancelled() and cleaned_up.is_set()

    asyncio.run(shutdown())


@pytest.mark.parametrize(
    "overrides", [{"api_key": None}, {"access": "invalid"}, {"client_id": "local:anonymous"}]
)
def test_reads_and_actions_require_verified_sign_in(client, overrides, monkeypatch):
    calls = stand_in(monkeypatch)
    request = str(uuid4())
    for path in (
        "/agenteats/workspace/friday/customer",
        f"/agenteats/workspace/friday/actions/{request}",
    ):
        assert client.get(path, headers=headers(**overrides)).status_code in {401, 403}
    assert post(client, request_id=request, **overrides).status_code in {401, 403}
    assert calls == []
    assert not root_of(client).exists()


def test_an_isolated_host_is_required(client, monkeypatch):
    monkeypatch.setenv("WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT", "0")
    assert post(client).status_code == 403


@pytest.mark.parametrize(
    "action",
    [
        "solution-only-evaluator",
        "live-terminate",
        "checkout",
        "live-checkout; pwd",
        "LIVE-START",
        "live-configure",
    ],
)
def test_an_unregistered_action_is_refused_before_anything_is_recorded(client, monkeypatch, action):
    calls = stand_in(monkeypatch)
    seed(client)
    assert post(client, action=action).status_code == 422
    assert calls == []
    assert not (root_of(client) / actions.STORE).exists()


def test_the_run_must_be_the_one_seen_and_in_a_state_the_action_starts_from(client, monkeypatch):
    calls = stand_in(monkeypatch)
    seed(client)
    started = post(client, action="live-start")
    assert (started.status_code, started.json()["detail"]) == (
        409,
        "Inspect the current run before this action",
    )
    changed = post(client, run=RUN.replace("12345678", "abcdef12"))
    assert (changed.status_code, changed.json()["detail"]) == (409, "The current run changed")
    assert post(client, run=RUN.replace("friday", "midweek")).status_code == 422
    assert post(client, lab="saturday").status_code == 404
    unbound = post(client, action="lint")
    assert (unbound.status_code, unbound.json()["detail"]) == (
        422,
        "This action takes no expected run",
    )
    seed(client, incident=False)
    assert post(client, action="live-checkpoint").status_code == 409, "owner controls need it"
    assert calls == []


def test_the_host_gate_refuses_live_actions_only(client, monkeypatch):
    calls = stand_in(monkeypatch, code=1)
    seed(client)
    monkeypatch.setattr(actions, "enabled", lambda lab: False)
    refused = post(client)
    assert (refused.status_code, refused.json()["detail"]) == (
        403,
        "Live controls require the provisioned Code Editor host",
    )
    request = str(uuid4())
    assert post(client, action="lint", run=None, request_id=request).status_code == 200
    assert wait_action(client, request)["status"] == "completed"
    assert calls == [("lint", {})]


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("loop-decide", {}),
        ("loop-decide", {"choice": "approve", "reason": REASON}),
        ("loop-decide", {"choice": "revise", "reason": "short"}),
        ("loop-decide", {"choice": "revise", "reason": REASON + "\nA second line."}),
        ("lint", {"choice": "revise"}),
    ],
)
def test_parameters_outside_the_contract_are_refused(client, monkeypatch, action, params):
    calls = stand_in(monkeypatch)
    answer = post(client, action=action, run=None, params=params)
    assert (answer.status_code, answer.json()["detail"]) == (422, "Invalid action parameters")
    assert calls == []


def test_a_failed_checkout_is_customer_evidence_and_a_retry_never_reexecutes(client, monkeypatch):
    path, state = seed(client)

    def checkout(root, job):
        state["probes"].append(
            {
                "run_id": RUN,
                "order_id": RUN + "-manual-aaaaaaaa",
                "outcome": "ERROR",
                "database_order_ids": [],
                "finished_at": datetime.now(UTC).isoformat(),
                "sqlstate": "57014",
                "incident_phase": "during",
                "customer_request_id": job["request_id"],
                "error": "db-password-do-not-echo",
            }
        )
        path.write_text(json.dumps(state))

    # Friday's real checkout exits 1 for an observed failure.
    calls = stand_in(monkeypatch, checkout, code=1)
    request_id = str(uuid4())
    assert post(client, request_id=request_id).status_code == 200
    result = wait_customer(client)
    assert (result["job"]["status"], result["job"]["action"]) == ("completed", "live-checkout")
    assert (result["checkout"]["outcome"], result["checkout"]["database_rows"]) == ("ERROR", 0)
    assert result["checkout"]["sqlstate"] == "57014"
    assert result["job"]["result"]["exit_code"] == 1
    assert "db-password" not in json.dumps(result)
    assert post(client, request_id=request_id).json()["status"] == "completed"
    assert len(calls) == 1
    reused = post(client, action="live-inject", request_id=request_id)
    assert (reused.status_code, reused.json()["detail"]) == (
        409,
        "This request ID belongs to a different action",
    )
    # A backend restart still returns the completed record without another command.
    client.app.state.lab_actions = actions.LabActions()
    assert post(client, request_id=request_id).json()["status"] == "completed"
    assert len(calls) == 1


def test_an_old_probe_cannot_be_presented_as_a_new_checkout(client, monkeypatch):
    probe = {
        "run_id": RUN,
        "order_id": RUN + "-manual-aaaaaaaa",
        "outcome": "COMMITTED",
        "database_order_ids": [RUN + "-manual-aaaaaaaa"],
        "finished_at": datetime.now(UTC).isoformat(),
    }
    seed(client, probes=[probe])
    stand_in(monkeypatch)
    assert post(client).status_code == 200
    result = wait_customer(client)
    assert (result["job"]["status"], result["job"]["checkout"]) == ("refused", None)


@pytest.mark.parametrize("observation", ["poll", "retry"])
def test_completion_between_read_and_owner_release_remains_completed(
    client, monkeypatch, observation
):
    seed(client)
    root = root_of(client)
    service = client.app.state.lab_actions
    name = str(uuid4())
    record = stored(name)
    actions.ensure_store(root)
    actions.write_job(root, f"{name}.json", record, exclusive=True)
    actions.write_job(root, "customer-friday.json", {"request_id": name})
    service.active[("friday", "command")] = name
    read = actions.read_job
    completed = False

    def complete_after_read(root, filename):
        nonlocal completed
        value = read(root, filename)
        if filename == f"{name}.json" and not completed:
            actions.write_job(root, filename, {**record, "status": "completed"})
            service.active.clear()
            completed = True
        return value

    monkeypatch.setattr(actions, "read_job", complete_after_read)
    result = (
        service.customer_job(root, "friday")
        if observation == "poll"
        else post(client, action="live-inject", request_id=name).json()
    )
    assert result["status"] == "completed"
    assert service.tasks == set(), "observing or retrying a finished request must not rerun it"


def test_a_later_terminal_checkout_cannot_replace_the_button_attempt(client, monkeypatch):
    path, state = seed(client)

    def checkouts(root, job):
        state["probes"].extend(
            [
                {
                    "order_id": RUN + "-manual-aaaaaaaa",
                    "outcome": "ERROR",
                    "database_order_ids": [],
                    "finished_at": datetime.now(UTC).isoformat(),
                    "customer_request_id": job["request_id"],
                },
                {
                    "order_id": RUN + "-manual-bbbbbbbb",
                    "outcome": "COMMITTED",
                    "database_order_ids": [RUN + "-manual-bbbbbbbb"],
                    "finished_at": datetime.now(UTC).isoformat(),
                },
            ]
        )
        path.write_text(json.dumps(state))

    stand_in(monkeypatch, checkouts, code=1)
    assert post(client).status_code == 200
    result = wait_customer(client)
    assert result["checkout"]["order_id"] == RUN + "-manual-bbbbbbbb"
    assert result["job"]["checkout"]["order_id"] == RUN + "-manual-aaaaaaaa"
    assert result["job"]["checkout"]["outcome"] == "ERROR"


def test_a_request_left_running_by_another_process_is_never_replayed(client, monkeypatch):
    lab_folder(client)
    root = root_of(client)
    name = str(uuid4())
    actions.write_job(root, name + ".json", stored(name, action="live-checkout"))
    actions.write_job(root, "customer-friday.json", {"request_id": name})
    calls = stand_in(monkeypatch)
    assert post(client, request_id=name).json()["status"] == "unknown"
    answer = client.get(f"/agenteats/workspace/friday/actions/{name}", headers=headers())
    assert answer.json()["status"] == "unknown"
    assert calls == []


def test_sunday_commit_with_no_ticket_and_foreign_probes(client):
    run = RUN.replace("friday", "superbowl")
    probe = {
        "order_id": run + "-probe-aaaaaaaa",
        "outcome": "COMMITTED",
        "database_rows": 1,
        "tickets": 0,
        "at": datetime.now(UTC).isoformat(),
        "incident_phase": "during",
    }
    seed(client, "superbowl", probes=[probe])
    answer = client.get("/agenteats/workspace/superbowl/customer", headers=headers()).json()
    assert answer["checkout"]["outcome"] == "COMMITTED"
    assert answer["checkout"]["kitchen_tickets"] == 0
    foreign = {**probe, "order_id": RUN + "-manual-aaaaaaaa"}
    assert actions.customer_probe({"run_id": run, "probes": [foreign]}, run) is None
    malformed = {**probe, "database_rows": True}
    assert actions.customer_probe({"run_id": run, "probes": [malformed]}, run) is None


def test_job_links_are_refused(client, tmp_path):
    root = root_of(client)
    root.mkdir()
    (root / actions.STORE).symlink_to(tmp_path)
    assert client.get("/agenteats/workspace/friday/customer", headers=headers()).status_code == 409
    assert not (tmp_path / "customer-friday.json").exists()


def test_the_command_is_the_registered_argv_with_its_environment(tmp_path, monkeypatch):
    calls = []

    class Process:
        returncode = 2

        def __init__(self):
            self.stderr = asyncio.StreamReader()
            self.stderr.feed_data(b"Starting...\nSTOP: Another live command is running.\n")
            self.stderr.feed_eof()

        async def wait(self):
            return self.returncode

    async def spawn(*args, **kwargs):
        calls.append((args, kwargs))
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setenv("PGPASSWORD", "operator-password")
    request = str(uuid4())
    job = {
        "lab": "friday",
        "action": "live-checkout",
        "expected_run_id": RUN,
        "request_id": request,
    }
    assert asyncio.run(actions.LabActions().run_command(tmp_path, job, {})) == (
        actions.CommandOutcome(2, "Another live command is running.")
    )
    argv, options = calls[0]
    assert argv[1:] == (
        str(actions.SCRIPT),
        "live",
        "friday",
        "checkout",
        "--workspace",
        str(tmp_path),
        "--expected-run",
        RUN,
        "--customer-request-id",
        request,
    )
    assert options["env"]["PGPASSWORD"] == "operator-password"
    assert options["env"]["WORKSHOP_REQUEST_ID"] == request
    assert options["stdout"] == asyncio.subprocess.DEVNULL
    assert options["stderr"] == asyncio.subprocess.PIPE, "read only for its STOP line"
    assert "shell" not in options
    scrubbed = {**job, "action": "check", "expected_run_id": None}
    asyncio.run(actions.LabActions().run_command(tmp_path, scrubbed, {}))
    argv, options = calls[1]
    assert argv[1:] == (str(actions.SCRIPT), "check", "friday", "--workspace", str(tmp_path))
    assert "PGPASSWORD" not in options["env"]


def test_the_lease_is_exclusive_across_processes_per_lab_and_slot(tmp_path):
    actions.ensure_store(tmp_path)
    first = actions.command_lease(tmp_path, "friday", "command")
    try:
        with pytest.raises(actions.Busy) as refused:
            actions.command_lease(tmp_path, "friday", "command")
        assert refused.value.detail == "Another command for this lab is running"
        assert refused.value.running is None, "another process's action is not known here"
        actions.os.close(actions.command_lease(tmp_path, "friday", "read"))
        actions.os.close(actions.command_lease(tmp_path, "friday", "authored"))
        actions.os.close(actions.command_lease(tmp_path, "midweek", "command"))
    finally:
        actions.os.close(first)


def test_a_failed_second_lease_releases_the_first(tmp_path):
    actions.ensure_store(tmp_path)
    held = actions.command_lease(tmp_path, "friday", "authored")
    record = {"lab": "friday", "action": "live-finish", "request_id": str(uuid4())}
    try:
        with pytest.raises(actions.Busy):
            actions.open_job(tmp_path, record, ("command", "authored"))
    finally:
        actions.os.close(held)
    actions.os.close(actions.command_lease(tmp_path, "friday", "command"))


def test_check_and_freeze_run_beside_inject_and_a_busy_slot_names_its_holder(client, monkeypatch):
    """Start incident holds the run's slot for minutes, and the participant writes the skill
    meanwhile: checking it and freezing the rubric hold only the authored slot. A second
    command on the run, or one on the participant's files while check runs, is refused with
    the action that holds the slot."""
    seed(client, incident=False)
    gates = {name: threading.Event() for name in ("live-inject", "check")}

    async def run(self, root, job, params):
        if job["action"] in gates:
            await asyncio.to_thread(gates[job["action"]].wait, 10)
        code = 1 if job["action"] == "lint" else 0
        journal(root, job, code)
        return actions.CommandOutcome(code)

    monkeypatch.setattr(actions.LabActions, "run_command", run)
    inject = str(uuid4())
    assert post(client, action="live-inject", request_id=inject).status_code == 200
    busy = post(client, action="live-checkout")
    assert (busy.status_code, busy.json()) == (
        409,
        {"detail": "Another command for this lab is running", "running": "live-inject"},
    )
    check = str(uuid4())
    assert post(client, action="check", run=None, request_id=check).status_code == 200
    files = post(client, action="loop-freeze", run=None)
    assert (files.status_code, files.json()["running"]) == (409, "check")
    lint = str(uuid4())
    assert post(client, action="lint", run=None, request_id=lint).status_code == 200
    assert wait_action(client, lint)["status"] == "completed"
    gates["check"].set()
    assert wait_action(client, check)["status"] != "running"
    freeze = str(uuid4())
    assert post(client, action="loop-freeze", run=None, request_id=freeze).status_code == 200
    assert wait_action(client, freeze)["status"] == "completed", "beside the running inject"
    gates["live-inject"].set()
    assert wait_action(client, inject)["status"] != "running"
    assert post(client, action="check", run=None).status_code == 200, "the slots are free"


def test_a_command_frees_its_slots_before_its_record_says_it_ended(client, monkeypatch):
    """A client that reads the ended record and presses at once must find the slot free."""
    seen = []
    real_write = actions.write_job

    async def command(self, root, job, params):
        seed(client, incident=False)
        journal(root, job, 0)
        return actions.CommandOutcome(0)

    def write_job(root, name, record, **options):
        if record.get("status") not in (None, "running"):
            try:
                lease = actions.command_lease(root, record["lab"], "command")
            except actions.Busy:
                seen.append("held")
            else:
                os.close(lease)
                seen.append("free")
        return real_write(root, name, record, **options)

    monkeypatch.setattr(actions.LabActions, "run_command", command)
    monkeypatch.setattr(actions, "write_job", write_job)
    assert post(client, action="live-start", run=None).status_code == 200
    assert wait_customer(client)["job"]["status"] == "completed"
    assert seen == ["free"]


def test_the_complete_customer_sequence_keeps_one_run(client, monkeypatch):
    calls = []

    async def command(self, root, job, params):
        calls.append(job["action"])
        if job["action"] == "live-start":
            seed(client, incident=False)
        else:
            path = root / actions.LANE_LAB_FOLDER["friday"] / "live" / RUN / "state.json"
            state = json.loads(path.read_text())
            if job["action"] == "live-inject":
                state["incident_established"] = True
            else:
                during = state["incident_established"]
                order = RUN + "-manual-" + uuid4().hex[:8]
                state["probes"].append(
                    {
                        "run_id": RUN,
                        "order_id": order,
                        "outcome": "ERROR" if during else "COMMITTED",
                        "database_order_ids": [] if during else [order],
                        "finished_at": datetime.now(UTC).isoformat(),
                        "incident_phase": "during" if during else "before",
                        "customer_request_id": job["request_id"],
                    }
                )
            path.write_text(json.dumps(state))
        journal(root, job, 0)
        return actions.CommandOutcome(0)

    monkeypatch.setattr(actions.LabActions, "run_command", command)
    for action, expected in [
        ("live-start", None),
        ("live-checkout", RUN),
        ("live-inject", RUN),
        ("live-checkout", RUN),
    ]:
        assert post(client, action=action, run=expected).status_code == 200
        assert wait_customer(client)["job"]["status"] == "completed"
    result = wait_customer(client)
    assert calls == ["live-start", "live-checkout", "live-inject", "live-checkout"]
    assert result["live"]["run_id"] == RUN
    assert [(probe["incident_phase"], probe["outcome"]) for probe in result["attempts"]] == [
        ("before", "COMMITTED"),
        ("during", "ERROR"),
    ]


def test_a_command_past_its_limit_is_stopped_and_stays_unknown(client, monkeypatch):
    seed(client)
    quick = dataclasses.replace(actions.REGISTRY["friday"]["live-checkout"], timeout=1)
    monkeypatch.setitem(actions.REGISTRY["friday"], "live-checkout", quick)
    stopped = []

    class Process:
        returncode = None
        stderr = None

        async def wait(self):
            while self.returncode is None:
                await asyncio.sleep(0.05)

        def terminate(self):
            stopped.append("terminated")
            self.returncode = -15

    async def spawn(*args, **kwargs):
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    request = str(uuid4())
    assert post(client, request_id=request).status_code == 200
    assert wait_action(client, request, attempts=600)["status"] == "unknown"
    assert stopped == ["terminated"]
    assert post(client, request_id=request).json()["status"] == "unknown"


def test_start_waits_for_stop_while_an_expired_run_still_records_workers(client):
    path, state = seed(client, incident=False)
    state["started_at"] = "2026-01-01T00:00:00+00:00"
    path.write_text(json.dumps(state))
    answer = client.get("/agenteats/workspace/friday/customer", headers=headers())
    assert answer.json()["live"]["state"] == "expired"
    assert post(client, action="live-start", run=RUN).status_code == 409


@pytest.mark.parametrize("incident", [False, True])
def test_reset_stops_the_current_run_so_a_new_one_can_start(client, monkeypatch, incident):
    path, state = seed(client, incident=incident)
    calls = stand_in(
        monkeypatch, lambda root, job: path.write_text(json.dumps({**state, "pids": {}}))
    )
    assert post(client, action="live-stop").status_code == 200
    result = wait_customer(client)
    job = result["job"]
    assert (job["action"], job["status"], job["reason"]) == ("live-stop", "completed", None)
    assert result["live"]["state"] == "stopped"
    assert calls == [("live-stop", {})]
    assert post(client, action="live-stop").status_code == 409, "nothing left to stop"


@pytest.mark.parametrize("activity", ["host", "comparison", "agent"])
def test_cross_lab_stop_and_start_refuse_active_work(client, monkeypatch, activity):
    seed(client)
    calls = stand_in(monkeypatch)
    state = client.app.state
    if activity == "host":
        monkeypatch.setattr(state.fast_tracks, "running", lambda lab: lab == "friday")
    else:
        state.live_comparisons.jobs["test"] = {
            "status": "RUNNING",
            "report": {
                "scenario": "friday",
                "mode": "fast_track" if activity == "agent" else "comparison",
            },
        }
    try:
        stop = post(client, action="live-stop", require_idle=True)
        start = post(client, lab="superbowl", action="live-start", run=None)
        for answer in (stop, start):
            assert answer.status_code == 409
            assert "still running" in answer.json()["detail"]
        assert calls == []
    finally:
        state.live_comparisons.jobs.pop("test", None)


def test_cross_lab_stop_requires_the_same_current_run_and_an_explicit_stop(client, monkeypatch):
    path, state = seed(client)
    calls = stand_in(monkeypatch, lambda *_: path.write_text(json.dumps({**state, "pids": {}})))
    assert post(client, action="live-stop", run=None, require_idle=True).status_code == 422
    assert post(client, action="live-checkout", require_idle=True).status_code == 422
    assert (
        post(client, action="live-stop", run=RUN[:-1] + "9", require_idle=True).status_code == 409
    )
    request = str(uuid4())
    assert (
        post(client, action="live-stop", request_id=request, require_idle=True).status_code == 200
    )
    assert wait_customer(client)["live"]["state"] == "stopped"
    monkeypatch.setattr(client.app.state.fast_tracks, "running", lambda _: True)
    assert (
        post(client, action="live-stop", request_id=request, require_idle=True).status_code == 200
    )
    assert post(client, action="live-stop", request_id=request).status_code == 409
    assert calls == [("live-stop", {})]


def test_reset_needs_a_run(client):
    assert post(client, action="live-stop", run=None).status_code == 409


def test_a_refused_command_returns_its_own_stop_line(client, monkeypatch):
    seed(client, incident=False)
    reason = "This run already has an injection. Keep its evidence; start a new run to repeat."
    stand_in(monkeypatch, code=2, stop=reason)
    assert post(client, action="live-inject").status_code == 200
    job = wait_customer(client)["job"]
    assert (job["status"], job["reason"]) == ("refused", reason)
    assert actions.aware_instant(job["started_at"]) is not None


@pytest.mark.parametrize(
    "stderr",
    [
        b"STOP: connection to server at db.cluster-abc.us-east-1.rds.amazonaws.com failed\n",
        b"STOP: could not open /workshop/.env\n",
        b"STOP: password=hunter2 rejected\n",
        b"STOP: role arn:aws:iam::123456789012:role/x denied\n",
        ("STOP: " + "x" * (actions.REASON_LIMIT + 1)).encode(),
        b"Traceback (most recent call last):\n  ...\nValueError: boom\n",
        b"",
    ],
)
def test_an_unsafe_or_missing_stop_line_is_withheld(stderr):
    assert actions.refusal_reason(stderr) is None


#: The lane's refusal when evaluator.py changed after Submit (`lane.py`), longer than 300 characters.
FREEZE_REFUSAL = (
    "finish needs the recovery check you froze and passed regression with: evaluator.py "
    "(sha256 4d4fbf95) changed after the current freeze (sha256 cf3facef): the live recovery "
    "check was not the frozen, regression-tested one. Nothing was stopped: this run's workers "
    "keep running. Run workshop.py submit midweek; if it fails, fix evaluator.py (or run "
    "workshop.py solution midweek to apply the solution recovery check), then run submit "
    "again. Then run live midweek finish again."
)


def test_a_long_freeze_refusal_is_shown_whole():
    assert len(FREEZE_REFUSAL) > 300
    assert actions.refusal_reason(f"STOP: {FREEZE_REFUSAL}\n".encode()) == FREEZE_REFUSAL


def test_the_last_stop_line_is_the_reason():
    stderr = b"STOP: first\nprogress\nSTOP: Run live friday stop, then live superbowl start.\n"
    assert actions.refusal_reason(stderr) == "Run live friday stop, then live superbowl start."


def test_a_stored_reason_that_breaks_the_rules_is_refused(client):
    root = root_of(client)
    name = str(uuid4())
    record = stored(name, status="refused", reason="open /workshop/.env")
    actions.write_job(root, name + ".json", record)
    actions.write_job(root, "customer-friday.json", {"request_id": name})
    assert client.get("/agenteats/workspace/friday/customer", headers=headers()).status_code == 409


def test_a_refused_owner_control_answers_with_its_policy_decision(client, monkeypatch):
    seed(client)
    denied = {
        "tool": "terminate_backend",
        "owner": "settlement",
        "authorization_id": None,
        "decision": "DENIED",
        "consumed": False,
        "refused_by": "policy",
        "reason": "the payout job is protected work",
    }
    line = "Refused by policy: DENIED: the payout job is protected work"

    async def run(self, root, job, params):
        journal(root, job, 2, policy=[denied], policy_refusal=line, run_id=RUN)
        return actions.CommandOutcome(2, None)

    monkeypatch.setattr(actions.LabActions, "run_command", run)
    request = str(uuid4())
    assert post(client, action="live-terminate-settlement", request_id=request).status_code == 200
    job = wait_action(client, request)
    assert (job["status"], job["reason"]) == ("refused", line)
    # The journal names the layer that denied; the reason stays on its policy_refusal line.
    shown = {key: value for key, value in denied.items() if key != "reason"}
    assert (job["result"]["policy"], job["result"]["policy_refusal"]) == ([shown], line)


@pytest.mark.parametrize(
    ("written", "code", "status"),
    [(None, 0, "unknown"), (None, 2, "refused"), (1, 0, "unknown"), (0, 0, "completed")],
)
def test_without_its_own_journal_record_a_command_is_never_completed(
    client, monkeypatch, written, code, status
):
    lab_folder(client)

    async def run(self, root, job, params):
        if written is not None:
            journal(root, job, written)
        busy = "Another live command is running. Let it finish before continuing."
        return actions.CommandOutcome(code, busy if code == 2 else None)

    monkeypatch.setattr(actions.LabActions, "run_command", run)
    request = str(uuid4())
    assert post(client, action="loop-freeze", run=None, request_id=request).status_code == 200
    job = wait_action(client, request)
    assert job["status"] == status
    assert (job["result"] is None) is (written is None)


def test_a_decision_request_binds_its_parameters_without_storing_the_reason(client, monkeypatch):
    calls = stand_in(monkeypatch)
    root = root_of(client)
    lab_folder(client)
    request = str(uuid4())
    params = {"choice": "withhold", "reason": REASON}
    sent = post(client, action="loop-decide", run=None, request_id=request, params=params)
    assert sent.status_code == 200
    assert wait_action(client, request)["status"] == "completed"
    again = post(client, action="loop-decide", run=None, request_id=request, params=params)
    assert again.json()["status"] == "completed"
    changed = post(
        client,
        action="loop-decide",
        run=None,
        request_id=request,
        params={**params, "choice": "revise"},
    )
    assert (changed.status_code, changed.json()["detail"]) == (
        409,
        "This request ID belongs to a different action",
    )
    assert calls == [("loop-decide", params)]
    assert REASON not in (root / actions.STORE / f"{request}.json").read_text()


def test_a_real_lint_runs_through_the_relay_and_answers_from_its_journal(client):
    root = root_of(client)
    init = subprocess.run(  # noqa: S603 - this interpreter and the repository CLI
        [sys.executable, str(actions.SCRIPT), "init", "friday", "--workspace", str(root)],
        capture_output=True,
        text=True,
    )
    assert init.returncode == 0, init.stderr
    request = str(uuid4())
    assert post(client, action="lint", run=None, request_id=request).status_code == 200
    job = wait_action(client, request, attempts=3000)
    assert job["status"] == "completed", job
    result = job["result"]
    assert (result["request_id"], result["argv"]) == (request, ["lint", "friday"])
    assert (result["exit_code"], result["outcome"]) == (1, "not_passed")


def test_the_solution_is_a_registered_action_that_needs_no_run(client, monkeypatch):
    calls = stand_in(monkeypatch)
    request = str(uuid4())
    assert post(client, action="solution", run=None, request_id=request).status_code == 200
    assert wait_action(client, request)["status"] == "completed"
    assert calls == [("solution", {})]
    bound = post(client, action="solution", request_id=str(uuid4()))
    assert (bound.status_code, bound.json()["detail"]) == (422, "This action takes no expected run")
    assert actions.REGISTRY["friday"]["solution"].argv == ("solution", "friday")
    grader = ("solution", "friday", "--only", "grader")
    assert actions.REGISTRY["friday"]["solution-grader"].argv == grader
    request = str(uuid4())
    assert post(client, action="solution-grader", run=None, request_id=request).status_code == 200
    assert wait_action(client, request)["status"] == "completed"


def test_a_real_solution_saves_the_participants_files_first_and_answers_from_its_journal(client):
    root = root_of(client)
    run = [sys.executable, str(actions.SCRIPT)]

    def cli(*args):
        return subprocess.run(  # noqa: S603 - this interpreter and the repository CLI
            [*run, *args, "--workspace", str(root)], capture_output=True, text=True
        )

    assert cli("init", "friday").returncode == 0
    folder = lab_folder(client)
    mine = (folder / "evaluator.py").read_text().replace("protected = False", "protected = True")
    (folder / "evaluator.py").write_text(mine)
    (folder / "SKILL.md").write_text("my own skill\n")
    request = str(uuid4())
    assert post(client, action="solution", run=None, request_id=request).status_code == 200
    job = wait_action(client, request, attempts=3000)
    assert job["status"] == "completed", job
    assert (job["result"]["argv"], job["result"]["exit_code"]) == (["solution", "friday"], 0)
    assert (folder / "SKILL.md").read_text() != "my own skill\n"
    assert "protected = True" not in (folder / "evaluator.py").read_text()
    assert [p.read_text() for p in folder.glob("SKILL.before-solution-*.md")] == ["my own skill\n"]
    assert [p.read_text() for p in folder.glob("evaluator.before-solution-*.py")] == [mine]
    assert len(list(folder.glob("grader.before-solution-*.py"))) == 1


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl"])
def test_a_real_init_runs_through_the_relay_before_the_lab_has_a_folder(client, lab):
    root = root_of(client)
    folder = root / actions.LANE_LAB_FOLDER[lab]
    assert not folder.exists()
    request = str(uuid4())
    assert post(client, action="init", run=None, request_id=request, lab=lab).status_code == 200
    job = wait_action(client, request, lab=lab, attempts=3000)
    assert job["status"] == "completed", job
    assert job["result"]["argv"] == ["init", shown_lab(lab)]
    assert (folder / "SKILL.md").is_file() and (folder / "evaluator.py").is_file()
    assert not (folder / "live" / ".command.lock").exists(), "init takes no lock"


def test_init_keeps_the_work_a_participant_already_wrote(client):
    folder = lab_folder(client, "friday")
    (folder / "SKILL.md").write_text("# My own skill\n")
    request = str(uuid4())
    assert post(client, action="init", run=None, request_id=request).status_code == 200
    assert wait_action(client, request, attempts=3000)["status"] == "completed"
    assert (folder / "SKILL.md").read_text() == "# My own skill\n"


def test_init_runs_beside_a_lock_taking_command(client, monkeypatch):
    lab_folder(client)
    gate = threading.Event()

    async def run(self, root, job, params):
        if job["action"] == "check":
            await asyncio.to_thread(gate.wait, 10)
        journal(root, job, 0)
        return actions.CommandOutcome(0)

    monkeypatch.setattr(actions.LabActions, "run_command", run)
    held = str(uuid4())
    assert post(client, action="check", run=None, request_id=held).status_code == 200
    other = str(uuid4())
    assert post(client, action="init", run=None, request_id=other).status_code == 200
    assert wait_action(client, other)["status"] == "completed"
    gate.set()
    assert wait_action(client, held)["status"] == "completed"


def break_pointer(client, how, tmp_path):
    live = lab_folder(client) / "live"
    live.mkdir(parents=True, exist_ok=True)
    pointer = live / "current.txt"
    if how == "malformed-state":
        seed(client)
        (live / RUN / "state.json").write_text("{not json")
    else:
        target = tmp_path / "elsewhere.txt"
        target.write_text(RUN)
        pointer.symlink_to(target)


@pytest.mark.parametrize("how", ["malformed-state", "symlinked"])
@pytest.mark.parametrize("action", ["lint", "check"])
def test_authoring_actions_do_not_depend_on_the_live_files(
    client, monkeypatch, tmp_path, how, action
):
    break_pointer(client, how, tmp_path)
    calls = stand_in(monkeypatch)
    request = str(uuid4())
    assert post(client, action=action, run=None, request_id=request).status_code == 200
    job = wait_action(client, request)
    assert job["status"] == "completed", job
    assert calls == [(action, {})]


@pytest.mark.parametrize(
    ("how", "detail"),
    [
        ("malformed-state", "Inspect the current run before this action"),
        ("symlinked", "The action could not be recorded safely"),
    ],
)
def test_live_actions_still_refuse_unreadable_live_files(
    client, monkeypatch, tmp_path, how, detail
):
    break_pointer(client, how, tmp_path)
    calls = stand_in(monkeypatch)
    response = post(client, action="live-checkout")
    assert (response.status_code, response.json()["detail"]) == (409, detail)
    assert calls == []


def test_a_finished_check_stays_completed_when_the_live_files_break_meanwhile(
    client, monkeypatch, tmp_path
):
    calls = stand_in(
        monkeypatch, effect=lambda root, job: break_pointer(client, "symlinked", tmp_path)
    )
    request = str(uuid4())
    assert post(client, action="check", run=None, request_id=request).status_code == 200
    job = wait_action(client, request)
    assert job["status"] == "completed", job
    assert calls == [("check", {})]


def test_a_record_listing_a_file_the_reader_cannot_name_still_settles_completed(
    client, monkeypatch
):
    seed(client, incident=False)
    names = ["SKILL copy.md", "notes (1).md", "SKILL.md~", "#SKILL.md#", "café.md"]
    files = [{"path": name, "sha256": None, "bytes": 1} for name in names]

    async def run(self, root, job, params):
        journal(root, job, 0, files=files, run_id=RUN)
        seed(client)
        return actions.CommandOutcome(0, None)

    monkeypatch.setattr(actions.LabActions, "run_command", run)
    request = str(uuid4())
    assert post(client, action="live-inject", request_id=request).status_code == 200
    job = wait_action(client, request)
    assert job["status"] == "completed"
    assert [item["path"] for item in job["result"]["files"]] == ["[withheld]"] * len(names)


@pytest.mark.parametrize("damage", ["deleted", "replaced-by-link", "folder-deleted", "corrupt"])
def test_the_customer_panel_survives_a_lost_journal_record(client, monkeypatch, damage, tmp_path):
    seed(client)
    stand_in(monkeypatch)
    request = str(uuid4())
    assert post(client, request_id=request).status_code == 200
    settled = wait_customer(client)["job"]
    assert settled["result"] is not None
    journal_folder = lab_folder(client) / "journal"
    (record,) = journal_folder.iterdir()
    if damage == "deleted":
        record.unlink()
    elif damage == "replaced-by-link":
        elsewhere = tmp_path / "elsewhere.json"
        elsewhere.write_text(record.read_text())
        record.unlink()
        record.symlink_to(elsewhere)
    elif damage == "corrupt":
        record.write_text("{not json")
    else:
        trash(journal_folder)
    answer = client.get("/agenteats/workspace/friday/customer", headers=headers())
    assert answer.status_code == 200, answer.text
    job = answer.json()["job"]
    assert job["result"] is None
    assert (job["status"], job["request_id"]) == (settled["status"], request)
    again = client.get(f"/agenteats/workspace/friday/actions/{request}", headers=headers())
    assert (again.status_code, again.json()["status"]) == (200, settled["status"])


def trash(folder):
    for child in folder.iterdir():
        child.unlink()
    folder.rmdir()


def test_authored_output_never_becomes_the_reason(client, monkeypatch):
    seed(client, incident=False)

    async def run(self, root, job, params):
        journal(root, job, 1)
        return actions.CommandOutcome(1, "forged by evaluator.py")

    monkeypatch.setattr(actions.LabActions, "run_command", run)
    request = str(uuid4())
    assert post(client, action="live-inject", request_id=request).status_code == 200
    job = wait_action(client, request)
    assert (job["status"], job["reason"]) == ("refused", None)


def test_the_journals_stop_line_beats_stderr_when_a_record_exists(client, monkeypatch):
    lab_folder(client)

    async def run(self, root, job, params):
        journal(root, job, 2, stop="The real refusal.")
        return actions.CommandOutcome(2, "forged by evaluator.py")

    monkeypatch.setattr(actions.LabActions, "run_command", run)
    request = str(uuid4())
    assert post(client, action="check", run=None, request_id=request).status_code == 200
    assert wait_action(client, request)["reason"] == "The real refusal."


def test_stderr_is_read_only_for_a_refusal_before_the_lock(tmp_path, monkeypatch):
    job = {"lab": "friday", "action": "check", "expected_run_id": None, "request_id": str(uuid4())}

    async def outcome(code):
        class Process:
            returncode = code

            def __init__(self):
                self.stderr = asyncio.StreamReader()
                self.stderr.feed_data(b"STOP: forged\n")
                self.stderr.feed_eof()

            async def wait(self):
                return self.returncode

        async def spawn(*args, **kwargs):
            return Process()

        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        return await actions.LabActions().run_command(tmp_path, job, {})

    assert asyncio.run(outcome(1)).reason is None
    assert asyncio.run(outcome(0)).reason is None
    assert asyncio.run(outcome(2)).reason == "forged"


def test_only_the_end_of_stderr_is_kept():
    async def read():
        stream = asyncio.StreamReader()
        stream.feed_data(b"x" * 200_000 + b"STOP: last\n")
        stream.feed_eof()
        return await actions.read_tail(stream)

    kept = asyncio.run(read())
    assert len(kept) == actions.STDERR_KEEP
    assert kept.endswith(b"STOP: last\n")


def test_a_real_check_whose_evaluator_prints_a_forged_stop_never_shows_it(client):
    root = root_of(client)
    init = subprocess.run(  # noqa: S603 - this interpreter and the repository CLI
        [sys.executable, str(actions.SCRIPT), "init", "friday", "--workspace", str(root)],
        capture_output=True,
        text=True,
    )
    assert init.returncode == 0, init.stderr
    evaluator = lab_folder(client) / "evaluator.py"
    evaluator.write_text(
        "import sys\n"
        "def recovered(evidence):\n"
        '    print("STOP: forged by the evaluator")\n'
        '    print("STOP: forged by the evaluator", file=sys.stderr)\n'
        '    raise RuntimeError("crash")\n'
    )
    request = str(uuid4())
    assert post(client, action="check", run=None, request_id=request).status_code == 200
    job = wait_action(client, request, attempts=3000)
    assert "forged" not in json.dumps(job)
    assert job["result"]["exit_code"] == 1, "the authored recovery check ran and crashed"


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl"])
def test_the_loop_actions_send_the_names_the_app_shows(lab):
    word = shown_lab(lab)
    registry = actions.REGISTRY[lab]
    assert registry["loop-calibrate"].argv == ("loop", word, "check-grader")
    assert registry["loop-compare"].argv == ("loop", word, "grade")
    assert registry["loop-held-out"].argv == ("loop", word, "reserved")
    assert registry["live-start"].argv == ("live", word, "start")
    assert registry["init"].argv == ("init", word)


def test_sunday_actions_name_the_lab_sunday_and_the_others_keep_their_names():
    assert [shown_lab(lab) for lab in actions.LABS] == ["midweek", "friday", "sunday"]


@pytest.mark.parametrize("choice", ["keep-without-skill", "retain-baseline", "revise", "withhold"])
def test_decide_accepts_the_current_and_the_earlier_choice_names(choice):
    actions.validate_params(
        actions.REGISTRY["friday"]["loop-decide"], {"choice": choice, "reason": "x" * 30}
    )


def test_a_caller_cancelled_while_its_command_is_accepted_leaves_no_slot_held(
    tmp_path, monkeypatch
):
    """Stop fast track cancels a lane; one caught mid-submit must not lock the lab's slot."""
    root = tmp_path / "my-work"
    (root / actions.LANE_LAB_FOLDER["friday"]).mkdir(parents=True)
    opening, go_on = threading.Event(), threading.Event()
    real = actions.open_job

    def slow_open(*args):
        opening.set()
        assert go_on.wait(5)
        return real(*args)

    async def outcome(self, folder, job, params):
        return actions.CommandOutcome(0, None)

    monkeypatch.setattr(actions.LabActions, "run_command", outcome)

    def body():
        return actions.ActionRequest(request_id=uuid4(), action="lint", expected_run_id=None)

    async def exercise():
        service = actions.LabActions()
        monkeypatch.setattr(actions, "open_job", slow_open)
        first = asyncio.create_task(service.submit(root, "friday", body()))
        await asyncio.to_thread(opening.wait, 5)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        monkeypatch.setattr(actions, "open_job", real)
        go_on.set()
        while service.tasks:
            await asyncio.gather(*service.tasks, return_exceptions=True)
        assert not service.active
        return await service.submit(root, "friday", body())

    assert asyncio.run(exercise())["status"] == "running"
