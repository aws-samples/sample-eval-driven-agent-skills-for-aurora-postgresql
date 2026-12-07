"""Fast track's routes and the adapter that connects its job to this host.

``GET /agenteats/workspace/<lab>/fast-track`` answers the lab's job (or null); ``POST`` on the
same path starts it, and ``.../stop`` and ``.../retry`` end it or run its stopped step again.
Like every workspace route they admit only the app relay's verified participant. The start
also takes the relay's Cognito credentials, which the job holds in memory for the agent's run.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from pathlib import Path
from typing import Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from workshop_backend import fast_track_plan as plan
from workshop_backend import lab_actions
from workshop_backend.auth import request_subject, require_api_key
from workshop_backend.eval_package import GRADER_FILES
from workshop_backend.fast_track import Credentials, FastTrackJobs, Rejected
from workshop_backend.lab_names import shown_lab
from workshop_backend.live_comparison import ComparisonRequest
from workshop_backend.workspace_files import (
    LANE_LAB_FOLDER,
    MAX_EVALUATOR_BYTES,
    Missing,
    Refused,
    directory,
    live_body,
    sha256_or_none,
    skill_body,
    verified_participant,
)
from workshop_backend.workspace_records import grader_passed, latest_calibration

LOG = logging.getLogger("workshop_backend.fast_track")
STORE_NAME = "fast-track-{lab}.json"
UNSAFE = "The host could not read or record this safely."
LOAD_ATTEMPTS = 5
LOAD_PAUSE_SECONDS = 0.05


class JobStore:
    """A lab's job state in the request store, next to the action requests it names."""

    def __init__(self, root: Any) -> None:
        self.root = root
        self.sequence = 0
        self.written: dict[str, int] = {}
        self.writing = threading.Lock()

    async def load(self, lab: str) -> dict[str, Any] | None:
        """The saved state. A read that meets a write in progress is repeated."""
        for attempt in range(LOAD_ATTEMPTS):
            try:
                return await asyncio.to_thread(
                    lab_actions.read_job, self.root(), STORE_NAME.format(lab=lab)
                )
            except (Refused, OSError):
                await asyncio.sleep(LOAD_PAUSE_SECONDS * (attempt + 1))
        return None

    async def save(self, lab: str, state: dict[str, Any]) -> None:
        """Write a copy of the state taken here, on the loop's thread, so a lane changing the
        job meanwhile cannot change what a worker thread is writing. A state that the read
        limit would refuse is not written."""
        text = json.dumps(state)
        if len(text) > lab_actions.JOB_LIMIT:
            raise Rejected(409, "The fast track state is too large to keep.")
        snapshot = json.loads(text)
        self.sequence += 1
        number = self.sequence
        root = self.root()
        try:
            # A write cancelled with its caller still runs in its thread, so each write checks
            # that no newer one has landed: the last file is always the latest state.
            await asyncio.to_thread(self._write, lab, number, root, snapshot)
        except (Refused, OSError):
            raise Rejected(409, UNSAFE) from None

    def _write(self, lab: str, number: int, root: Path, snapshot: dict[str, Any]) -> None:
        with self.writing:
            if number < self.written.get(lab, 0):
                return
            lab_actions.write_job(root, STORE_NAME.format(lab=lab), snapshot)
            self.written[lab] = number


class HostPorts:
    """What the job needs of this host, read and run in this process."""

    def __init__(self, app: Any) -> None:
        self.app = app

    def root(self) -> Path:
        root: Path = self.app.state.live_comparisons.participant
        return root

    async def submit(
        self, lab: str, action: str, request_id: str, expected_run: str | None
    ) -> dict[str, Any]:
        registered = lab_actions.REGISTRY[lab][action]
        body = lab_actions.ActionRequest(
            request_id=UUID(request_id),
            action=action,
            expected_run_id=expected_run if registered.binds_run else None,
            params={},
        )
        try:
            job: dict[str, Any] = await self.app.state.lab_actions.submit(self.root(), lab, body)
            return job
        except lab_actions.Busy:
            raise Rejected(409, lab_actions.BUSY) from None
        except HTTPException as refusal:
            raise Rejected(refusal.status_code, str(refusal.detail)) from None
        except (Missing, Refused, OSError):
            raise Rejected(409, UNSAFE) from None

    async def job(self, lab: str, request_id: str) -> dict[str, Any] | None:
        try:
            return await asyncio.to_thread(
                self.app.state.lab_actions.job, self.root(), lab, request_id
            )
        except (Missing, Refused, OSError):
            return None

    async def live(self, lab: str) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(live_body, self.root(), lab)
        except (Missing, Refused, OSError):
            return {"state": "unknown", "run_id": None}

    async def order_confirmed(self, lab: str) -> bool:
        """The incident stands and the participant's own order during it is recorded."""
        try:
            seen = await asyncio.to_thread(lab_actions.snapshot, self.root(), lab)
        except (Missing, Refused, OSError):
            return False
        return seen["live"]["state"] == "incident" and any(
            item["participant_attempt"] and item["incident_phase"] == "during"
            for item in seen["attempts"]
        )

    async def grader(self, lab: str) -> tuple[str, str]:
        return await asyncio.to_thread(self._grader, lab)

    def _grader(self, lab: str) -> tuple[str, str]:
        """Whether the participant's grader already passed Check my grader with its current files.
        A grader that cannot be read, or a learning record that cannot, is never replaced."""
        try:
            with directory(self.root(), LANE_LAB_FOLDER[lab]) as folder:
                latest = latest_calibration(folder, lab)
                current = {
                    name: sha256_or_none(folder, name, MAX_EVALUATOR_BYTES) for name in GRADER_FILES
                }
        except Missing:
            return "blocked", plan.GRADER_FILE_UNREADABLE
        except (Refused, OSError):
            return "blocked", plan.grader_record_unreadable(shown_lab(lab))
        if current["grader.py"] is None:
            return "blocked", plan.GRADER_FILE_UNREADABLE
        if latest is not None and grader_passed(latest[1], current):
            return "passed", ""
        return "open", ""

    async def skill_text(self, lab: str) -> str:
        try:
            body = await asyncio.to_thread(skill_body, self.root(), lab)
            text: str = body["text"]
            return text
        except (Missing, Refused, OSError):
            raise Rejected(
                409,
                "Fast track cannot read SKILL.md, so the agent cannot start. Open 2 Write skill, "
                "save SKILL.md, then start fast track again.",
            ) from None

    async def start_agent(
        self, lab: str, request_id: str, skill: str, credentials: Credentials
    ) -> dict[str, Any]:
        comparisons = self.app.state.live_comparisons
        payload = ComparisonRequest(
            request_id=UUID(request_id),
            scenario=cast("Literal['friday', 'superbowl']", lab),
            skill=skill,
            pairs=1,
            mode="fast_track",
        )
        try:
            token = await comparisons.refresh_access(credentials.refresh_token, credentials.subject)
        except Exception as error:
            LOG.warning(
                "Fast track could not renew the participant's access token (%s); "
                "the token it was pressed with is used",
                type(error).__name__,
            )
            token = credentials.token
        try:
            started: dict[str, Any] = await comparisons.start(
                payload, credentials.owner, credentials.client_id, token, credentials.refresh_token
            )
            return started
        except HTTPException as refusal:
            raise Rejected(refusal.status_code, str(refusal.detail)) from None

    async def agent(self, request_id: str) -> dict[str, Any] | None:
        found = self.app.state.live_comparisons.jobs.get(request_id)
        return {"id": request_id, "status": found["status"]} if found else None

    async def running_agent(self, lab: str, owner: str) -> str | None:
        found: str | None = self.app.state.live_comparisons.running_fast_track(owner, lab)
        return found


def build_jobs(app: Any) -> FastTrackJobs:
    """The host's fast-track jobs, wired to this app's relay and request store."""
    return FastTrackJobs(HostPorts(app), JobStore(HostPorts(app).root))


router = APIRouter(
    prefix="/agenteats/workspace",
    dependencies=[Depends(require_api_key), Depends(verified_participant)],
)


class StartRequest(BaseModel):
    """The press: the steps the page's own records show done, which the job does not run."""

    model_config = ConfigDict(extra="forbid")
    before: list[str] = Field(default_factory=list, max_length=40)


class RetryRequest(BaseModel):
    """The participant's own press of Try that step again."""

    model_config = ConfigDict(extra="forbid")
    step: str | None = Field(default=None, max_length=40)


def known_lab(lab: str) -> str:
    """The lab, once it is one with a fast track."""
    if lab not in plan.FAST_LABS:
        raise HTTPException(404, "Not found")
    return lab


@router.get("/{lab}/fast-track")
async def read_fast_track(lab: str, request: Request) -> dict[str, Any]:
    """The lab's job, or null."""
    return {"job": await request.app.state.fast_tracks.view(known_lab(lab))}


@router.post("/{lab}/fast-track", status_code=200)
async def start_fast_track(lab: str, body: StartRequest, request: Request) -> dict[str, Any]:
    """Start the lab's fast track, or answer the one already running."""
    known_lab(lab)
    client_id = request.headers.get("x-workshop-client-id", "")
    token = request.headers.get("x-workshop-agent-token", "")
    refresh = request.headers.get("x-workshop-agent-refresh-token", "")
    comparisons = request.app.state.live_comparisons
    if not comparisons.ready:
        raise HTTPException(503, "The live agent is unavailable")
    if not refresh or len(refresh) > 16_000:
        raise HTTPException(401, "Server-held Cognito refresh credentials are required")
    subject = await comparisons.verified_subject(client_id, token)
    credentials = Credentials(client_id, token, refresh, request_subject(request), subject)
    try:
        jobs = request.app.state.fast_tracks
        async with comparisons.admission:
            if not jobs.running(lab):
                lab_actions.require_idle(request, set(LANE_LAB_FOLDER) - {lab})
                if request.app.state.lab_actions.command(lab) == "live-stop":
                    raise HTTPException(409, "Wait for the run to finish stopping")
            job = await jobs.start(lab, body.before, credentials)
    except Rejected as refusal:
        raise HTTPException(refusal.status, refusal.reason) from None
    return {"job": job}


@router.post("/{lab}/fast-track/stop")
async def stop_fast_track(lab: str, request: Request) -> dict[str, Any]:
    """End the lab's job: no step starts after this."""
    return {"job": await request.app.state.fast_tracks.stop(known_lab(lab))}


@router.post("/{lab}/fast-track/retry")
async def retry_fast_track(lab: str, body: RetryRequest, request: Request) -> dict[str, Any]:
    """Run the step the job stopped at once more."""
    try:
        known_lab(lab)
        async with request.app.state.live_comparisons.admission:
            lab_actions.require_idle(request, set(LANE_LAB_FOLDER) - {lab})
            if request.app.state.lab_actions.command(lab) == "live-stop":
                raise HTTPException(409, "Wait for the run to finish stopping")
            job = await request.app.state.fast_tracks.retry(lab, body.step)
    except Rejected as refusal:
        raise HTTPException(refusal.status, refusal.reason) from None
    return {"job": job}
