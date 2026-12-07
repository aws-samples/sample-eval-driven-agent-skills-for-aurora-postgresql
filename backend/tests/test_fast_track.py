"""The host's fast-track job: step order, dependencies, resume, stop, restart and failures.

The job runs against a scripted lab (``World``): every action it submits is recorded, completes
at once and moves the live run as the real command does. Time is faked, so the waits keep their
real values and cost nothing.
"""

import asyncio
import json
import os
from pathlib import Path
from uuid import UUID

import pytest
from workshop_backend import fast_track_plan as plan
from workshop_backend import run_journal
from workshop_backend.fast_track import (
    Credentials,
    FastTrackJobs,
    Rejected,
    Timing,
)

RUN = "friday-20261001T120000Z-12345678"
DENIAL = "Refused by policy: DENIED: Tool Execution Denied"


def ids(lab):
    return [step.id for step in plan.steps_for(lab)]


class FakeTiming(Timing):
    def __init__(self):
        self.t = 0.0
        self.slept = []

    def monotonic(self):
        return self.t

    async def sleep(self, seconds):
        self.slept.append(seconds)
        self.t += seconds
        await asyncio.sleep(0)

    def stamp(self):
        return f"2026-11-23T12:00:{int(self.t) % 60:02d}+00:00"


class Store:
    def __init__(self):
        self.saved = {}

    async def load(self, lab):
        return json.loads(json.dumps(self.saved[lab])) if lab in self.saved else None

    async def save(self, lab, state):
        self.saved[lab] = json.loads(json.dumps(state))


class World:
    """Friday's or Sunday's host as the job sees it."""

    def __init__(self, lab="friday", agent_polls=2):
        self.lab = lab
        self.run = RUN.replace("friday", lab)
        self.state = "none"
        self.run_id = None
        self.calls = []
        self.jobs = {}
        self.script = {}
        self.reject = {}
        self.confirmed = False
        self.grader_answer = ("open", "")
        self.skill = "# skill"
        self.agent_sends = []
        self.agent_rejects = []
        self.agent_polls = agent_polls
        self.agent_reads = {}
        self.agent_started = set()
        self.agent_hang = False
        self.hold = set()
        self.held = {}
        self.yields = 0
        self.live_script = []
        self.hooks = {}
        self.recovered = None
        self.never_confirm = False
        self.silent = set()
        self.vanish = False
        self.investigating = None

    async def pause(self):
        for _ in range(self.yields):
            await asyncio.sleep(0)

    async def live(self, lab):
        await self.pause()
        if self.live_script:
            return self.live_script.pop(0)
        return {"state": self.state, "run_id": self.run_id, "recovered": self.recovered}

    async def order_confirmed(self, lab):
        return self.confirmed and not self.never_confirm

    async def grader(self, lab):
        return self.grader_answer

    async def skill_text(self, lab):
        return self.skill

    async def job(self, lab, request_id):
        await self.pause()
        if self.jobs.get(request_id, {}).get("action") in self.silent:
            return None
        return self.jobs.get(request_id)

    async def submit(self, lab, action, request_id, expected_run):
        await self.pause()
        self.calls.append((action, request_id, expected_run))
        if action in self.hooks:
            self.hooks[action]()
        queue = self.reject.get(action)
        if queue:
            raise Rejected(409, queue.pop(0))
        override = (self.script.get(action) or [{}]).pop(0) if self.script.get(action) else {}
        job = self.build(action, request_id, override)
        if action in self.hold:
            # A command still running: it settles when the test releases it.
            self.held[request_id] = {**job, "status": "completed"}
            job = {**job, "status": "running", "result": None}
        self.jobs[request_id] = job
        if job["status"] == "completed" and job["result"]["outcome"] == "done":
            self.effect(action)
        return job

    def release(self, action):
        """Settle every held command of ``action`` as done."""
        for request_id, job in list(self.held.items()):
            if job["action"] == action:
                self.jobs[request_id] = self.held.pop(request_id)
                self.effect(action)

    def effect(self, action):
        if action == "live-start":
            self.state, self.run_id = "started", self.run
        elif action == "live-inject":
            self.state = "incident"
        elif action == "live-stop":
            self.state, self.run_id = "stopped", None
        elif action == "live-finish":
            self.state = "finished"
        elif action == "live-checkout" and self.state == "incident":
            self.confirmed = True

    def build(self, action, request_id, override):
        result = {
            "outcome": "done",
            "run_id": self.run_id,
            "stop": None,
            "policy_refusal": DENIAL if action == "live-terminate-settlement" else None,
        }
        result.update(override.get("result", {}))
        job = {
            "request_id": request_id,
            "action": action,
            "status": override.get("status", "completed"),
            "checkout": override.get("checkout", {"kitchen_tickets": 1}),
            "reason": override.get("reason"),
            "result": result,
        }
        return job

    async def start_agent(self, lab, request_id, skill, credentials):
        if self.agent_rejects:
            raise Rejected(*self.agent_rejects.pop(0))
        self.agent_sends.append((request_id, skill, credentials.owner))
        self.agent_started.add(request_id)
        self.calls.append(("agent", request_id, None))
        if self.agent_hang:
            await asyncio.Event().wait()
        return {"id": request_id, "status": "RUNNING"}

    async def agent(self, request_id):
        if request_id not in self.agent_started:
            return None
        if self.vanish:
            return None
        reads = self.agent_reads[request_id] = self.agent_reads.get(request_id, 0) + 1
        done = reads > self.agent_polls
        return {"id": request_id, "status": "COMPLETE" if done else "RUNNING"}

    async def running_agent(self, lab, owner):
        return self.investigating

    def actions(self):
        return [call[0] for call in self.calls]


def credentials():
    return Credentials(
        client_id="auth:cognito:abc", token="t", refresh_token="r", owner="client:1", subject="abc"
    )


def jobs_for(world, store=None):
    return FastTrackJobs(world, store or Store(), FakeTiming())


async def settle(jobs, lab, *, states=("complete", "stopped", "ended")):
    for _ in range(100_000):
        view = await jobs.view(lab)
        if view and view["status"] in states:
            return view
        await asyncio.sleep(0)
    raise AssertionError(f"never settled: {view}")


def run(coroutine):
    return asyncio.run(coroutine)


@pytest.mark.parametrize("lab", plan.FAST_LABS)
def test_step_list_is_the_documents_and_names_each_steps_dependencies(lab):
    steps = plan.steps_for(lab)
    document = json.loads(plan.STEPS_FILE.read_text())["labs"][lab]
    assert [step.id for step in steps] == [raw["id"] for raw in document["steps"]]
    assert {step.lane for step in steps} == {"live", "files", "agent"}
    agent = plan.step_named(lab, "agent")
    assert agent.after == ("start-incident", "check-skill")
    assert plan.step_named(lab, "finish").after == ("submit",)
    assert "{lead}" not in "".join(step.text + step.label for step in steps)


def test_friday_runs_every_step_once_in_dependency_order():
    async def main():
        world = World()
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        view = await settle(jobs, "friday")
        return world, view

    world, view = run(main())
    assert view["status"] == "complete"
    actions = world.actions()
    expected_once = [step.action or "agent" for step in plan.steps_for("friday")]
    for action in expected_once:
        # Place order and Try order again are the same command; the incident's own order is a third.
        assert action in actions
    assert actions.count("live-checkout") == 3
    first = {action: actions.index(action) for action in set(actions)}
    assert first["live-start"] < first["live-checkout"] < first["live-inject"]
    assert first["solution-skill"] < first["lint"] < first["agent"]
    assert first["live-inject"] < first["agent"]
    # Nothing of the finish phase runs before the agent's run has ended, and Finish is last.
    for action in ("solution-grader", "live-terminate-settlement", "check", "submit"):
        assert first[action] > first["agent"]
    assert actions[-1] == "live-finish"
    assert actions.index("submit") < actions.index("live-finish")
    assert [s["status"] for s in view["steps"]] == ["done"] * len(plan.steps_for("friday"))


def test_the_incident_is_followed_by_its_own_order_before_the_agent_starts():
    async def main():
        world = World()
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        await settle(jobs, "friday")
        return world

    world = run(main())
    actions = world.actions()
    inject = actions.index("live-inject")
    assert actions[inject + 1] == "live-checkout"
    assert inject + 1 < actions.index("agent")


def test_sunday_runs_its_own_repairs():
    async def main():
        world = World("superbowl")
        jobs = jobs_for(world)
        await jobs.start("superbowl", [], credentials())
        view = await settle(jobs, "superbowl")
        return world, view

    world, view = run(main())
    assert view["status"] == "complete"
    repairs = [a for a in world.actions() if a.startswith("live-") and a not in plan_base()]
    assert repairs == ["live-repair-consumer", "live-release-horizon", "live-vacuum"]


def plan_base():
    return {"live-start", "live-checkout", "live-inject", "live-finish"}


def test_steps_done_before_the_press_are_never_run_again():
    async def main():
        world = World()
        world.state, world.run_id, world.confirmed = "incident", RUN, True
        before = ids("friday")[:5]
        jobs = jobs_for(world)
        await jobs.start("friday", before, credentials())
        view = await settle(jobs, "friday")
        return world, view, before

    world, view, before = run(main())
    assert view["status"] == "complete"
    ran = set(world.actions())
    for step in plan.steps_for("friday")[:5]:
        if step.action != "live-checkout":
            assert step.action not in ran
    # Only the order after the repairs runs: Place order and the incident's own order were done.
    assert world.actions().count("live-checkout") == 1
    assert view["before"] == before
    assert "agent" in ran


def test_a_second_press_returns_the_running_job_and_runs_nothing_twice():
    async def main():
        world = World()
        jobs = jobs_for(world)
        first = await jobs.start("friday", [], credentials())
        second = await jobs.start("friday", [], credentials())
        await settle(jobs, "friday")
        return world, first, second

    world, first, second = run(main())
    assert first["id"] == second["id"]
    assert world.actions().count("live-start") == 1
    assert world.actions().count("agent") == 1


def test_a_press_after_the_job_ended_starts_a_new_one():
    async def main():
        world = World()
        jobs = jobs_for(world)
        first = await jobs.start("friday", [], credentials())
        await settle(jobs, "friday")
        second = await jobs.start("friday", ids("friday")[:-1], credentials())
        return first, second

    first, second = run(main())
    assert first["id"] != second["id"]


def test_stop_ends_the_job_and_submits_nothing_more_but_leaves_the_agent_running():
    async def main():
        world = World(agent_polls=10_000)
        store = Store()
        jobs = jobs_for(world, store)
        await jobs.start("friday", [], credentials())
        for _ in range(5_000):
            if "agent" in world.actions():
                break
            await asyncio.sleep(0)
        stopped = await jobs.stop("friday")
        calls = len(world.calls)
        for _ in range(200):
            await asyncio.sleep(0)
        restored = await jobs_for(world, store).view("friday")
        return world, stopped, calls, restored

    world, stopped, calls, restored = run(main())
    assert stopped["status"] == "ended"
    assert stopped["agent"] == restored["agent"] == world.agent_sends[0][0]
    assert len(world.calls) == calls
    assert "solution-grader" not in world.actions()
    assert world.agent_sends


def test_stop_does_not_let_a_command_still_running_finish_a_step_for_the_job():
    async def main():
        world = World()
        world.hold.add("lint")
        store = Store()
        jobs = FastTrackJobs(world, store, FakeTiming())
        await jobs.start("friday", [], credentials())
        for _ in range(5_000):
            if "lint" in world.actions():
                break
            await asyncio.sleep(0)
        stopped = await jobs.stop("friday")
        world.release("lint")
        for _ in range(500):
            await asyncio.sleep(0)
        return world, stopped, store.saved["friday"], await jobs.view("friday")

    world, stopped, saved, view = run(main())
    assert stopped["status"] == "ended"
    assert "check-skill" not in saved["done"]
    assert view["status"] == "ended"
    assert "agent" not in world.actions()


def test_stop_during_an_agent_start_the_service_admitted_records_that_run():
    async def main():
        world = World(agent_polls=10_000)
        world.agent_hang = True
        store = Store()
        jobs = jobs_for(world, store)
        await jobs.start("friday", [], credentials())
        for _ in range(5_000):
            if world.agent_started:
                break
            await asyncio.sleep(0)
        stopped = await jobs.stop("friday")
        return world, store, stopped, await jobs_for(world, store).view("friday")

    world, store, stopped, restored = run(main())
    (request_id,) = world.agent_started
    assert stopped["status"] == "ended"
    assert stopped["agent"] == request_id
    assert store.saved["friday"]["agent"] == request_id
    assert restored["agent"] == request_id


def test_stop_still_ends_the_job_when_the_agent_lookup_fails(caplog):
    async def main():
        world = World(agent_polls=10_000)
        world.agent_hang = True
        store = Store()
        jobs = jobs_for(world, store)
        await jobs.start("friday", [], credentials())
        for _ in range(5_000):
            if world.agent_started:
                break
            await asyncio.sleep(0)

        async def broken(_request_id):
            raise RuntimeError("agent service unreachable")

        world.agent = broken
        stopped = await jobs.stop("friday")
        return store, stopped

    store, stopped = run(main())
    assert stopped["status"] == "ended"
    assert stopped["agent"] is None
    assert store.saved["friday"]["status"] == "ended"
    assert "agent service unreachable" in caplog.text


def test_stop_during_an_agent_start_the_service_never_admitted_names_no_run():
    async def main():
        world = World(agent_polls=10_000)
        world.agent_rejects = [(503, "The agent service is busy.")] * 5
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        for _ in range(5_000):
            if not world.agent_rejects[4:]:
                break
            await asyncio.sleep(0)
        return await jobs.stop("friday")

    assert run(main())["agent"] is None


def test_a_job_the_process_does_not_own_is_reported_stopped_after_a_restart():
    async def main():
        world = World()
        store = Store()
        await store.save(
            "friday",
            {
                "id": "11111111-1111-4111-8111-111111111111",
                "lab": "friday",
                "status": "running",
                "phase": "setup",
                "run": RUN,
                "started_at": "2026-11-23T12:00:00+00:00",
                "finished_at": None,
                "owns": True,
                "before": [],
                "agent": None,
                "requests": {},
                "retries": {},
                "steps": {},
                "problem": None,
                "note": None,
            },
        )
        jobs = FastTrackJobs(world, store, FakeTiming())
        view = await jobs.view("friday")
        again = await jobs.view("friday")
        return view, again, store.saved["friday"], world

    view, again, saved, world = run(main())
    assert view["status"] == "stopped"
    assert view["problem"]["reason"] == plan.RESTART_REASON
    assert again["status"] == "stopped"
    assert saved["status"] == "stopped"
    assert world.calls == []


def test_a_new_press_after_a_restart_runs_only_what_is_left():
    async def main():
        world = World()
        world.state, world.run_id, world.confirmed = "incident", RUN, True
        store = Store()
        await store.save("friday", {"id": "x", "lab": "friday", "status": "running"})
        jobs = FastTrackJobs(world, store, FakeTiming())
        stopped = await jobs.view("friday")
        await jobs.start("friday", ids("friday")[:5], credentials())
        view = await settle(jobs, "friday")
        return stopped, view, world

    stopped, view, world = run(main())
    assert stopped["status"] == "stopped"
    assert view["status"] == "complete"
    assert "live-start" not in world.actions()


def test_a_step_that_fails_stops_the_job_with_its_reason_and_starts_nothing_more():
    async def main():
        world = World()
        failing = {"result": {"outcome": "not_passed", "stop": "SKILL.md needs a step."}}
        world.script["lint"] = [failing] * 3
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        view = await settle(jobs, "friday")
        return world, view

    world, view = run(main())
    assert view["status"] == "stopped"
    assert view["problem"]["step"] == "check-skill"
    assert view["problem"]["reason"] == "SKILL.md needs a step."
    assert "agent" not in world.actions()
    assert world.actions().count("lint") == plan.RETRY_MAX + 1
    assert next(s for s in view["steps"] if s["id"] == "check-skill")["status"] == "failed"


def test_a_failed_setup_step_runs_again_by_itself_and_the_job_goes_on():
    async def main():
        world = World()
        world.script["lint"] = [{"result": {"outcome": "not_passed"}}]
        timing = FakeTiming()
        jobs = FastTrackJobs(world, Store(), timing)
        await jobs.start("friday", [], credentials())
        view = await settle(jobs, "friday")
        return world, view, timing

    world, view, timing = run(main())
    assert view["status"] == "complete"
    assert world.actions().count("lint") == 2
    ids_used = [call[1] for call in world.calls if call[0] == "lint"]
    assert len(set(ids_used)) == 2
    assert plan.RETRY_PAUSE_SECONDS in timing.slept


def test_the_retry_line_stays_until_the_step_it_names_is_done():
    async def main():
        world = World()
        world.script["lint"] = [{"result": {"outcome": "not_passed", "stop": "No step yet."}}]
        store = Store()
        lines = []
        original = store.save

        async def spy(lab, state):
            await original(lab, state)
            if state["retry"] and state["requests"].get("check-skill"):
                lines.append((state["retry"]["line"], state["note"]))

        store.save = spy
        jobs = FastTrackJobs(world, store, FakeTiming())
        await jobs.start("friday", [], credentials())
        views = []
        for _ in range(100_000):
            view = await jobs.view("friday")
            views.append(view["note"])
            if view["status"] == "complete":
                break
            await asyncio.sleep(0)
        return lines, views, view

    lines, views, view = run(main())
    line = "Check my skill failed: No step yet. Trying again (attempt 2 of 3)."
    assert lines, "the line was kept after the new request was sent"
    assert {saved for saved, _ in lines} == {line}
    assert line in views
    assert view["note"] is None, "gone once the step is done"


def test_a_policy_refusal_in_setup_is_never_run_again():
    async def main():
        world = World()
        world.script["lint"] = [
            {"result": {"outcome": "refused", "policy_refusal": "Refused by policy: DENIED: x"}}
        ]
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        return world, await settle(jobs, "friday")

    world, view = run(main())
    assert view["status"] == "stopped"
    assert world.actions().count("lint") == 1


def test_a_run_the_participant_started_is_not_the_jobs_to_reset():
    async def main():
        world = World()
        world.state, world.run_id = "started", RUN
        jobs = jobs_for(world)
        view = await jobs.start("friday", [], credentials())
        return view

    view = run(main())
    assert view["owns"] is False
    assert view["run"] == RUN


def test_a_run_fast_track_started_is_reset_after_a_failed_start_incident():
    async def main():
        world = World()
        world.script["live-inject"] = [{"status": "refused", "result": {"outcome": "refused"}}]
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        return world, await settle(jobs, "friday")

    world, view = run(main())
    assert view["status"] == "complete"
    actions = world.actions()
    assert actions.count("live-stop") == 1
    assert actions.count("live-start") == 2
    assert actions.index("live-stop") < actions.index("live-start", actions.index("live-stop"))


def test_a_manual_retry_that_must_reset_first_resets_and_then_runs_the_step():
    async def main():
        world = World()
        # Each Start traffic leaves a started run behind and then fails, until the script runs out.
        world.hooks["live-start"] = lambda: (
            setattr(world, "state", "started"),
            setattr(world, "run_id", RUN),
        )
        failing = {"status": "refused", "result": {"outcome": "refused"}}
        world.script["live-start"] = [failing] * 3
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        stopped = await settle(jobs, "friday")
        assert stopped["problem"]["step"] == "start-traffic"
        stops = world.actions().count("live-stop")
        await jobs.retry("friday")
        return world, stops, await settle(jobs, "friday")

    world, stops, view = run(main())
    assert view["status"] == "complete", view["problem"]
    assert world.actions().count("live-stop") == stops + 1, "the leftover run was reset first"


def test_a_run_the_participant_started_is_left_alone_when_the_incident_fails():
    async def main():
        world = World()
        world.state, world.run_id = "started", RUN
        world.script["live-inject"] = [{"status": "refused", "result": {"outcome": "refused"}}]
        jobs = jobs_for(world)
        await jobs.start("friday", ["start-traffic", "place-order"], credentials())
        return world, await settle(jobs, "friday")

    world, view = run(main())
    assert view["status"] == "stopped"
    assert view["problem"]["step"] == "start-incident"
    assert "live-stop" not in world.actions()
    assert world.actions().count("live-inject") == 1


def test_a_busy_host_is_waited_for_and_the_request_sent_again_with_a_new_id():
    async def main():
        world = World()
        world.reject["live-start"] = ["Another command for this lab is running"]
        timing = FakeTiming()
        jobs = FastTrackJobs(world, Store(), timing)
        await jobs.start("friday", [], credentials())
        view = await settle(jobs, "friday")
        return world, view, timing

    world, view, timing = run(main())
    assert view["status"] == "complete"
    assert plan.RESEND_SECONDS in timing.slept
    assert world.actions().count("live-start") == 2


def test_a_refusal_that_outlasts_the_grace_stops_the_job_with_what_the_host_said():
    async def main():
        world = World()
        world.reject["live-start"] = ["Inspect the current run before this action"] * 1_000
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        return await settle(jobs, "friday")

    view = run(main())
    assert view["status"] == "stopped"
    assert view["problem"]["reason"] == "Inspect the current run before this action"


def test_try_terminating_counts_only_this_runs_expected_denial():
    async def main(result):
        world = World()
        world.script["live-terminate-settlement"] = [{"result": result}]
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        return world, await settle(jobs, "friday")

    world, view = run(main({"policy_refusal": "Gateway call failed: UNAVAILABLE"}))
    assert view["status"] == "stopped"
    assert view["problem"]["step"] == "try-terminate"
    assert "live-checkpoint" not in world.actions()
    world, view = run(main({"run_id": "friday-20250101T000000Z-aaaaaaaa"}))
    assert view["problem"]["reason"] == plan.FAST_EARLIER_RUN_DENIAL


def test_sundays_order_after_the_repairs_needs_exactly_one_kitchen_ticket():
    async def main():
        world = World("superbowl")
        orders = [{"checkout": {"kitchen_tickets": 1}}, {"checkout": {"kitchen_tickets": 1}}]
        world.script["live-checkout"] = [*orders, {"checkout": {"kitchen_tickets": 0}}]
        jobs = jobs_for(world)
        await jobs.start("superbowl", [], credentials())
        return world, await settle(jobs, "superbowl")

    world, view = run(main())
    assert view["status"] == "stopped"
    assert view["problem"]["step"] == "order-after-repair"
    assert view["problem"]["reason"] == plan.FAST_NO_TICKET
    assert "live-finish" not in world.actions()


def test_a_stopped_job_is_retried_from_the_step_it_stopped_at():
    async def main():
        world = World("superbowl")
        orders = [{}, {}, {"checkout": {"kitchen_tickets": 0}}]
        world.script["live-checkout"] = orders
        jobs = jobs_for(world)
        await jobs.start("superbowl", [], credentials())
        stopped = await settle(jobs, "superbowl")
        count = world.actions().count("live-start")
        await jobs.retry("superbowl", "order-after-repair")
        view = await settle(jobs, "superbowl", states=("complete",))
        return world, stopped, view, count

    world, stopped, view, count = run(main())
    assert stopped["status"] == "stopped"
    assert view["status"] == "complete"
    assert world.actions().count("live-start") == count
    assert world.actions()[-1] == "live-finish"


def test_the_agent_gets_the_skill_as_saved_and_the_participants_owner():
    async def main():
        world = World()
        world.skill = "# my skill [request_checkpoint]"
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        await settle(jobs, "friday")
        return world

    world = run(main())
    assert world.agent_sends == [
        (world.agent_sends[0][0], "# my skill [request_checkpoint]", "client:1")
    ]


def test_a_refused_agent_run_is_asked_for_again_with_the_resend_wait_then_given_up():
    async def main():
        world = World()
        world.agent_rejects = [(429, "busy")] * 20
        timing = FakeTiming()
        jobs = FastTrackJobs(world, Store(), timing)
        await jobs.start("friday", [], credentials())
        return world, await settle(jobs, "friday"), timing

    world, view, timing = run(main())
    assert view["status"] == "stopped"
    assert view["problem"]["step"] == "agent"
    assert view["problem"]["reason"] == plan.AGENT_UNREACHABLE
    assert timing.slept.count(plan.AGENT_RESEND_SECONDS) == plan.AGENT_SENDS_MAX - 1
    assert "solution-grader" not in world.actions()


def test_refused_agent_start_keeps_one_private_request_and_no_phantom_run_after_stop_or_reload():
    async def main():
        world = World("superbowl")
        store = Store()
        attempts = []

        async def unavailable(lab, request_id, skill, identity):
            attempts.append(request_id)
            assert store.saved[lab]["agent_request"] == request_id
            assert (await jobs.view(lab))["agent"] is None
            raise Rejected(503, "The live agent is unavailable")

        world.start_agent = unavailable
        jobs = jobs_for(world, store)
        await jobs.start(world.lab, [], credentials())
        stopped = await settle(jobs, world.lab)
        ended = await jobs.stop(world.lab)
        restored = await jobs_for(world, store).view(world.lab)
        assert stopped["status"] == "stopped"
        assert stopped["problem"]["step"] == "agent"
        assert ended["status"] == restored["status"] == "ended"
        for view in (stopped, ended, restored):
            assert view["agent"] is None
            assert attempts[0] not in json.dumps(view)
        assert len(attempts) == plan.AGENT_SENDS_MAX
        assert len(set(attempts)) == 1
        assert not world.agent_started

    run(main())


@pytest.mark.parametrize("legacy", [True, False], ids=["old-reservation", "current-reservation"])
@pytest.mark.parametrize("admitted", [True, False], ids=["started", "never-started"])
def test_restart_checks_an_unconfirmed_reservation_against_the_agent_records(legacy, admitted):
    async def main():
        world = World("superbowl")
        store = Store()
        request = "00000000-0000-4000-8000-000000000009"
        saved = {
            "id": "00000000-0000-4000-8000-000000000001",
            "lab": world.lab,
            "status": "running",
            "agent": request if legacy else None,
        }
        if not legacy:
            saved["agent_request"] = request
        if admitted:
            world.agent_started.add(request)
        await store.save(world.lab, saved)
        view = await jobs_for(world, store).view(world.lab)
        assert view["status"] == "stopped"
        assert view["agent"] == (request if admitted else None)
        assert store.saved[world.lab]["agent_request"] == request
        assert not world.agent_sends

    run(main())


def test_a_start_is_refused_while_a_stopped_jobs_agent_run_still_investigates():
    async def main():
        world = World()
        world.investigating = "00000000-0000-4000-8000-0000000000aa"
        jobs = jobs_for(world)
        with pytest.raises(Rejected) as refused:
            await jobs.start("friday", [], credentials())
        assert refused.value.status == 409
        assert refused.value.reason == plan.AGENT_STILL_RUNNING
        assert "earlier Fast track investigation" in refused.value.reason
        assert world.calls == [], "nothing ran"
        assert await jobs.view("friday") is None
        world.investigating = None
        started = await jobs.start("friday", [], credentials())
        assert started["status"] == "running"
        await settle(jobs, "friday")

    run(main())


def test_the_page_read_survives_an_agent_lookup_that_fails_on_a_restarted_job(caplog):
    async def main():
        world = World("superbowl")
        store = Store()
        request = "00000000-0000-4000-8000-000000000009"
        await store.save(
            world.lab,
            {
                "id": "00000000-0000-4000-8000-000000000001",
                "lab": world.lab,
                "status": "running",
                "agent": None,
                "agent_request": request,
            },
        )

        async def broken(_request_id):
            raise RuntimeError("agent service unreachable")

        working = world.agent
        world.agent = broken
        jobs = jobs_for(world, store)
        view = await jobs.view(world.lab)
        assert view["status"] == "stopped"
        assert view["agent"] is None
        assert store.saved[world.lab]["agent_request"] == request
        # The lookup works again and the service admitted the run: the next read records it.
        world.agent = working
        world.agent_started.add(request)
        assert (await jobs.view(world.lab))["agent"] == request
        assert store.saved[world.lab]["agent"] == request
        # A confirmed answer is kept: it is not asked about again.
        world.agent_started.clear()
        assert (await jobs.view(world.lab))["agent"] == request

    run(main())
    assert "agent service unreachable" in caplog.text


def test_an_old_reservation_whose_lookup_fails_names_no_run_until_the_service_confirms(caplog):
    async def main():
        world = World("superbowl")
        store = Store()
        request = "00000000-0000-4000-8000-000000000009"
        await store.save(
            world.lab,
            {
                "id": "00000000-0000-4000-8000-000000000001",
                "lab": world.lab,
                "status": "running",
                "agent": request,
            },
        )
        working = world.agent

        async def broken(_request_id):
            raise RuntimeError("agent service unreachable")

        world.agent = broken
        jobs = jobs_for(world, store)
        view = await jobs.view(world.lab)
        assert view["agent"] is None, "the reserved ID is not a run until the service says so"
        world.agent = working
        world.agent_started.add(request)
        assert (await jobs.view(world.lab))["agent"] == request

    run(main())


def test_the_solution_grader_is_not_written_over_a_grader_that_passed():
    async def main(answer):
        world = World()
        world.grader_answer = answer
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        return world, await settle(jobs, "friday")

    world, view = run(main(("passed", "")))
    assert view["status"] == "complete"
    assert "solution-grader" not in world.actions()
    world, view = run(main(("blocked", plan.GRADER_FILE_UNREADABLE)))
    assert view["status"] == "stopped"
    assert view["problem"] == {
        "step": "solution-grader",
        "kind": "blocked",
        "reason": plan.GRADER_FILE_UNREADABLE,
    }
    assert "solution-grader" not in world.actions()


def test_a_missing_skill_stops_the_job_before_the_agent():
    async def main():
        world = World()

        async def missing(lab):
            raise Rejected(404, "SKILL.md is missing.")

        world.skill_text = missing
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        return world, await settle(jobs, "friday")

    world, view = run(main())
    assert view["problem"] == {"step": "agent", "kind": "blocked", "reason": "SKILL.md is missing."}
    assert "agent" not in world.actions()


def test_the_view_carries_each_steps_command_for_the_page():
    async def main():
        world = World()
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        return await settle(jobs, "friday")

    view = run(main())
    assert set(view["jobs"]) == {s.id for s in plan.steps_for("friday") if s.action}
    assert view["jobs"]["submit"]["action"] == "submit"
    assert view["agent"]
    assert "token" not in json.dumps(view)


def test_the_job_never_stores_credentials():
    async def main():
        world = World()
        store = Store()
        jobs = FastTrackJobs(world, store, FakeTiming())
        await jobs.start("friday", [], credentials())
        await settle(jobs, "friday")
        return store

    store = run(main())
    text = json.dumps(store.saved)
    for secret in ("auth:cognito:abc", '"r"', '"t"', "client:1"):
        assert secret not in text


def test_each_request_id_is_kept_before_it_is_sent():
    async def main():
        world = World()
        store = Store()
        seen = []
        original = world.submit

        async def spy(lab, action, request_id, expected_run):
            seen.append(request_id in store.saved["friday"]["requests"].values())
            return await original(lab, action, request_id, expected_run)

        world.submit = spy
        jobs = FastTrackJobs(world, store, FakeTiming())
        await jobs.start("friday", [], credentials())
        await settle(jobs, "friday")
        return seen

    seen = run(main())
    assert seen and all(seen)


# --- the view the page reads, pinned to the page's importer ---------------------------

FIXTURE = Path(__file__).with_name("fast-track-view.json")


class RecordingWorld(World):
    """A scripted lab whose jobs carry the full journal record the action route answers."""

    def build(self, action, request_id, override):
        job = super().build(action, request_id, override)
        result = job["result"]
        record = run_journal.public_record(
            f"20261123T120000000001Z-{request_id}.json",
            {
                "schema_version": run_journal.SCHEMA,
                "lab": self.lab,
                "request_id": request_id,
                "argv": [action],
                "locked": True,
                "started_at": "2026-11-23T12:00:00+00:00",
                "finished_at": "2026-11-23T12:00:05+00:00",
                "exit_code": {"done": 0, "not_passed": 1}.get(result["outcome"], 2),
                "outcome": result["outcome"],
                "stop": result["stop"],
                "policy_refusal": result["policy_refusal"],
                "summary": {},
                "files": [],
                "files_omitted": 0,
                "policy": [],
                "run_id": result["run_id"],
            },
        )
        return {
            "request_id": request_id,
            "action": action,
            "expected_run_id": None,
            "status": job["status"],
            "message": "Command finished. Read the recorded result.",
            "checkout": None,
            "reason": job["reason"],
            "started_at": "2026-11-23T12:00:00+00:00",
            "finished_at": "2026-11-23T12:00:05+00:00",
            "result": record,
        }


def view_fixture(monkeypatch):
    numbers = iter(range(1, 1_000))
    monkeypatch.setattr(
        "workshop_backend.fast_track.uuid4",
        lambda: UUID(f"00000000-0000-4000-8000-{next(numbers):012d}"),
    )

    async def main():
        world = RecordingWorld()
        world.state, world.run_id, world.confirmed = "incident", RUN, True
        failing = {"result": {"outcome": "not_passed", "stop": "Case 3 failed."}}
        world.script["check"] = [failing]
        jobs = jobs_for(world)
        todo = {"solution-grader", "solution-evaluator", "check-recovery", "submit", "finish"}
        before = [step for step in ids("friday") if step not in todo]
        await jobs.start("friday", before, credentials())
        stopped = await settle(jobs, "friday")
        restarted = FastTrackJobs(world, Store(), FakeTiming())
        restarted.store.saved["friday"] = {
            "id": "00000000-0000-4000-8000-0000000000aa",
            "lab": "friday",
            "status": "running",
        }
        restart = await restarted.view("friday")
        done = jobs_for(RecordingWorld())
        await done.start("friday", [], credentials())
        complete = await settle(done, "friday")
        silent = RecordingWorld()
        silent.never_confirm = True
        hand = jobs_for(silent)
        await hand.start("friday", [], credentials())
        manual = await settle(hand, "friday")
        moved = RecordingWorld()
        moved.hooks["lint"] = lambda: setattr(moved, "run_id", "friday-20250101T000000Z-aaaaaaaa")
        gone = jobs_for(moved)
        await gone.start("friday", [], credentials())
        changed = await settle(gone, "friday")
        return {
            "stopped": stopped,
            "restart": restart,
            "complete": complete,
            "manual": manual,
            "changed": changed,
        }

    return run(main())


def test_the_view_is_what_the_pages_importer_reads(monkeypatch):
    """``agenteats-app/src/lib/workshop/fast-track.test.ts`` parses the same file with the
    page's schema. Rewrite it with ``DAT432_WRITE_FAST_TRACK_FIXTURE=1``."""
    views = view_fixture(monkeypatch)
    assert views["stopped"]["problem"]["step"] == "check-recovery"
    assert views["restart"]["problem"]["kind"] == "restart"
    assert views["complete"]["status"] == "complete"
    assert views["manual"]["problem"]["kind"] == "manual"
    assert views["changed"]["problem"]["kind"] == "changed"
    text = json.dumps(views, indent=2, sort_keys=True) + "\n"
    if os.environ.get("DAT432_WRITE_FAST_TRACK_FIXTURE") == "1":
        FIXTURE.write_text(text)
    assert FIXTURE.read_text() == text


# --- review fixes: presses, resets, saves, unreadable records, `before` -------------------


def test_two_presses_at_once_make_one_job_and_send_each_command_once():
    async def main():
        world = World()
        world.yields = 3
        jobs = jobs_for(world)
        first, second = await asyncio.gather(
            jobs.start("friday", [], credentials()), jobs.start("friday", [], credentials())
        )
        await settle(jobs, "friday")
        return world, first, second

    world, first, second = run(main())
    assert first["id"] == second["id"]
    assert world.actions().count("live-start") == 1


def test_a_press_with_every_step_done_is_complete_at_once():
    async def main():
        world = World()
        jobs = jobs_for(world)
        view = await jobs.start("friday", ids("friday"), credentials())
        return world, view

    world, view = run(main())
    assert view["status"] == "complete"
    assert world.calls == []


def test_before_names_only_steps_the_lab_has_and_no_more_than_it_has():
    async def main(before):
        jobs = jobs_for(World())
        with pytest.raises(Rejected) as refused:
            await jobs.start("friday", before, credentials())
        return refused.value

    assert run(main(["start-traffic", "not-a-step"])).status == 422
    assert run(main(["start-traffic"] * 40)).status == 422


@pytest.mark.parametrize("seed", range(12))
def test_any_set_of_steps_done_before_the_press_runs_to_the_end(seed):
    mask = (seed + 1) * 0x9E3779B1
    chosen = [step for index, step in enumerate(ids("friday")) if (mask >> index) & 1]

    async def main():
        world = World()
        world.state, world.run_id, world.confirmed = "incident", RUN, True
        jobs = jobs_for(world)
        await jobs.start("friday", chosen, credentials())
        return await settle(jobs, "friday")

    assert run(main())["status"] == "complete", chosen


def test_retry_names_a_step_the_lab_has_and_the_one_the_job_stopped_at():
    async def main():
        world = World()
        world.script["lint"] = [{"result": {"outcome": "not_passed"}}] * 3
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        await settle(jobs, "friday")
        statuses = []
        for step in ("not-a-step", "submit"):
            with pytest.raises(Rejected) as refused:
                await jobs.retry("friday", step)
            statuses.append(refused.value.status)
        return statuses

    assert run(main()) == [422, 409]


def test_an_order_that_never_shows_stops_the_job_for_the_participant_to_do_by_hand():
    async def main():
        world = World()
        world.never_confirm = True
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        stopped = await settle(jobs, "friday")
        with pytest.raises(Rejected) as refused:
            await jobs.retry("friday")
        return world, stopped, refused.value

    world, stopped, refused = run(main())
    assert stopped["problem"]["kind"] == "manual"
    assert stopped["problem"]["step"] == "start-incident"
    assert refused.status == 409
    assert "live-stop" not in world.actions()
    assert world.actions().count("live-inject") == 1


class SlowStore(Store):
    """A store whose writes take turns, as a write in a worker thread does."""

    def __init__(self):
        super().__init__()
        self.open = 0
        self.most = 0
        self.order = []

    async def save(self, lab, state):
        snapshot = json.loads(json.dumps(state))
        self.open += 1
        self.most = max(self.most, self.open)
        for _ in range(5):
            await asyncio.sleep(0)
        self.order.append(snapshot["status"])
        self.saved[lab] = snapshot
        self.open -= 1


def test_saves_take_turns_and_the_last_one_is_the_latest_state():
    async def main():
        world = World()
        store = SlowStore()
        jobs = FastTrackJobs(world, store, FakeTiming())
        await jobs.start("friday", [], credentials())
        view = await settle(jobs, "friday")
        for _ in range(100):
            await asyncio.sleep(0)
        return store, view

    store, view = run(main())
    assert store.most == 1, "two writes were open at once"
    assert view["status"] == "complete"
    assert store.order[-1] == "complete", "a stale running state landed last"
    assert store.saved["friday"]["status"] == "complete"


def test_an_ended_save_is_not_written_over_a_newer_jobs_record():
    async def main():
        world = World()
        world.yields = 3
        store = SlowStore()
        jobs = FastTrackJobs(world, store, FakeTiming())
        await jobs.start("friday", [], credentials())
        for _ in range(30):
            await asyncio.sleep(0)
        original = jobs._cancel

        async def slow(run):
            for _ in range(300):
                await asyncio.sleep(0)
            await original(run)

        jobs._cancel = slow
        jobs.observe("friday", "start-over", "someone-else")
        second = await jobs.start("friday", [], credentials())
        jobs._cancel = original
        for _ in range(2_000):
            await asyncio.sleep(0)
        return second, store.saved["friday"]

    second, saved = run(main())
    assert saved["id"] == second["id"], "an old job's save landed over the new job's record"


def test_credentials_never_show_in_a_repr_and_are_dropped_when_the_job_is_over():
    secret = credentials()
    assert repr(secret) == "Credentials()"
    assert "auth:cognito" not in str(secret)

    async def main():
        jobs = jobs_for(World())
        await jobs.start("friday", [], secret)
        await settle(jobs, "friday")
        done = jobs._runs["friday"].credentials
        again = jobs_for(World())
        await again.start("friday", [], secret)
        await again.stop("friday")
        return done, again._runs["friday"].credentials

    assert run(main()) == (None, None)


def test_a_record_that_cannot_be_read_is_waited_for_and_the_command_never_sent_again():
    async def main(silent_for_good):
        world = World()
        world.hold.add("lint")
        world.silent = {"lint"}
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        view = await settle(jobs, "friday")
        return world, view

    world, view = run(main(True))
    assert view["status"] == "stopped"
    assert view["problem"]["kind"] == "unread"
    assert view["problem"]["step"] is None, "a new fast track is the way on"
    assert "could not read" in view["problem"]["reason"]
    assert world.actions().count("lint") == 1, "the command was sent again"


def test_a_changed_run_stops_the_job_for_a_new_fast_track_and_the_agent_checks_too():
    async def main(hook_action):
        world = World()
        world.hooks[hook_action] = lambda: setattr(
            world, "run_id", "friday-20250101T000000Z-aaaaaaaa"
        )
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        return world, await settle(jobs, "friday")

    world, view = run(main("lint"))
    assert view["problem"]["kind"] == "changed"
    assert view["problem"]["step"] is None
    assert "agent" not in world.actions()


def test_an_agent_run_that_keeps_vanishing_counts_toward_the_same_limit():
    async def main():
        world = World()
        world.vanish = True
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        return world, await settle(jobs, "friday")

    world, view = run(main())
    assert view["problem"]["reason"] == plan.AGENT_UNREACHABLE
    assert len(world.agent_sends) == plan.AGENT_SENDS_MAX
    assert {send[0] for send in world.agent_sends} == {view["agent"]}


def test_a_step_the_participant_already_did_by_hand_is_not_sent():
    async def main():
        world = World()
        world.live_script = [
            {"state": "none", "run_id": None, "recovered": None},
            {"state": "started", "run_id": RUN, "recovered": None},
        ]
        world.state, world.run_id = "started", RUN
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        return world, await settle(jobs, "friday")

    world, view = run(main())
    assert view["status"] == "complete"
    assert "live-start" not in world.actions()
    assert view["owns"] is False, "a run the participant started is never reset"


def test_finish_is_not_sent_for_a_run_already_recovered():
    async def main():
        world = World()

        def recovered():
            world.state, world.run_id, world.recovered = "finished", RUN, True

        world.hooks["solution-skill"] = recovered
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        return world, await settle(jobs, "friday")

    world, view = run(main())
    assert view["status"] == "complete"
    assert "live-finish" not in world.actions()


def test_a_reset_or_start_over_outside_the_job_ends_it_and_the_jobs_own_reset_does_not():
    async def main():
        world = World()
        world.yields = 2
        jobs = jobs_for(world)
        await jobs.start("friday", [], credentials())
        for _ in range(50):
            await asyncio.sleep(0)
        own = jobs._runs["friday"].state["requests"].setdefault("reset", str(UUID(int=7)))
        jobs.observe("friday", "live-stop", own)
        still = jobs._runs["friday"].state["status"]
        jobs.observe("friday", "live-checkout", "other")
        after_other_action = jobs._runs["friday"].state["status"]
        jobs.observe("friday", "start-over", "someone-else")
        ended = jobs._runs["friday"].state["status"]
        for _ in range(100):
            await asyncio.sleep(0)
        calls = len(world.calls)
        for _ in range(100):
            await asyncio.sleep(0)
        return (
            still,
            after_other_action,
            ended,
            calls == len(world.calls),
            await jobs.view("friday"),
        )

    still, other, ended, quiet, view = run(main())
    assert (still, other, ended) == ("running", "running", "ended")
    assert quiet, "nothing was sent after the reset"
    assert view["status"] == "ended"
