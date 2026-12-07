"""FastAPI application for the AgentEats workshop experience.

The HTTP surface is intentionally narrow: health, the five authored operational
skills, the customer storefront, and deterministic AgentEats event replays.
Live Strands specialist execution remains behind the A2A/runtime boundary rather
than a second browser chat path.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from sse_starlette.sse import EventSourceResponse

from workshop_backend.agent_service import agent_available
from workshop_backend.agenteats_evidence import AgentEatsEvidenceStore
from workshop_backend.agenteats_routes import AgentEatsRouteStore
from workshop_backend.agenteats_service import AgentEatsRunService, RunCapacityExceeded
from workshop_backend.agenteats_telemetry import AgentEatsTelemetryStore
from workshop_backend.auth import request_subject, require_api_key
from workshop_backend.config import Settings
from workshop_backend.customer_chat import router as customer_chat_router
from workshop_backend.fast_track_routes import build_jobs as build_fast_tracks
from workshop_backend.fast_track_routes import router as fast_track_router
from workshop_backend.health import HealthService
from workshop_backend.lab_actions import LabActions
from workshop_backend.lab_actions import router as lab_actions_router
from workshop_backend.live_comparison import LiveComparisons
from workshop_backend.live_comparison import router as live_comparison_router
from workshop_backend.models import (
    CheckoutRequest,
    CheckoutResult,
    OrderTracker,
    Ping,
    SkillList,
    StorefrontOrder,
    WorkshopReplayRequest,
)
from workshop_backend.request_limit import (
    PartitionedRequestLimiter,
    RequestLimited,
    RequestLimiter,
)
from workshop_backend.request_size import RequestBodyLimitMiddleware
from workshop_backend.skill_service import SkillService
from workshop_backend.storefront_service import (
    InvalidStorefrontOrder,
    StorefrontOrderNotFound,
    StorefrontService,
    StorefrontUnavailable,
)
from workshop_backend.week_evidence import WeekEvidenceStore
from workshop_backend.workshop_replay import (
    ReplayAlreadyActive,
    ReplayCapacityExceeded,
    WorkshopReplayService,
)
from workshop_backend.workspace_cases import router as workspace_cases_router
from workshop_backend.workspace_console import router as workspace_console_router
from workshop_backend.workspace_files import router as workspace_files_router
from workshop_backend.workspace_mechanism import router as workspace_mechanism_router
from workshop_backend.workspace_records import router as workspace_records_router
from workshop_backend.workspace_signals import router as workspace_signals_router

logger = logging.getLogger("workshop_backend")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Build the settings and participant-facing services once."""
    settings = Settings.from_env()
    local_bind_host = getattr(app.state, "local_bind_host", None)
    settings.validate_authentication(
        host=local_bind_host or os.environ.get("WORKSHOP_HOST", ""),
        allow_local_entrypoint=local_bind_host is not None,
    )
    app.state.settings = settings
    app.state.skill_service = SkillService()
    app.state.health_service = HealthService(settings)
    app.state.agenteats_service = AgentEatsRunService(
        telemetry_store=AgentEatsTelemetryStore.from_settings(settings),
        route_store=AgentEatsRouteStore.from_settings(settings),
        max_retained_runs=settings.agenteats_max_retained_runs,
    )
    app.state.agenteats_evidence = AgentEatsEvidenceStore.from_settings(settings)
    app.state.week_evidence = WeekEvidenceStore(
        os.environ.get("AGENTEATS_RECEIPT_DIR")
        or os.environ.get("AGENTEATS_V2_RECEIPT_DIR")  # Existing deployed configuration.
    )
    app.state.storefront_service = StorefrontService()
    app.state.live_comparisons = LiveComparisons()
    app.state.lab_actions = LabActions()
    app.state.live_comparisons.pending_command = app.state.lab_actions.command
    app.state.fast_tracks = build_fast_tracks(app)
    app.state.lab_actions.observers.append(
        lambda lab, action, request: app.state.fast_tracks.observe(lab, action, request)
    )
    await app.state.live_comparisons.initialize()
    app.state.workshop_replay_service = WorkshopReplayService(
        max_pending_replays=settings.workshop_replay_max_pending
    )
    app.state.checkout_limiter = PartitionedRequestLimiter(
        label="storefront checkout",
        global_max_concurrent=settings.checkout_max_concurrent,
        global_max_per_minute=settings.checkout_rate_limit,
        subject_max_concurrent=settings.checkout_caller_max_concurrent,
        subject_max_per_minute=settings.checkout_caller_rate_limit,
    )
    app.state.storefront_read_limiter = PartitionedRequestLimiter(
        label="storefront read",
        global_max_concurrent=settings.storefront_read_max_concurrent,
        global_max_per_minute=settings.storefront_read_rate_limit,
        subject_max_concurrent=settings.storefront_read_caller_max_concurrent,
        subject_max_per_minute=settings.storefront_read_caller_rate_limit,
    )
    app.state.agenteats_diagnostics_limiter = RequestLimiter(
        label="AgentEats diagnostics",
        max_concurrent=settings.agenteats_diagnostics_max_concurrent,
        max_per_minute=settings.agenteats_diagnostics_rate_limit,
    )
    app.state.agenteats_sse_limiter = RequestLimiter(
        label="AgentEats event stream",
        max_concurrent=settings.agenteats_sse_max_concurrent,
        max_per_minute=settings.agenteats_sse_rate_limit,
    )
    app.state.agenteats_run_limiter = RequestLimiter(
        label="AgentEats run start",
        max_concurrent=settings.agenteats_run_max_concurrent,
        max_per_minute=settings.agenteats_run_rate_limit,
    )
    if not settings.api_key:
        logger.warning(
            "WORKSHOP_API_KEY not set — explicitly declared loopback-only local development mode."
        )
    try:
        yield
    finally:
        await app.state.fast_tracks.close()
        await app.state.lab_actions.close()
        await app.state.live_comparisons.close()


def create_app(*, local_bind_host: str | None = None) -> FastAPI:
    app = FastAPI(
        title="Aurora PostgreSQL Operations Workshop",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.local_bind_host = local_bind_host

    # CORS: explicit origins only. Refuse the `*` + credentials combination —
    # it is rejected by browsers anyway and signals a misconfiguration, so fail
    # loudly rather than silently allowing every origin.
    origins = Settings.from_env().dashboard_origins
    if "*" in origins:
        raise RuntimeError(
            "DASHBOARD_ORIGINS cannot be '*' when credentials are allowed; "
            "list explicit dashboard origins instead."
        )
    # Outermost: refuse an over-sized body before any route parses it. A body
    # that only reveals its size while streaming raises a 413 HTTPException
    # from inside the read, which the framework's own handler returns.
    app.add_middleware(RequestBodyLimitMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-API-Key",
            "X-Workshop-Client-ID",
            "Accept",
        ],
    )

    _register_routes(app)
    app.include_router(live_comparison_router)
    app.include_router(workspace_files_router)
    app.include_router(workspace_console_router)
    app.include_router(workspace_mechanism_router)
    app.include_router(workspace_signals_router)
    app.include_router(customer_chat_router)
    app.include_router(workspace_cases_router)
    app.include_router(workspace_records_router)
    app.include_router(lab_actions_router)
    app.include_router(fast_track_router)
    return app


def _register_routes(app: FastAPI) -> None:
    def limited(exc: RequestLimited) -> HTTPException:
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        return HTTPException(status_code=429, detail=exc.message, headers=headers)

    def require_replay(request: Request) -> None:
        if not request.app.state.settings.agenteats_enable_replay:
            raise HTTPException(status_code=404, detail="Not found")

    # -- health (open) ----------------------------------------------------

    @app.get("/ping", response_model=Ping, tags=["health"])
    async def ping(request: Request) -> Ping:
        health: HealthService = request.app.state.health_service
        snapshot = await asyncio.to_thread(health.snapshot)
        revision = os.environ.get("WORKSHOP_SOURCE_REVISION", "")
        return Ping(
            status="ok",
            source_revision=revision if re.fullmatch(r"[0-9a-f]{40}", revision) else None,
            agent_available=agent_available(),
            agent_ready=bool(snapshot["agent_ready"]),
            database_ready=bool(snapshot["database_ready"]),
            checks=snapshot["checks"],
        )

    # -- storefront: open, unauthenticated routes --------------------------
    #
    # Open, like `/ping`. This is the marketplace's own checkout, not an operator
    # action. The checkout reports whether its transport actually established a
    # statement timeout; process-local admission limits bound all open database
    # work even when a transport cannot provide that server-side guarantee.

    @app.get(
        "/agenteats/week",
        dependencies=[Depends(require_api_key)],
        tags=["workshop"],
    )
    async def get_week(request: Request) -> dict[str, Any]:
        """Recorded experiment results, never presented as current live telemetry."""
        store: WeekEvidenceStore = request.app.state.week_evidence
        return await asyncio.to_thread(store.snapshot)

    @app.post("/storefront/checkout", response_model=CheckoutResult, tags=["storefront"])
    async def storefront_checkout(
        request: Request,
        payload: CheckoutRequest,
    ) -> CheckoutResult:
        svc: StorefrontService = request.app.state.storefront_service
        limiter: PartitionedRequestLimiter = request.app.state.checkout_limiter
        subject = request_subject(request)
        try:
            limiter.acquire(subject)
        except RequestLimited as exc:
            raise limited(exc) from exc
        try:
            try:
                result = await asyncio.to_thread(
                    svc.place_order,
                    subject=subject,
                    request=payload,
                )
            except InvalidStorefrontOrder as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except StorefrontUnavailable as exc:
                logger.warning("storefront checkout unavailable: %s", type(exc).__name__)
                # Keep infrastructure and driver details out of this open customer route.
                raise HTTPException(
                    status_code=503,
                    detail="Order confirmation is unavailable. Retry with the same bag.",
                ) from exc
        finally:
            limiter.release(subject)
        return CheckoutResult.model_validate(result)

    @app.get(
        "/storefront/orders/latest",
        response_model=StorefrontOrder,
        tags=["storefront"],
    )
    async def storefront_latest_order(request: Request) -> StorefrontOrder:
        svc: StorefrontService = request.app.state.storefront_service
        limiter: PartitionedRequestLimiter = request.app.state.storefront_read_limiter
        subject = request_subject(request)
        try:
            limiter.acquire(subject)
        except RequestLimited as exc:
            raise limited(exc) from exc
        try:
            try:
                order = await asyncio.to_thread(svc.latest_order, subject)
            except StorefrontUnavailable as exc:
                logger.warning("storefront latest order unavailable: %s", type(exc).__name__)
                raise HTTPException(
                    status_code=503,
                    detail="Order history is temporarily unavailable.",
                ) from exc
            if order is None:
                raise HTTPException(status_code=404, detail="No order has been placed yet.")
            return StorefrontOrder.model_validate(order)
        finally:
            limiter.release(subject)

    @app.get(
        "/storefront/orders/{order_reference}/tracker",
        response_model=OrderTracker,
        tags=["storefront"],
    )
    async def storefront_tracker(request: Request, order_reference: str) -> OrderTracker:
        svc: StorefrontService = request.app.state.storefront_service
        limiter: PartitionedRequestLimiter = request.app.state.storefront_read_limiter
        subject = request_subject(request)
        try:
            limiter.acquire(subject)
        except RequestLimited as exc:
            raise limited(exc) from exc
        try:
            try:
                result = await asyncio.to_thread(svc.tracker, subject, order_reference)
                return OrderTracker.model_validate(result)
            except StorefrontOrderNotFound as exc:
                raise HTTPException(status_code=404, detail="Order not found.") from exc
            except StorefrontUnavailable as exc:
                logger.warning("storefront tracker unavailable: %s", type(exc).__name__)
                raise HTTPException(
                    status_code=503,
                    detail="Order tracking is temporarily unavailable.",
                ) from exc
        finally:
            limiter.release(subject)

    # -- skills -------------------------------------------------------------

    @app.get(
        "/skills",
        response_model=SkillList,
        dependencies=[Depends(require_api_key)],
        tags=["skills"],
    )
    async def get_skills(request: Request) -> SkillList:
        svc: SkillService = request.app.state.skill_service
        return SkillList.model_validate({"skills": svc.list_skills()})

    # -- participant workshop replay --------------------------------------

    @app.get(
        "/agenteats/workshop/scenarios",
        dependencies=[Depends(require_api_key)],
        tags=["workshop"],
    )
    async def workshop_scenarios(request: Request) -> dict[str, Any]:
        svc: WorkshopReplayService = request.app.state.workshop_replay_service
        return {"scenarios": await asyncio.to_thread(svc.catalog)}

    @app.post(
        "/agenteats/workshop/replays",
        status_code=202,
        dependencies=[Depends(require_api_key)],
        tags=["workshop"],
    )
    async def start_workshop_replay(
        request: Request,
        payload: WorkshopReplayRequest,
    ) -> dict[str, Any]:
        svc: WorkshopReplayService = request.app.state.workshop_replay_service
        subject = request_subject(request)
        try:
            return await asyncio.to_thread(
                svc.start,
                participant_key=subject,
                event_id=payload.event_id,
                run_kind=payload.run_kind,
            )
        except ReplayAlreadyActive as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ReplayCapacityExceeded as exc:
            raise HTTPException(
                status_code=429,
                detail="Replay capacity is full. Wait for an active Replay to finish.",
            ) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            logger.warning("workshop replay could not be queued: %s", exc)
            raise HTTPException(
                status_code=503,
                detail="Replay could not be queued because its evidence store is unavailable.",
            ) from exc

    @app.get(
        "/agenteats/workshop/replays/current",
        dependencies=[Depends(require_api_key)],
        tags=["workshop"],
    )
    async def get_current_workshop_replay(request: Request) -> dict[str, Any]:
        svc: WorkshopReplayService = request.app.state.workshop_replay_service
        replay = await asyncio.to_thread(
            svc.current,
            participant_key=request_subject(request),
        )
        if replay is None:
            raise HTTPException(status_code=404, detail="No active Replay.")
        return replay

    @app.get(
        "/agenteats/workshop/replays/{replay_id}",
        dependencies=[Depends(require_api_key)],
        tags=["workshop"],
    )
    async def get_workshop_replay(replay_id: UUID, request: Request) -> dict[str, Any]:
        svc: WorkshopReplayService = request.app.state.workshop_replay_service
        replay = await asyncio.to_thread(
            svc.get,
            participant_key=request_subject(request),
            replay_id=str(replay_id),
        )
        if replay is None:
            raise HTTPException(status_code=404, detail="Replay not found.")
        return replay

    @app.get(
        "/agenteats/workshop/release-record",
        dependencies=[Depends(require_api_key)],
        tags=["workshop"],
    )
    async def workshop_release_record(request: Request) -> dict[str, Any]:
        svc: WorkshopReplayService = request.app.state.workshop_replay_service
        return await asyncio.to_thread(
            svc.release_record,
            participant_key=request_subject(request),
        )

    # -- AgentEats scenario runs (scripted, in-memory) ----------------------
    # Behind the API key but NOT the mutation gate: a run is synthetic events
    # in process memory, never a database write.

    @app.get(
        "/agenteats/scenarios",
        dependencies=[Depends(require_api_key), Depends(require_replay)],
        tags=["agenteats"],
    )
    async def list_agenteats_scenarios(request: Request) -> dict[str, Any]:
        """The runnable scenarios and the facts the picker shows for each."""
        svc: AgentEatsRunService = request.app.state.agenteats_service
        return {"scenarios": svc.catalog()}

    @app.get(
        "/agenteats/diagnostics",
        dependencies=[Depends(require_api_key), Depends(require_replay)],
        tags=["agenteats"],
    )
    async def agenteats_telemetry_diagnostics(
        request: Request, observations: bool = True
    ) -> dict[str, Any]:
        """Selected telemetry and route sources plus bounded observations."""
        svc: AgentEatsRunService = request.app.state.agenteats_service
        if not observations:
            return svc.telemetry_diagnostics(observations=False)
        limiter: RequestLimiter = request.app.state.agenteats_diagnostics_limiter
        try:
            limiter.acquire()
        except RequestLimited as exc:
            raise limited(exc) from exc
        try:
            return await asyncio.to_thread(svc.telemetry_diagnostics, observations=True)
        finally:
            limiter.release()

    @app.get(
        "/agenteats/evidence/activity",
        dependencies=[Depends(require_api_key)],
        tags=["agenteats"],
    )
    async def agenteats_activity_evidence(request: Request) -> dict[str, Any]:
        """Current writer activity from the participant's Aurora cluster."""
        store: AgentEatsEvidenceStore = request.app.state.agenteats_evidence
        limiter: RequestLimiter = request.app.state.agenteats_diagnostics_limiter
        try:
            limiter.acquire()
        except RequestLimited as exc:
            raise limited(exc) from exc
        try:
            try:
                read = await asyncio.to_thread(store.read_activity_required)
            except Exception as exc:
                logger.warning("live AgentEats activity evidence unavailable: %s", exc)
                raise HTTPException(
                    status_code=503,
                    detail="Live Aurora activity evidence is unavailable.",
                ) from exc
            return {
                "provenance": read.provenance,
                "observed": read.evidence.to_payload(),
                "diagnostics": store.diagnostics(),
            }
        finally:
            limiter.release()

    @app.get(
        "/agenteats/evidence/telemetry",
        dependencies=[Depends(require_api_key)],
        tags=["agenteats"],
    )
    async def agenteats_telemetry_evidence(request: Request) -> dict[str, Any]:
        """The observability plane a broad investigation agent reads, bounded for the lab.

        Deliberately not behind the developer replay gate: this is participant evidence,
        the other half of the handoff the Incident Lab shows. It carries its own
        provenance so a deterministic adapter can never be displayed as live AWS data.
        """
        svc: AgentEatsRunService = request.app.state.agenteats_service
        limiter: RequestLimiter = request.app.state.agenteats_diagnostics_limiter
        try:
            limiter.acquire()
        except RequestLimited as exc:
            raise limited(exc) from exc
        try:
            try:
                return await asyncio.to_thread(svc.telemetry_evidence)
            except Exception as exc:
                logger.warning("telemetry evidence unavailable: %s", exc)
                raise HTTPException(
                    status_code=503,
                    detail="Observability telemetry is unavailable.",
                ) from exc
        finally:
            limiter.release()

    @app.post(
        "/agenteats/runs",
        dependencies=[Depends(require_api_key), Depends(require_replay)],
        tags=["agenteats"],
    )
    async def start_agenteats_run(
        request: Request, scenario: str = "dinner", speed: float = 10.0
    ) -> dict[str, Any]:
        svc: AgentEatsRunService = request.app.state.agenteats_service
        limiter: RequestLimiter = request.app.state.agenteats_run_limiter
        try:
            limiter.acquire()
        except RequestLimited as exc:
            raise limited(exc) from exc
        try:
            return await asyncio.to_thread(svc.start_run, scenario=scenario, speed=speed)
        except RunCapacityExceeded as exc:
            raise HTTPException(
                status_code=429,
                detail="Too many active workshop runs. Wait for one to finish and retry.",
            ) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        finally:
            limiter.release()

    @app.get(
        "/agenteats/runs/{run_id}",
        dependencies=[Depends(require_api_key), Depends(require_replay)],
        tags=["agenteats"],
    )
    async def get_agenteats_run(run_id: str, request: Request) -> dict[str, Any]:
        """The full captured run — the replay scrubber's input."""
        svc: AgentEatsRunService = request.app.state.agenteats_service
        try:
            info = svc.run_info(run_id)
            events = svc.events(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {**info, "events": [e.to_dict() for e in events]}

    @app.get(
        "/agenteats/runs/{run_id}/events",
        dependencies=[Depends(require_api_key), Depends(require_replay)],
        tags=["agenteats"],
    )
    async def stream_agenteats_events(run_id: str, request: Request) -> EventSourceResponse:
        """SSE-paced release of the run's events on the scaled scenario clock.

        Events already behind the clock flush immediately (late joiners catch
        up in one burst), then the stream sleeps only until the next event is
        due. Ends with an ``end`` message so the client can stop listening
        instead of waiting on a reconnect that will never deliver more.
        """
        svc: AgentEatsRunService = request.app.state.agenteats_service
        try:
            info = svc.run_info(run_id)
            events = svc.events(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        limiter: RequestLimiter = request.app.state.agenteats_sse_limiter
        try:
            limiter.acquire()
        except RequestLimited as exc:
            raise limited(exc) from exc

        async def event_stream():
            try:
                index = 0
                while index < len(events):
                    if await request.is_disconnected():
                        return
                    elapsed = svc.elapsed_scenario_ms(run_id)
                    while index < len(events) and events[index].scenario_time_ms <= elapsed:
                        yield {"event": "event", "data": json.dumps(events[index].to_dict())}
                        index += 1
                    if index < len(events):
                        due_in_s = (
                            (events[index].scenario_time_ms - elapsed) / 1000.0 / info["speed"]
                        )
                        # Cap the nap so a disconnect is noticed within a second.
                        await asyncio.sleep(min(max(due_in_s, 0.0), 1.0))
                yield {"event": "end", "data": json.dumps({"run_id": run_id})}
            finally:
                limiter.release()

        return EventSourceResponse(event_stream())


# Module-level app for authenticated Uvicorn startup. Direct Uvicorn commands
# cannot authorize keyless operation through environment variables; the
# supported console entry point passes its validated bind to a fresh app
# instance in process.
app = create_app()


def main() -> None:
    """Console-script entry point: run the backend with uvicorn."""
    import uvicorn

    host = os.environ.get("WORKSHOP_HOST", "127.0.0.1")
    port = int(os.environ.get("WORKSHOP_PORT", "8000"))
    reload = os.environ.get("WORKSHOP_RELOAD", "").lower() in ("1", "true", "yes")
    settings = Settings.from_env()
    settings.validate_authentication(host=host, allow_local_entrypoint=True)
    keyless_local = not settings.api_key.strip()
    if keyless_local and reload:
        raise RuntimeError("WORKSHOP_RELOAD requires WORKSHOP_API_KEY")
    runtime_app = create_app(local_bind_host=host if keyless_local else None)
    uvicorn.run(
        "workshop_backend.app:app" if reload else runtime_app,
        host=host,
        port=port,
        reload=reload,
    )


if __name__ == "__main__":
    main()
