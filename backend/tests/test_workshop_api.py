from __future__ import annotations

from fastapi.testclient import TestClient
from workshop_backend.app import create_app
from workshop_backend.workshop_replay import ReplayCapacityExceeded


class FakeWorkshopReplayService:
    def __init__(self) -> None:
        self.raise_on_start: Exception | None = None
        self.current_replay: dict | None = {
            "replay_id": "00000000-0000-0000-0000-000000000001",
            "status": "running",
        }
        self.subjects: list[str] = []

    def catalog(self):
        return [
            {
                "event_id": "midweek",
                "display_name": "Midweek Munch",
                "artifact_paths": ["agenteats/agenteats/evaluation/participant.py"],
            }
        ]

    def start(self, *, participant_key, event_id, run_kind):
        if self.raise_on_start is not None:
            raise self.raise_on_start
        assert participant_key.startswith("peer:")
        self.subjects.append(participant_key)
        return {
            "replay_id": "00000000-0000-0000-0000-000000000001",
            "status": "queued",
            "event_id": event_id,
            "run_kind": run_kind,
        }

    def get(self, *, participant_key, replay_id):
        self.subjects.append(participant_key)
        if replay_id.endswith("2"):
            return None
        return {"replay_id": replay_id, "participant_key": participant_key, "status": "running"}

    def current(self, *, participant_key):
        self.subjects.append(participant_key)
        return self.current_replay

    def release_record(self, *, participant_key):
        self.subjects.append(participant_key)
        return {
            "participant_key": participant_key,
            "stage": "BASELINE",
            "decision": "HOLD",
            "publication": {"boundary": "publication", "state": "NOT_RUN"},
            "managed_invocation": {
                "boundary": "managed_invocation",
                "state": "NOT_RUN",
            },
            "receipts": [],
        }


def test_participant_replay_routes_are_not_behind_the_developer_replay_flag() -> None:
    app = create_app(local_bind_host="127.0.0.1")
    with TestClient(app) as client:
        app.state.workshop_replay_service = FakeWorkshopReplayService()
        scenarios = client.get("/agenteats/workshop/scenarios")
        started = client.post(
            "/agenteats/workshop/replays",
            json={"event_id": "midweek", "run_kind": "baseline"},
        )
    assert scenarios.status_code == 200
    assert scenarios.json()["scenarios"][0]["event_id"] == "midweek"
    assert scenarios.json()["scenarios"][0]["artifact_paths"] == [
        "agenteats/agenteats/evaluation/participant.py"
    ]
    assert started.status_code == 202


def test_replay_reads_are_participant_scoped_and_missing_ids_are_404() -> None:
    app = create_app(local_bind_host="127.0.0.1")
    with TestClient(app) as client:
        app.state.workshop_replay_service = FakeWorkshopReplayService()
        found = client.get("/agenteats/workshop/replays/00000000-0000-0000-0000-000000000001")
        missing = client.get("/agenteats/workshop/replays/00000000-0000-0000-0000-000000000002")
        release = client.get("/agenteats/workshop/release-record")
    assert found.status_code == 200
    assert missing.status_code == 404
    assert release.json()["decision"] == "HOLD"


def test_invalid_replay_ids_are_rejected_before_the_store_is_called() -> None:
    app = create_app(local_bind_host="127.0.0.1")
    service = FakeWorkshopReplayService()
    with TestClient(app) as client:
        app.state.workshop_replay_service = service
        invalid = client.get("/agenteats/workshop/replays/not-a-uuid")
    assert invalid.status_code == 422
    assert service.subjects == []


def test_current_route_precedes_the_dynamic_id_route_and_returns_only_active_replay() -> None:
    app = create_app(local_bind_host="127.0.0.1")
    service = FakeWorkshopReplayService()
    with TestClient(app) as client:
        app.state.workshop_replay_service = service
        current = client.get("/agenteats/workshop/replays/current")
        service.current_replay = None
        missing = client.get("/agenteats/workshop/replays/current")
    assert current.status_code == 200
    assert current.json()["status"] == "running"
    assert missing.status_code == 404
    assert missing.json()["detail"] == "No active Replay."


def test_queue_failure_returns_sanitized_error_without_backend_detail() -> None:
    app = create_app(local_bind_host="127.0.0.1")
    service = FakeWorkshopReplayService()
    service.raise_on_start = RuntimeError("postgres://admin:password@private-db.internal")
    with TestClient(app) as client:
        app.state.workshop_replay_service = service
        response = client.post(
            "/agenteats/workshop/replays",
            json={"event_id": "midweek", "run_kind": "baseline"},
        )
    assert response.status_code == 503
    assert response.json() == {
        "detail": "Replay could not be queued because its evidence store is unavailable."
    }
    assert "password" not in response.text


def test_replay_capacity_failure_is_a_retryable_sanitized_response() -> None:
    app = create_app(local_bind_host="127.0.0.1")
    service = FakeWorkshopReplayService()
    service.raise_on_start = ReplayCapacityExceeded("internal executor detail")
    with TestClient(app) as client:
        app.state.workshop_replay_service = service
        response = client.post(
            "/agenteats/workshop/replays",
            json={"event_id": "midweek", "run_kind": "baseline"},
        )
    assert response.status_code == 429
    assert response.json() == {
        "detail": "Replay capacity is full. Wait for an active Replay to finish."
    }
    assert "executor" not in response.text
