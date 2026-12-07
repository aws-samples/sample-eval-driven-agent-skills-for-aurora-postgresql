"""The participant evidence surface must never synthesize a successful run."""

import json

import pytest
import workshop_backend.week_evidence as week_evidence
from fastapi.testclient import TestClient
from workshop_backend.app import create_app
from workshop_backend.week_evidence import WeekEvidenceStore


def receipt():
    return {
        "schema_version": 2,
        "scenario": "midweek",
        "run_id": "current-run",
        "source_sha": "a" * 40,
        "evidence_kind": "fixture",
        "completed_at": "2026-09-01T12:00:00+00:00",
        "decision": "AUTHORIZED",
        "execution": "COMPLETED",
        "checkout": {
            "run_id": "current-run",
            "accepted_order_ids": ["order-a"],
            "failed_order_ids": [],
            "committed_order_ids": ["order-a"],
        },
        "configuration_persisted": True,
    }


def read(tmp_path, raw):
    (tmp_path / "midweek.json").write_text(json.dumps(raw))
    return WeekEvidenceStore(str(tmp_path)).snapshot()["scenarios"][0]


def test_fixture_remains_labelled_and_missing_scenarios_are_not_run(tmp_path):
    entry = read(tmp_path, receipt())
    assert entry["business_outcome"] == "VERIFIED"
    assert entry["evidence_kind"] == "fixture"
    assert "accepted_order_ids" not in json.dumps(entry)
    assert [x["state"] for x in WeekEvidenceStore(str(tmp_path)).snapshot()["scenarios"]] == [
        "recorded",
        "not_run",
        "not_run",
    ]


def test_full_live_sized_ledger_is_validated_once_and_cache_tracks_replacement(
    tmp_path, monkeypatch
):
    raw = receipt()
    ids = [f"order-{n}-" + "x" * 100 for n in range(10000)]
    raw["checkout"].update(accepted_order_ids=ids, committed_order_ids=ids)
    path = tmp_path / "midweek.json"
    path.write_text(json.dumps(raw))
    assert path.stat().st_size > 2 * 1024 * 1024
    store = WeekEvidenceStore(str(tmp_path))
    assert store.snapshot()["scenarios"][0]["business_outcome"] == "VERIFIED"
    original = week_evidence.os.open

    def no_reread(*_args, **_kwargs):
        raise AssertionError("The same immutable receipt should use its validated summary")

    monkeypatch.setattr(week_evidence.os, "open", no_reread)
    assert store.snapshot()["scenarios"][0]["business_outcome"] == "VERIFIED"
    monkeypatch.setattr(week_evidence.os, "open", original)
    raw["configuration_persisted"] = False
    replacement = tmp_path / "replacement.json"
    replacement.write_text(json.dumps(raw))
    replacement.replace(path)
    assert store.snapshot()["scenarios"][0]["business_outcome"] == "NOT_VERIFIED"
    path.unlink()
    assert store.snapshot()["scenarios"][0]["state"] == "not_run"


def test_oversized_receipt_is_rejected_before_parsing(tmp_path):
    with (tmp_path / "midweek.json").open("wb") as stream:
        stream.truncate(week_evidence.MAX_RECEIPT_BYTES + 1)
    assert WeekEvidenceStore(str(tmp_path)).snapshot()["scenarios"][0]["state"] == "unavailable"


@pytest.mark.parametrize(
    "change",
    [
        {"execution": "UNCERTAIN"},
        {"execution": "NOT_EXECUTED"},
        {"decision": "ESCALATED"},
        {"configuration_persisted": False},
        {"configuration_persisted": None},
        {"checkout": None},
    ],
)
def test_incomplete_results_do_not_turn_green(tmp_path, change):
    raw = receipt()
    raw.update(change)
    assert read(tmp_path, raw)["business_outcome"] == "NOT_VERIFIED"


@pytest.mark.parametrize(
    "change",
    [
        {"scenario": "friday"},
        {"source_sha": "unknown"},
        {"configuration_persisted": "true"},
        {"completed_at": "2999-01-01T00:00:00+00:00"},
        {"completed_at": "2026-01-01"},
        {"extra_raw_secret": "must not escape"},
    ],
)
def test_invalid_or_misfiled_receipt_is_unavailable(tmp_path, change):
    raw = receipt()
    raw.update(change)
    assert read(tmp_path, raw) == {"scenario": "midweek", "state": "unavailable"}


def test_cross_run_observation_is_rejected(tmp_path):
    raw = receipt()
    raw["checkout"]["run_id"] = "another-run"
    assert read(tmp_path, raw)["state"] == "unavailable"


def test_kitchen_cannot_prove_a_different_order_cohort(tmp_path):
    raw = receipt()
    raw.update(
        scenario="superbowl",
        slot_preserved=True,
        kitchen={
            "run_id": "current-run",
            "orders": [{"order_id": "different-order", "event_id": "event"}],
            "acknowledgements": [
                {"order_id": "different-order", "event_id": "event", "kitchen_receipt_id": "ticket"}
            ],
        },
    )
    (tmp_path / "superbowl.json").write_text(json.dumps(raw))
    assert WeekEvidenceStore(str(tmp_path)).snapshot()["scenarios"][2]["state"] == "unavailable"


def test_symlink_cannot_publish_an_arbitrary_file(tmp_path):
    (tmp_path / "private.json").write_text(json.dumps(receipt()))
    (tmp_path / "midweek.json").symlink_to(tmp_path / "private.json")
    assert WeekEvidenceStore(str(tmp_path)).snapshot()["scenarios"][0]["state"] == "unavailable"


def test_route_requires_hosted_api_key_and_has_no_write_surface(monkeypatch):
    monkeypatch.setenv("WORKSHOP_API_KEY", "test-only-key")
    monkeypatch.delenv("AGENTEATS_RECEIPT_DIR", raising=False)
    monkeypatch.delenv("AGENTEATS_V2_RECEIPT_DIR", raising=False)
    with TestClient(create_app(local_bind_host="127.0.0.1")) as client:
        assert client.get("/agenteats/week").status_code == 401
        result = client.get("/agenteats/week", headers={"X-API-Key": "test-only-key"})
        assert result.status_code == 200
        assert all(row["state"] == "not_run" for row in result.json()["scenarios"])
        assert client.post("/agenteats/week").status_code == 405


def superbowl_receipt(**changes):
    raw = receipt()
    raw.pop("configuration_persisted")
    raw.update(
        scenario="superbowl",
        slot_preserved=True,
        kitchen={
            "run_id": "current-run",
            "orders": [{"order_id": "order-a", "event_id": "event-a"}],
            "acknowledgements": [
                {"order_id": "order-a", "event_id": "event-a", "kitchen_receipt_id": "ticket-a"}
            ],
        },
        horizon_released=True,
        dead_tuples_reclaimed=True,
    )
    raw.update(changes)
    return raw


def read_superbowl(tmp_path, raw):
    (tmp_path / "superbowl.json").write_text(json.dumps(raw))
    return WeekEvidenceStore(str(tmp_path)).snapshot()["scenarios"][2]


def test_sunday_shows_the_horizon_and_reclamation_as_checks(tmp_path):
    entry = read_superbowl(tmp_path, superbowl_receipt())
    assert [check["id"] for check in entry["checks"]] == [
        "checkout",
        "kitchen",
        "slot",
        "horizon",
        "reclaimed",
    ]
    assert all(check["status"] == "PASS" for check in entry["checks"])
    assert entry["business_outcome"] == "VERIFIED"


@pytest.mark.parametrize(
    "field,value,check,status",
    [
        ("horizon_released", False, "horizon", "FAIL"),
        ("horizon_released", None, "horizon", "NOT_OBSERVED"),
        ("dead_tuples_reclaimed", False, "reclaimed", "FAIL"),
        ("dead_tuples_reclaimed", None, "reclaimed", "NOT_OBSERVED"),
    ],
)
def test_sunday_without_a_released_and_reclaimed_horizon_is_not_verified(
    tmp_path, field, value, check, status
):
    entry = read_superbowl(tmp_path, superbowl_receipt(**{field: value}))
    assert {row["id"]: row["status"] for row in entry["checks"]}[check] == status
    assert entry["business_outcome"] == "NOT_VERIFIED"


def test_an_older_sunday_receipt_without_horizon_fields_stays_unverified(tmp_path):
    raw = superbowl_receipt()
    del raw["horizon_released"], raw["dead_tuples_reclaimed"]
    entry = read_superbowl(tmp_path, raw)
    assert entry["state"] == "recorded"
    assert entry["business_outcome"] == "NOT_VERIFIED"


@pytest.mark.parametrize("field", ["horizon_released", "dead_tuples_reclaimed"])
def test_a_horizon_flag_is_never_coerced(tmp_path, field):
    entry = read_superbowl(tmp_path, superbowl_receipt(**{field: "true"}))
    assert entry == {"scenario": "superbowl", "state": "unavailable"}


def test_other_days_do_not_gain_horizon_checks(tmp_path):
    entry = read(tmp_path, receipt())
    assert [check["id"] for check in entry["checks"]] == ["checkout", "restart"]
