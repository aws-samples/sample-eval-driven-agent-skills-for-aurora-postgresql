"""Fast track's job: the host, not the page, runs Friday's and Sunday's fast track.

One job per lab runs the steps of ``labs/fast-track.json`` on three lanes side by side (the live
run, the participant's files, the agent), each lane in order, a step only once the steps it
``after`` names are done and the phase it belongs to is open. Setup runs up to the agent's
answer; the finish phase follows by itself. Every command goes through the same lab-action relay
a button uses, so the durable request records, the slots, the journal and the receipts are the
same ones. A page only reads the job: it may be hidden, closed or reloaded.

The job's state is kept in the request store, without credentials. The credentials the agent's
run needs live in this process only, so a host restart stops the job: the next read says so, and
a new press runs what is left (``before`` names what was already done).
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import uuid4

from workshop_backend import fast_track_plan as plan
from workshop_backend.fast_track_plan import Step

LOG = logging.getLogger("workshop_backend.fast_track")

#: How often a running command, a dependency or the phase is read.
POLL_SECONDS = 1.0
#: How often the agent's run is read, as Evaluate reads a comparison.
AGENT_POLL_SECONDS = 3.0
BUSY = "Another command for this lab is running"
ACTIVE = ("running",)
RUN_CHANGED = "Your run changed, so fast track stopped. Carry on by hand."
CANNOT_READ = (
    "Fast track could not read this step's result from the host, so it stopped without sending "
    "the step again. Check the step in Help, then start fast track again."
)
#: How long a step's record may stay unreadable before the job stops (the page's own grace).
UNREADABLE_SECONDS = plan.BLOCK_GRACE_SECONDS
UNEXPECTED = "Fast track stopped on an error. Carry on by hand, or start it again."
LANES: tuple[str, ...] = ("live", "files", "agent")
#: The stops a participant may run again; the others need a new fast track or are theirs to do.
RETRYABLE = ("failed", "blocked")


class Rejected(Exception):
    """The host refused a request before running anything: its status and plain reason."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status
        self.reason = reason

    @property
    def busy(self) -> bool:
        """Another command holds the slot: a wait, not a refusal of this step."""
        return self.reason.startswith(BUSY)


@dataclass(frozen=True)
class Credentials:
    """What the agent's run needs from the press, held in memory only.

    Attributes:
        client_id: The relay's participant identity.
        token: The access token the relay forwarded.
        refresh_token: The server-held refresh token.
        owner: The comparison owner, so the run is listed as this participant's.
        subject: The Cognito subject the access token verified as.
    """

    client_id: str = field(repr=False)
    token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    owner: str = field(repr=False)
    subject: str = field(repr=False)


class Timing:
    """Time, injectable so the real waits cost nothing in a test."""

    def monotonic(self) -> float:
        """Seconds on a clock that never goes back."""
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        """Wait."""
        await asyncio.sleep(seconds)

    def stamp(self) -> str:
        """The current time as an aware ISO instant."""
        return datetime.now(UTC).isoformat()


class Ports(Protocol):
    """What the job needs of the host: the lab's actions, its records and the agent."""

    async def submit(
        self, lab: str, action: str, request_id: str, expected_run: str | None
    ) -> dict[str, Any]:
        """Record and start one action (or answer a known request ID); Rejected when refused."""

    async def job(self, lab: str, request_id: str) -> dict[str, Any] | None:
        """One action request as the app may see it."""

    async def live(self, lab: str) -> dict[str, Any]:
        """The live run: ``state`` and ``run_id``."""

    async def order_confirmed(self, lab: str) -> bool:
        """The incident is established and the participant's own order during it is recorded."""

    async def grader(self, lab: str) -> tuple[str, str]:
        """``passed``, ``open`` or ``blocked`` with why, for the solution grader."""

    async def skill_text(self, lab: str) -> str:
        """SKILL.md as saved; Rejected with why not."""

    async def start_agent(
        self, lab: str, request_id: str, skill: str, credentials: Credentials
    ) -> dict[str, Any]:
        """Start the agent's one ungraded run; Rejected when the service refuses it."""

    async def agent(self, request_id: str) -> dict[str, Any] | None:
        """The agent's run: ``status``, or None when the service has none by this ID."""

    async def running_agent(self, lab: str, owner: str) -> str | None:
        """The ID of the owner's fast-track run of the agent on ``lab`` that is still
        investigating, or None. It outlives a stopped job and holds the lab."""


class Store(Protocol):
    """Where a lab's job state is kept between reads and across a restart."""

    async def load(self, lab: str) -> dict[str, Any] | None:
        """The saved state, or None."""

    async def save(self, lab: str, state: dict[str, Any]) -> None:
        """Save the state."""


@dataclass
class _Block:
    """A step that cannot go on: why, and whether its command failed or nothing was run."""

    reason: str
    kind: str = "blocked"


class _Run:
    """One lab's job in this process: its state, its credentials and its lane tasks."""

    def __init__(self, state: dict[str, Any], credentials: Credentials | None) -> None:
        self.state = state
        self.credentials = credentials
        self.tasks: list[asyncio.Task[None]] = []
        self.running: set[str] = set()
        self.reset_first = False
        #: A reserved agent request the service could not be asked about yet: the next read asks
        #: again, so only a confirmed answer is kept.
        self.unresolved = False

    @property
    def lab(self) -> str:
        return str(self.state["lab"])

    @property
    def active(self) -> bool:
        return bool(self.state["status"] == "running")

    @property
    def done(self) -> set[str]:
        return set(self.state["done"])


def fresh_state(lab: str, before: list[str], owns: bool, run: str | None, now: str) -> dict:
    """A new job's state: nothing sent, the steps in ``before`` already done."""
    known = {step.id for step in plan.steps_for(lab)}
    kept = [step.id for step in plan.steps_for(lab) if step.id in before and step.id in known]
    setup = [s.id for s in plan.steps_for(lab) if s.phase == "setup"]
    every = all(step.id in kept for step in plan.steps_for(lab))
    return {
        "id": str(uuid4()),
        "lab": lab,
        "status": "complete" if every else "running",
        "phase": "finish" if all(item in kept for item in setup) else "setup",
        "run": run,
        "started_at": now,
        "finished_at": now if every else None,
        "owns": owns,
        "before": kept,
        "done": list(kept),
        "agent_request": None,
        "agent": None,
        "requests": {},
        "retries": {},
        "problem": None,
        "note": None,
        "retry": None,
    }


class FastTrackJobs:
    """The host's fast-track jobs: one per lab, driven here and only read by the page."""

    def __init__(self, ports: Ports, store: Store, timing: Timing | None = None) -> None:
        self.ports = ports
        self.store = store
        self.timing = timing or Timing()
        self._runs: dict[str, _Run] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._saves: dict[str, asyncio.Lock] = {}

    def _lock(self, lab: str) -> asyncio.Lock:
        """The lab's lock: a press, a stop, a retry or a restart check never overlaps another."""
        return self._locks.setdefault(lab, asyncio.Lock())

    # --- the page's calls ------------------------------------------------------------

    async def start(self, lab: str, before: list[str], credentials: Credentials) -> dict[str, Any]:
        """Start the lab's job, or return the one already running.

        Raises:
            Rejected: ``before`` names a step the lab does not have, or more than it has.
        """
        known = {step.id for step in plan.steps_for(lab)}
        if len(before) > len(known) or not set(before) <= known:
            raise Rejected(422, "Fast track was told about steps this lab does not have.")
        async with self._lock(lab):
            await self._reconcile(lab)
            current = self._runs.get(lab)
            if current is not None and current.active:
                return await self._view(current)
            if await self.ports.running_agent(lab, credentials.owner) is not None:
                raise Rejected(409, plan.AGENT_STILL_RUNNING)
            live = await self.ports.live(lab)
            now = self.timing.stamp()
            running = live["state"] in plan.LEFT_RUNNING
            state = fresh_state(lab, before, not running, live["run_id"] if running else None, now)
            run = _Run(state, credentials if state["status"] == "running" else None)
            self._runs[lab] = run
            await self._save(run)
            if run.active:
                self._spawn(run)
            return await self._view(run)

    def running(self, lab: str) -> bool:
        """Only this process can drive a job. A restarted job requires a new participant choice."""
        run = self._runs.get(lab)
        return run is not None and run.active

    async def view(self, lab: str) -> dict[str, Any] | None:
        """The lab's job as the page reads it, or None when it has none."""
        async with self._lock(lab):
            await self._reconcile(lab)
        run = self._runs.get(lab)
        return await self._view(run) if run else None

    async def stop(self, lab: str) -> dict[str, Any] | None:
        """End the job: no step starts after this. A command already sent and the agent's run
        go on, as when the participant stops by hand."""
        async with self._lock(lab):
            await self._reconcile(lab)
            run = self._runs.get(lab)
            if run is None:
                return None
            if run.state["status"] in ("running", "stopped"):
                await self._end(run)
        return await self._view(run)

    def observe(self, lab: str, action: str, request_id: str) -> None:
        """A command the lab's relay just accepted: a reset or a start over that is not the
        job's own ends the job at once, so no step runs through it (the page asks first; this
        holds when a terminal or another page resets)."""
        run = self._runs.get(lab)
        if (
            run is None
            or action not in plan.ENDS_THE_JOB
            or run.state["status"]
            not in (
                "running",
                "stopped",
            )
        ):
            return
        if request_id == run.state["requests"].get("reset"):
            return
        run.state.update(status="ended", finished_at=self.timing.stamp(), note=None, retry=None)
        run.state["problem"] = None
        run.credentials = None
        asyncio.get_running_loop().create_task(self._end_later(run))

    async def _end_later(self, run: _Run) -> None:
        await self._cancel(run)
        await self._admit_cancelled_start(run)
        if self._runs.get(run.lab) is run:
            await self._save(run)

    async def _end(self, run: _Run) -> None:
        await self._cancel(run)
        await self._admit_cancelled_start(run)
        run.state.update(status="ended", finished_at=self.timing.stamp(), note=None, retry=None)
        run.state["problem"] = None
        run.credentials = None
        await self._save(run)

    async def _admit_cancelled_start(self, run: _Run) -> None:
        """Record an agent run the service admitted while the lane was cancelled mid-start.

        The cancelled call gave no acknowledgement, so the job holds only the reserved request
        ID. Asking the service the way a restart does lets the page explain a repair refusal.
        """
        state = run.state
        request = state["agent_request"]
        if request is None or state["agent"] is not None or "agent" in state["done"]:
            return
        admitted = await self._admitted(run.lab, request)
        if admitted is not None:
            state["agent"] = admitted

    async def _resolve_agent(self, run: _Run) -> None:
        """Record the run the service admitted for a reserved request, once it can say.

        An error from the lookup is logged and leaves the reservation unresolved (``agent``
        unset, ``agent_request`` kept), so the next read asks again; only a confirmed answer,
        a run or none, is kept.
        """
        state = run.state
        request = state["agent_request"]
        try:
            found = await self.ports.agent(request)
        except Exception:  # the page's read outlives the agent service's errors
            LOG.exception("Fast track for %s could not ask about agent run %s", run.lab, request)
            # An old job saved the unconfirmed reservation as its run: it is not one yet.
            state["agent"] = None
            return
        run.unresolved = False
        state["agent"] = request if found is not None else None
        if found is not None:
            await self._save(run)

    async def _admitted(self, lab: str, request: str) -> str | None:
        """The request ID when the agent service holds that run, else None.

        An error from the lookup is logged and answers None: a read, a stop or a reset must
        not fail because the agent service cannot say what it admitted.
        """
        try:
            found = await self.ports.agent(request)
        except Exception:  # the page's read and a Stop outlive the agent service's errors
            LOG.exception("Fast track for %s could not ask about agent run %s", lab, request)
            return None
        return request if found is not None else None

    async def retry(self, lab: str, step_id: str | None = None) -> dict[str, Any] | None:
        """Run the step the job stopped at once more, with its three attempts again.

        Raises:
            Rejected: 422 for a step the lab does not have; 409 when the job did not stop at a
                step that can run again, or at another step, or lost its credentials.
        """
        if step_id is not None and step_id not in {s.id for s in plan.steps_for(lab)}:
            raise Rejected(422, "This lab has no such step.")
        async with self._lock(lab):
            await self._reconcile(lab)
            run = self._runs.get(lab)
            problem = run.state["problem"] if run else None
            if (
                run is None
                or run.state["status"] != "stopped"
                or not problem
                or not problem["step"]
                or problem["kind"] not in RETRYABLE
            ):
                raise Rejected(409, "Fast track is not stopped at a step.")
            if step_id is not None and step_id != problem["step"]:
                raise Rejected(409, "Fast track stopped at another step.")
            if run.credentials is None:
                raise Rejected(409, plan.RESTART_REASON)
            step = plan.step_named(lab, problem["step"])
            run.state["retries"][step.id] = 0
            run.state["requests"].pop(step.id, None)
            run.state.update(
                status="running", problem=None, finished_at=None, note=None, retry=None
            )
            await self._decide_manual(run, step)
            await self._save(run)
            self._spawn(run)
        return await self._view(run)

    async def close(self) -> None:
        """Cancel every lane at shutdown; commands already sent are the relay's to finish."""
        for run in self._runs.values():
            await self._cancel(run)

    # --- state ------------------------------------------------------------------------

    async def _reconcile(self, lab: str) -> None:
        """A job saved as running that this process does not drive was stopped by a restart."""
        existing = self._runs.get(lab)
        if existing is not None:
            if existing.unresolved:
                await self._resolve_agent(existing)
            return
        saved = await self.store.load(lab)
        if saved is None:
            return
        state = {
            "done": [], "before": [], "requests": {}, "retries": {}, "problem": None,
            "note": None, "retry": None, "phase": "setup", "run": None, "owns": False, "agent": None,
            "agent_request": saved.get("agent"),
            "started_at": self.timing.stamp(), "finished_at": None, "lab": lab,
            **saved,
        }  # fmt: skip
        # Older jobs put a reserved ID in agent before the service admitted the run.
        # A restart can also fall between a successful start and saving its acknowledgement.
        run = _Run(state, None)
        request = state["agent_request"]
        run.unresolved = bool(
            request
            and ("agent_request" not in saved or state["agent"] is None)
            and "agent" not in state["done"]
        )
        self._runs[lab] = run
        if run.unresolved:
            await self._resolve_agent(run)
        if state["status"] == "running":
            state.update(status="stopped", finished_at=self.timing.stamp())
            state["problem"] = {"step": None, "kind": "restart", "reason": plan.RESTART_REASON}
            await self._save(run)

    async def _save(self, run: _Run) -> None:
        """Keep the state. Writes take turns, each taking the state as it is when its turn
        comes, so the last write is always the latest state. A store that cannot write is
        logged, and the job goes on in memory."""
        lock = self._saves.setdefault(run.lab, asyncio.Lock())
        async with lock:
            try:
                await self.store.save(run.lab, run.state)
            except Rejected as error:
                LOG.warning("Fast track state of %s was not saved: %s", run.lab, error.reason)

    async def _view(self, run: _Run) -> dict[str, Any]:
        state = run.state
        done = run.done
        steps = plan.steps_for(run.lab)
        problem = state["problem"]
        views = [self._status(run, step, done) for step in steps]
        jobs: dict[str, Any] = {}
        shown = {step.id for step in steps} | {"reset"}
        for key, request in list(state["requests"].items()):
            job = await self.ports.job(run.lab, request) if key in shown else None
            if job is not None:
                jobs[key] = job
        return {
            "id": state["id"],
            "lab": state["lab"],
            "status": state["status"],
            "phase": state["phase"],
            "run": state["run"],
            "started_at": state["started_at"],
            "finished_at": state["finished_at"],
            "owns": state["owns"],
            "before": state["before"],
            "agent": state["agent"],
            "problem": problem,
            "note": (state["retry"] or {}).get("line") or state["note"],
            "steps": [
                {
                    "id": step.id,
                    "status": status,
                    "reason": problem["reason"] if problem and problem["step"] == step.id else None,
                }
                for step, status in zip(steps, views, strict=True)
            ],
            "jobs": jobs,
        }

    def _status(self, run: _Run, step: Step, done: set[str]) -> str:
        problem = run.state["problem"]
        if step.id in done:
            return "done"
        if problem and problem["step"] == step.id:
            return "failed" if problem["kind"] == "failed" else "blocked"
        if step.id in run.running:
            return "running"
        if not run.active:
            return "waiting"
        lane = [s for s in plan.steps_for(run.lab) if s.lane == step.lane and s.id not in done]
        first = lane[0] if lane else None
        open_phase = step.phase == "setup" or run.state["phase"] == "finish"
        ready = first is step and open_phase and all(dep in done for dep in step.after)
        return "ready" if ready else "waiting"

    # --- driving ----------------------------------------------------------------------

    def _spawn(self, run: _Run) -> None:
        run.tasks = [asyncio.create_task(self._lane(run, lane)) for lane in LANES]

    async def _cancel(self, run: _Run) -> None:
        current = asyncio.current_task()
        tasks = [task for task in run.tasks if task is not current and not task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        run.running.clear()

    async def _lane(self, run: _Run, lane: str) -> None:
        try:
            await self._lane_steps(run, lane)
        except asyncio.CancelledError:
            raise
        except Exception:
            LOG.exception("Fast track lane %s of %s stopped on an error", lane, run.lab)
            await self._fail(run, None, _Block(UNEXPECTED))

    async def _lane_steps(self, run: _Run, lane: str) -> None:
        steps = [step for step in plan.steps_for(run.lab) if step.lane == lane]
        index = 0
        if lane == "live" and run.reset_first:
            run.reset_first = False
            if await self._reset(run) != "reset":
                return
        while index < len(steps) and run.active:
            step = steps[index]
            if step.id in run.done:
                index += 1
            elif not await self._ready(run, step):
                return
            else:
                outcome = await self._step(run, step)
                if outcome == "done":
                    index += 1
                elif outcome == "reset":
                    index = 0
                else:
                    return

    async def _ready(self, run: _Run, step: Step) -> bool:
        while run.active:
            open_phase = step.phase == "setup" or run.state["phase"] == "finish"
            if open_phase and all(dep in run.done for dep in step.after):
                return True
            await self.timing.sleep(POLL_SECONDS)
        return False

    async def _done_by_hand(self, run: _Run, step: Step) -> bool:
        """Whether the participant already did this step on this run since the press: Start
        traffic (a run is live) or Finish (the run is finished and recovered). Only before the
        step's first send, so a run a failed attempt left behind is never mistaken for it."""
        state = run.state
        if step.id in state["requests"] or state["retries"].get(step.id):
            return False
        live = await self.ports.live(run.lab)
        if step.id == "start-traffic" and live["state"] in plan.LEFT_RUNNING:
            state["owns"] = False
            return True
        return (
            step.id == "finish"
            and live["state"] == "finished"
            and live.get("recovered") is True
            and live["run_id"] == state["run"]
        )

    async def _step(self, run: _Run, step: Step) -> str:
        run.running.add(step.id)
        try:
            if step.id in ("start-traffic", "finish") and await self._done_by_hand(run, step):
                return await self._done(run, step)
            if step.id == "agent":
                return await self._agent(run, step)
            if step.id == "solution-grader":
                verdict, why = await self.ports.grader(run.lab)
                if verdict == "passed":
                    return await self._done(run, step)
                if verdict == "blocked":
                    return await self._fail(run, step.id, _Block(why))
            if step.id == "start-incident":
                return await self._incident(run, step)
            return await self._with_retries(run, step)
        finally:
            run.running.discard(step.id)

    async def _done(self, run: _Run, step: Step) -> str:
        state = run.state
        if step.id not in state["done"]:
            state["done"].append(step.id)
        state["note"] = None
        if (state["retry"] or {}).get("step") == step.id:
            state["retry"] = None
        if step.lane == "live":
            live = await self.ports.live(run.lab)
            if live["state"] in plan.LEFT_RUNNING:
                state["run"] = live["run_id"]
        steps = plan.steps_for(run.lab)
        if all(s.id in run.done for s in steps if s.phase == "setup"):
            state["phase"] = "finish"
        if all(s.id in run.done for s in steps):
            state.update(status="complete", finished_at=self.timing.stamp())
            run.credentials = None
        await self._save(run)
        return "done"

    async def _fail(self, run: _Run, step_id: str | None, block: _Block) -> str:
        if block.kind in ("changed", "unread"):
            step_id = None
        if run.state["status"] == "running":
            run.state.update(
                status="stopped", finished_at=self.timing.stamp(), note=None, retry=None
            )
            run.state["problem"] = {"step": step_id, "kind": block.kind, "reason": block.reason}
            await self._save(run)
        await self._cancel(run)
        return "problem"

    # --- one command ------------------------------------------------------------------

    async def _command(
        self, run: _Run, key: str, action: str, abandon: Any = None
    ) -> dict[str, Any] | _Block | None:
        """Send one action, waiting while the host is busy, and return its settled job.

        The request ID is kept before it is sent, so a lost answer is asked again with the same
        ID and the command never runs twice. A request the host refuses is forgotten and sent
        again after ``RESEND_SECONDS``; a refusal other than a busy host that outlasts
        ``BLOCK_GRACE_SECONDS`` ends the wait. Returns None when ``abandon`` says it is done.
        """
        state = run.state
        refused_since: float | None = None
        while run.active:
            if abandon is not None and await abandon(run.lab):
                return None
            live = await self.ports.live(run.lab)
            if state["run"] and live["run_id"] and live["run_id"] != state["run"]:
                if key != "reset":
                    return _Block(RUN_CHANGED, "changed")
            request = state["requests"].get(key)
            if request is None:
                request = state["requests"][key] = str(uuid4())
                await self._save(run)
            try:
                job = await self.ports.submit(run.lab, action, request, live["run_id"])
            except Rejected as refusal:
                state["requests"].pop(key, None)
                state["note"] = refusal.reason
                await self._save(run)
                refused_since = (
                    refused_since if refused_since is not None else self.timing.monotonic()
                )
                waited = self.timing.monotonic() - refused_since
                if not refusal.busy and waited >= plan.BLOCK_GRACE_SECONDS:
                    return _Block(refusal.reason)
                await self.timing.sleep(plan.RESEND_SECONDS)
                continue
            state["note"] = None
            return await self._settled(run, job)
        return None

    async def _settled(self, run: _Run, job: dict[str, Any]) -> dict[str, Any] | _Block:
        """Wait for the command's record. A record that cannot be read for a while stops the
        job without sending the command again: it may well still be running."""
        unread_since: float | None = None
        while job["status"] == "running":
            await self.timing.sleep(POLL_SECONDS)
            latest = await self.ports.job(run.lab, job["request_id"])
            if latest is not None:
                job, unread_since = latest, None
                continue
            now = self.timing.monotonic()
            unread_since = now if unread_since is None else unread_since
            if now - unread_since >= UNREADABLE_SECONDS:
                return _Block(CANNOT_READ, "unread")
        return job

    async def _with_retries(self, run: _Run, step: Step, *, mark: bool = True) -> str:
        """Run one command step; a failed setup step runs again by itself, as the page did.

        Returns ``done`` once the command ended as it should (or ``ok`` when ``mark`` is off,
        because the step is done only after more, as Start incident is after its order).
        """
        state = run.state
        while run.active:
            job = await self._command(run, step.id, step.action or "")
            if job is None:
                return "problem"
            if isinstance(job, _Block):
                return await self._fail(run, step.id, job)
            live = await self.ports.live(run.lab)
            outcome = plan.job_outcome(step, job, run.lab, live["run_id"])
            if outcome == "ok":
                return await self._done(run, step) if mark else "ok"
            reason = plan.failure(step, job, run.lab, live["run_id"])
            again = await self._again(run, step, job, reason, live["state"])
            if again in ("reset", "problem"):
                return again
            if again != "again":
                return await self._fail(run, step.id, _Block(reason, "failed"))
            state["requests"].pop(step.id, None)
        return "problem"

    async def _again(
        self, run: _Run, step: Step, job: dict[str, Any], reason: str, live_state: str
    ) -> str:
        """Decide a failed step's next move: ``again``, ``reset`` (then begin again) or ``stop``."""
        state = run.state
        retries = state["retries"].get(step.id, 0)
        decision = plan.retry_decision(
            step,
            phase=state["phase"],
            job=job,
            reason=reason,
            retries=retries,
            live_state=live_state,
            owns_run=state["owns"],
        )
        if not decision.again:
            return "stop"
        state["retries"][step.id] = retries + 1
        action = "Stopping this run and starting a new one" if decision.reset else "Trying again"
        said = re_trim(reason)
        line = (
            f"{plan.step_name(step)} failed: {said}. {action} "
            f"(attempt {retries + 2} of {plan.RETRY_MAX + 1})."
        )
        state["retry"] = {"step": step.id, "line": line}
        state["requests"].pop(step.id, None)
        await self._save(run)
        await self.timing.sleep(plan.RETRY_PAUSE_SECONDS)
        if decision.reset:
            return await self._reset(run)
        return "again"

    async def _decide_manual(self, run: _Run, step: Step) -> None:
        """The participant's own retry: a run a failed Start traffic or Start incident left
        behind is reset first when fast track made it."""
        live = await self.ports.live(run.lab)
        decision = plan.retry_decision(
            step, phase="setup", job=None, reason=None, retries=0,
            live_state=live["state"], owns_run=run.state["owns"],
        )  # fmt: skip
        run.reset_first = bool(decision.again and decision.reset)

    async def _reset(self, run: _Run) -> str:
        """Stop the run the failed step left behind and begin the run's steps again."""
        state = run.state
        job = await self._command(run, "reset", "live-stop")
        if not isinstance(job, dict):
            return await self._fail(run, None, _Block(plan.RESET_FAILED, "failed"))
        ok = job["status"] == "completed" and (plan.result_of(job) or {}).get("outcome") == "done"
        if not ok:
            return await self._fail(run, None, _Block(plan.RESET_FAILED, "failed"))
        state["requests"].pop("reset", None)
        for item in plan.RUN_STEP_IDS:
            state["requests"].pop(item, None)
            if item in state["done"]:
                state["done"].remove(item)
        state["requests"].pop("incident-order", None)
        state.update(run=None, phase="setup")
        await self._save(run)
        return "reset"

    # --- Start incident and the order that follows it -------------------------------------

    async def _incident(self, run: _Run, step: Step) -> str:
        live = await self.ports.live(run.lab)
        if live["state"] != "incident":
            outcome = await self._with_retries(run, step, mark=False)
            if outcome != "ok":
                return outcome
        return await self._order(run, step)

    async def _order(self, run: _Run, step: Step) -> str:
        """Try the lead customer's order again once the incident stands, as the page did by
        itself. An order placed meanwhile, by the page, counts."""
        attempts = 0
        while run.active:
            job = await self._command(
                run, "incident-order", "live-checkout", self.ports.order_confirmed
            )
            if isinstance(job, _Block):
                return await self._fail(run, step.id, job)
            if job is None and not run.active:
                return "problem"
            if await self._awaited_order(run):
                return await self._done(run, step)
            attempts += 1
            if attempts > plan.RETRY_MAX:
                # The line says to select Try order again by hand: running Start incident again
                # would reset the participant's run, so nothing here can be run again.
                return await self._fail(run, step.id, _Block(plan.ORDER_NOT_TRIED, "manual"))
            run.state["requests"].pop("incident-order", None)
            await self.timing.sleep(plan.RETRY_PAUSE_SECONDS)
        return "problem"

    async def _awaited_order(self, run: _Run) -> bool:
        """Whether the incident's order shows within the grace the page's own reads had."""
        waited = 0.0
        while waited <= plan.BLOCK_GRACE_SECONDS:
            if await self.ports.order_confirmed(run.lab):
                return True
            await self.timing.sleep(POLL_SECONDS)
            waited += POLL_SECONDS
        return False

    # --- the agent's run -----------------------------------------------------------------

    async def _agent(self, run: _Run, step: Step) -> str:
        """Start the agent's one ungraded run on the live incident, then wait for it to end.

        The service's refusals are asked again with the same request ID after
        ``AGENT_RESEND_SECONDS``, at most ``AGENT_SENDS_MAX`` sends in all.
        """
        state = run.state
        request = state["agent_request"] or str(uuid4())
        if state["agent_request"] is None:
            state["agent_request"] = request
            await self._save(run)
        sent = await self.ports.agent(request) is not None
        sends = 0
        while run.active:
            if not sent:
                live = await self.ports.live(run.lab)
                if state["run"] and live["run_id"] and live["run_id"] != state["run"]:
                    return await self._fail(run, step.id, _Block(RUN_CHANGED, "changed"))
                block = await self._send_agent(run, request)
                if block is not None:
                    sends += 1
                    if block.kind == "fatal":
                        return await self._fail(run, step.id, _Block(block.reason))
                    if sends >= plan.AGENT_SENDS_MAX:
                        return await self._fail(run, step.id, _Block(plan.AGENT_UNREACHABLE))
                    state["note"] = block.reason
                    await self.timing.sleep(plan.AGENT_RESEND_SECONDS)
                    continue
                sent = True
                state["note"] = None
            # Only an existing record or an accepted start gives the page an investigation
            # to follow. A refused start keeps its private request ID for the next attempt.
            if state["agent"] is None:
                state["agent"] = request
                await self._save(run)
            view = await self.ports.agent(request)
            if view is None:
                # The service lost the run: it is sent again, and counts toward the same limit.
                sent = False
                sends += 1
                if sends >= plan.AGENT_SENDS_MAX:
                    return await self._fail(run, step.id, _Block(plan.AGENT_UNREACHABLE))
            elif view["status"] != "RUNNING":
                return await self._done(run, step)
            await self.timing.sleep(AGENT_POLL_SECONDS)
        return "problem"

    async def _send_agent(self, run: _Run, request: str) -> _Block | None:
        """Send the run once. The block says why it was refused (``fatal`` when asking again
        cannot help), or None when it started."""
        if run.credentials is None:
            return _Block(plan.RESTART_REASON, "fatal")
        try:
            skill = await self.ports.skill_text(run.lab)
        except Rejected as problem:
            return _Block(problem.reason, "fatal")
        try:
            await self.ports.start_agent(run.lab, request, skill, run.credentials)
        except Rejected as refusal:
            if refusal.status == 401:
                return _Block(plan.SIGNED_OUT, "fatal")
            return _Block(refusal.reason, "refused")
        return None


def re_trim(reason: str) -> str:
    """A reason as the card's retry line quotes it: no trailing full stop or space."""
    return (reason or "it did not finish as it should").strip().rstrip(". \t\n")
