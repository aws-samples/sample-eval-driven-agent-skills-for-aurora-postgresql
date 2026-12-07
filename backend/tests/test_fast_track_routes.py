"""Fast track's routes and the adapter to this host: the relay's guards, the request store and
the real action relay, with the job itself driven by the scripted lab of ``test_fast_track``."""

import asyncio
import time

import pytest
from fastapi.testclient import TestClient
from test_fast_track import FakeTiming, World, credentials
from test_lab_actions import stand_in
from test_workspace_files import build, headers
from workshop_backend import fast_track_plan as plan
from workshop_backend import lab_actions as actions
from workshop_backend.fast_track import FastTrackJobs, Rejected
from workshop_backend.fast_track_routes import HostPorts, JobStore

REFRESH = {"x-workshop-agent-refresh-token": "refresh"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    app = build(monkeypatch, tmp_path)
    monkeypatch.setattr(actions, "enabled", lambda lab: True)
    with TestClient(app) as opened:
        app.state.live_comparisons.participant = tmp_path / "my-work"
        yield opened


def scripted(client, world=None):
    """The app's jobs, driven by the scripted lab but kept in the app's own request store."""
    app = client.app
    world = world or World()
    app.state.fast_tracks = FastTrackJobs(world, JobStore(HostPorts(app).root), FakeTiming())
    return world


def allow_start(client, monkeypatch):
    comparisons = client.app.state.live_comparisons
    monkeypatch.setattr(comparisons, "ready", True)

    async def subject(client_id, token):
        return "abc"

    monkeypatch.setattr(comparisons, "verified_subject", subject)


def test_a_lab_with_no_job_answers_null_and_midweek_has_no_fast_track(client):
    scripted(client)
    got = client.get("/agenteats/workspace/friday/fast-track", headers=headers())
    assert got.status_code == 200
    assert got.json() == {"job": None}
    assert (
        client.get("/agenteats/workspace/midweek/fast-track", headers=headers()).status_code == 404
    )


def test_start_needs_the_relays_refresh_credentials_and_a_verified_participant(client, monkeypatch):
    scripted(client)
    allow_start(client, monkeypatch)
    url = "/agenteats/workspace/friday/fast-track"
    assert client.post(url, headers=headers(), json={"before": []}).status_code == 401
    assert client.post(url, headers=headers(api_key=None), json={"before": []}).status_code in (
        401,
        403,
    )
    assert client.post(url, headers={**headers(), **REFRESH}, json={"x": 1}).status_code == 422


def test_start_returns_the_job_and_a_second_press_the_same_one(client, monkeypatch):
    scripted(client)
    allow_start(client, monkeypatch)
    url = "/agenteats/workspace/friday/fast-track"
    first = client.post(url, headers={**headers(), **REFRESH}, json={"before": []})
    assert first.status_code == 200, first.text
    second = client.post(url, headers={**headers(), **REFRESH}, json={"before": []})
    assert first.json()["job"]["id"] == second.json()["job"]["id"]
    assert client.get(url, headers=headers()).json()["job"]["id"] == first.json()["job"]["id"]
    assert "refresh" not in first.text


def test_a_press_is_refused_with_a_409_while_the_labs_agent_run_still_investigates(
    client, monkeypatch
):
    world = scripted(client)
    allow_start(client, monkeypatch)
    comparisons = client.app.state.live_comparisons
    owner = "client:owner"
    monkeypatch.setattr("workshop_backend.fast_track_routes.request_subject", lambda _: owner)
    comparisons.jobs["00000000-0000-4000-8000-0000000000aa"] = {
        "id": "00000000-0000-4000-8000-0000000000aa",
        "owner": owner,
        "status": "RUNNING",
        "report": {
            "mode": "fast_track",
            "scenario": "friday",
            "live": {"started_at": "2026-11-26T12:00:00+00:00"},
        },
    }
    ports = HostPorts(client.app)
    world.running_agent = ports.running_agent
    url = "/agenteats/workspace/friday/fast-track"
    refused = client.post(url, headers={**headers(), **REFRESH}, json={"before": []})
    assert refused.status_code == 409
    assert refused.json()["detail"] == plan.AGENT_STILL_RUNNING
    assert asyncio.run(ports.running_agent("superbowl", owner)) is None
    assert client.get(url, headers=headers()).json() == {"job": None}


def test_new_fast_track_and_retry_leave_another_labs_active_host_job_alone(client, monkeypatch):
    scripted(client, World(agent_polls=100000))
    allow_start(client, monkeypatch)
    url = "/agenteats/workspace/friday/fast-track"
    first = client.post(url, headers={**headers(), **REFRESH}, json={})
    assert first.status_code == 200
    for path in (
        "/agenteats/workspace/superbowl/fast-track",
        "/agenteats/workspace/superbowl/fast-track/retry",
    ):
        refused = client.post(path, headers={**headers(), **REFRESH}, json={})
        assert refused.status_code == 409
        assert "Fast track is still running" in refused.json()["detail"]
    assert client.get(url, headers=headers()).json()["job"]["status"] == "running"


def test_stop_ends_the_job_and_retry_refuses_when_it_is_not_stopped_at_a_step(client, monkeypatch):
    scripted(client)
    allow_start(client, monkeypatch)
    url = "/agenteats/workspace/friday/fast-track"
    client.post(url, headers={**headers(), **REFRESH}, json={"before": []})
    stopped = client.post(f"{url}/stop", headers=headers())
    assert stopped.json()["job"]["status"] == "ended"
    refused = client.post(f"{url}/retry", headers=headers(), json={})
    assert refused.status_code == 409


def test_a_restarted_host_reads_the_saved_job_as_stopped(client, monkeypatch):
    scripted(client)
    allow_start(client, monkeypatch)
    url = "/agenteats/workspace/superbowl/fast-track"
    started = client.post(url, headers={**headers(), **REFRESH}, json={"before": []}).json()["job"]
    # A new process: the same request store, no jobs in memory, no credentials.
    client.portal.call(client.app.state.fast_tracks.close)
    scripted(client)
    after = client.get(url, headers=headers()).json()["job"]
    assert after["id"] == started["id"]
    assert after["status"] == "stopped"
    assert after["problem"]["reason"] == plan.RESTART_REASON
    assert client.post(f"{url}/retry", headers=headers(), json={}).status_code == 409


def test_the_hosts_ports_run_an_action_through_the_real_relay_and_read_it_back(client, monkeypatch):
    calls = stand_in(monkeypatch)
    ports = HostPorts(client.app)

    async def main():
        job = await ports.submit(
            "friday", "lint", "11111111-1111-4111-8111-111111111111", "ignored"
        )
        for _ in range(200):
            read = await ports.job("friday", job["request_id"])
            if read and read["status"] != "running":
                return read
            await asyncio.sleep(0.01)
        raise AssertionError("never settled")

    read = asyncio.run(main())
    assert calls == [("lint", {})]
    assert read["status"] == "completed"
    assert read["expected_run_id"] is None  # a run is bound only by the actions that take one


def test_a_busy_slot_is_a_wait_not_a_refusal_of_the_step(client, monkeypatch):
    ports = HostPorts(client.app)
    release = asyncio.Event()

    async def hold(self, root, job, params):
        await release.wait()
        return actions.CommandOutcome(0)

    monkeypatch.setattr(actions.LabActions, "run_command", hold)

    async def main():
        await ports.submit("friday", "check", "22222222-2222-4222-8222-222222222222", None)
        with pytest.raises(Rejected) as busy:
            await ports.submit("friday", "submit", "33333333-3333-4333-8333-333333333333", None)
        release.set()
        await asyncio.sleep(0.05)
        return busy.value

    refusal = asyncio.run(main())
    assert refusal.busy
    assert refusal.status == 409


def test_the_agent_run_is_started_for_the_participant_who_pressed(client, monkeypatch):
    comparisons = client.app.state.live_comparisons
    seen = {}

    async def refresh(token, subject):
        return "renewed"

    async def start(payload, owner, client_id, token, refresh_token):
        seen.update(
            owner=owner, client=client_id, token=token, mode=payload.mode, scenario=payload.scenario
        )
        return {"id": str(payload.request_id), "status": "RUNNING"}

    monkeypatch.setattr(comparisons, "refresh_access", refresh)
    monkeypatch.setattr(comparisons, "start", start)

    async def main():
        return await HostPorts(client.app).start_agent(
            "friday", "44444444-4444-4444-8444-444444444444", "# skill", credentials()
        )

    started = asyncio.run(main())
    assert started["status"] == "RUNNING"
    assert seen == {
        "owner": "client:1",
        "client": "auth:cognito:abc",
        "token": "renewed",
        "mode": "fast_track",
        "scenario": "friday",
    }


# --- review fixes -------------------------------------------------------------------------


def test_retry_validates_the_step_it_is_given(client, monkeypatch):
    scripted(client)
    allow_start(client, monkeypatch)
    url = "/agenteats/workspace/friday/fast-track"
    client.post(url, headers={**headers(), **REFRESH}, json={"before": []})
    assert client.post(f"{url}/retry", headers=headers(), json={"step": "nope"}).status_code == 422
    assert (
        client.post(f"{url}/retry", headers=headers(), json={"step": "submit"}).status_code == 409
    )


def test_the_press_refuses_steps_the_lab_does_not_have(client, monkeypatch):
    scripted(client)
    allow_start(client, monkeypatch)
    url = "/agenteats/workspace/friday/fast-track"
    refused = client.post(
        url, headers={**headers(), **REFRESH}, json={"before": ["start-traffic", "nope"]}
    )
    assert refused.status_code == 422


def test_a_save_writes_a_copy_taken_before_the_thread_and_never_more_than_the_read_limit(
    client, monkeypatch
):
    store = JobStore(HostPorts(client.app).root)
    written = []
    monkeypatch.setattr(actions, "write_job", lambda root, name, value: written.append(value))
    state = {"id": "x", "done": ["a"], "note": None}

    async def main():
        await store.save("friday", state)
        state["done"].append("b")
        with pytest.raises(Rejected):
            await store.save("friday", {"note": "x" * (actions.JOB_LIMIT + 1)})

    asyncio.run(main())
    assert written == [{"id": "x", "done": ["a"], "note": None}]
    assert written[0] is not state


def test_a_failed_token_refresh_is_logged_without_the_token(client, monkeypatch, caplog):
    comparisons = client.app.state.live_comparisons
    secret = "refresh-token-value-123"

    async def refresh(token, subject):
        raise RuntimeError(f"Cognito said no to {token}")

    async def start(payload, owner, client_id, token, refresh_token):
        return {"id": str(payload.request_id), "status": "RUNNING"}

    monkeypatch.setattr(comparisons, "refresh_access", refresh)
    monkeypatch.setattr(comparisons, "start", start)
    gone = credentials()
    gone = type(gone)(gone.client_id, gone.token, secret, gone.owner, gone.subject)
    with caplog.at_level("WARNING"):
        asyncio.run(
            HostPorts(client.app).start_agent(
                "friday", "55555555-5555-4555-8555-555555555555", "# skill", gone
            )
        )
    text = " ".join(record.getMessage() for record in caplog.records)
    assert "renew" in text.lower()
    assert secret not in text
    assert "Cognito said no" not in text


def test_a_start_over_through_the_relay_ends_a_job_that_is_still_running(client, monkeypatch):
    world = World()
    world.hold.add("lint")
    scripted(client, world)
    allow_start(client, monkeypatch)
    stand_in(monkeypatch)
    url = "/agenteats/workspace/friday/fast-track"
    started = client.post(url, headers={**headers(), **REFRESH}, json={"before": []}).json()["job"]
    assert started["status"] == "running"
    reset = client.post(
        "/agenteats/workspace/friday/actions",
        headers=headers(),
        json={
            "request_id": "66666666-6666-4666-8666-666666666666",
            "action": "start-over",
            "expected_run_id": None,
            "params": {},
        },
    )
    assert reset.status_code == 200, reset.text
    after = client.get(url, headers=headers()).json()["job"]
    assert after["status"] == "ended"
    sent = len(world.calls)
    client.get(url, headers=headers())
    assert len(world.calls) == sent, "nothing was sent after the reset"


def test_the_relay_tells_its_observers_of_each_new_command_once(client, monkeypatch):
    stand_in(monkeypatch)
    seen = []
    client.app.state.lab_actions.observers.append(lambda *args: seen.append(args))
    body = {
        "request_id": "77777777-7777-4777-8777-777777777777",
        "action": "lint",
        "expected_run_id": None,
        "params": {},
    }
    first = client.post("/agenteats/workspace/friday/actions", headers=headers(), json=body)
    again = client.post("/agenteats/workspace/friday/actions", headers=headers(), json=body)
    assert first.status_code == again.status_code == 200
    assert seen == [("friday", "lint", body["request_id"])]


def test_an_older_save_cancelled_midway_cannot_land_after_a_newer_one(client, monkeypatch):
    import threading
    import time

    store = JobStore(HostPorts(client.app).root)
    landed = []
    first = threading.Event()

    def write(root, name, value):
        if not first.is_set():
            first.set()
            time.sleep(0.3)
        landed.append(value["n"])

    monkeypatch.setattr(actions, "write_job", write)

    async def main():
        older = asyncio.create_task(store.save("friday", {"n": 1}))
        while not first.is_set():
            await asyncio.sleep(0.01)
        older.cancel()
        await asyncio.gather(older, return_exceptions=True)
        await store.save("friday", {"n": 2})
        await asyncio.sleep(0.5)

    asyncio.run(main())
    assert landed[-1] == 2, landed


def test_an_observer_that_raises_neither_breaks_the_command_nor_leaks_its_slot(
    client, monkeypatch, caplog
):
    stand_in(monkeypatch)

    def broken(*_args):
        raise RuntimeError("observer failed")

    client.app.state.lab_actions.observers.append(broken)
    with caplog.at_level("WARNING"):
        for number in (1, 2):
            body = {
                "request_id": f"8888888{number}-8888-4888-8888-888888888888",
                "action": "check",
                "expected_run_id": None,
                "params": {},
            }
            answer = client.post(
                "/agenteats/workspace/friday/actions", headers=headers(), json=body
            )
            assert answer.status_code == 200, (number, answer.text)
            for _ in range(100):
                done = client.get(
                    f"/agenteats/workspace/friday/actions/{body['request_id']}", headers=headers()
                ).json()
                if done["status"] != "running":
                    break
                time.sleep(0.02)
    assert "observer" in " ".join(record.getMessage() for record in caplog.records).lower()
