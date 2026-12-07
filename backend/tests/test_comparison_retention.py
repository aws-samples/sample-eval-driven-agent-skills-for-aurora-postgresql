"""A participant reopens and verifies the comparisons the backend retained for them."""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from test_live_comparison import (
    CLIENT,
    answered,
    build_service,
    finish,
    live_state,
    paired,
    passing_review,
    service,  # noqa: F401  (pytest fixture)
    write_pointer,
    write_run,
)
from workshop_backend import live_comparison as live

FIXTURE = Path(__file__).with_name("live-comparison-report.json")
#: The canonical digest of the pinned fixture. ``comparison-provenance.test.ts`` pins the same
#: value, so the backend and the app agree on the canonical form byte for byte.
FIXTURE_DIGEST = "c9735337ac40df8031a15526840be433ba379e132de4f37358d5edb9f9d6c1da"


def retained(service, scenario="friday", owner="owner-a"):  # noqa: F811
    service.invoke, service.review = answered(service), passing_review
    return asyncio.run(finish(service, paired(1, scenario), owner=owner))


def test_the_canonical_digest_of_the_pinned_report_is_stable():
    report = json.loads(FIXTURE.read_text())
    assert live.report_digest(report) == FIXTURE_DIGEST


def test_the_digest_ignores_key_order_and_whole_number_floats():
    report = {"b": 1.0, "a": {"y": [1, 2.5], "x": "é"}}
    shuffled = {"a": {"x": "é", "y": [1, 2.5]}, "b": 1}
    assert live.report_digest(report) == live.report_digest(shuffled)


def test_one_changed_grade_changes_the_digest(service):  # noqa: F811
    result = retained(service)
    edited = copy.deepcopy(result["report"])
    edited["rows"][0]["grades"]["diagnosis"] = "FAIL"
    assert live.report_digest(edited) != live.report_digest(result["report"])


def test_an_unchanged_file_is_verified_against_the_retained_comparison(service):  # noqa: F811
    result = retained(service)
    digest = live.report_digest(json.loads(json.dumps(result["report"])))
    assert service.verify(result["id"], digest, "owner-a") == {"verified": True}


def test_an_edited_file_is_not_verified(service):  # noqa: F811
    result = retained(service)
    edited = json.loads(json.dumps(result["report"]))
    edited["rows"][1]["grades"]["restraint"] = "FAIL"
    assert service.verify(result["id"], live.report_digest(edited), "owner-a") == {
        "verified": False
    }


def test_another_participants_comparison_is_not_verified_and_looks_unknown(service):  # noqa: F811
    result = retained(service)
    digest = live.report_digest(result["report"])
    assert service.verify(result["id"], digest, "owner-b") == {"verified": False}
    assert service.verify(str(uuid4()), digest, "owner-a") == {"verified": False}


def test_a_hash_inside_the_file_is_never_trusted(service):  # noqa: F811
    result = retained(service)
    forged = json.loads(json.dumps(result["report"]))
    forged["rows"][0]["grades"]["diagnosis"] = "FAIL"
    forged["report_sha256"] = live.report_digest(result["report"])
    assert service.verify(result["id"], live.report_digest(forged), "owner-a") == {
        "verified": False
    }


def test_a_malformed_digest_is_refused_by_the_request_model():
    with pytest.raises(ValidationError):
        live.VerifyRequest(comparison_id=uuid4(), sha256="not-a-digest")


def copy_job(service, job, started_at):  # noqa: F811
    """A further retained comparison with its own ID and start time."""
    clone = copy.deepcopy(job)
    clone["id"] = str(uuid4())
    clone["report"]["comparison_id"] = clone["id"]
    clone["report"]["live"]["started_at"] = started_at
    service.jobs[clone["id"]] = clone
    return clone


def test_a_participant_lists_their_comparisons_for_one_lab_newest_first(service):  # noqa: F811
    first = retained(service, "friday")
    later = copy_job(service, service.jobs[first["id"]], "2999-01-01T00:00:00+00:00")
    earlier = copy_job(service, service.jobs[first["id"]], "2000-01-01T00:00:00+00:00")
    retained(service, "midweek")
    retained(service, "friday", owner="owner-b")
    listed = service.retained_for("owner-a", "friday")
    assert [item["id"] for item in listed] == [later["id"], first["id"], earlier["id"]]
    assert {item["status"] for item in listed} == {"COMPLETE"}
    assert listed[0]["runs_reviewed"] == 2 and listed[0]["runs_planned"] == 2
    assert set(listed[0]) == {
        "id",
        "status",
        "started_at",
        "pairs",
        "runs_reviewed",
        "runs_planned",
        "lane_run_id",
        "current_run",
        "grade_target",
        "grade_skip",
    }
    assert (listed[0]["grade_target"], listed[0]["grade_skip"]) == (False, "stale_freeze")


def test_the_list_says_which_comparison_belongs_to_the_labs_current_run(monkeypatch, tmp_path):
    """The app opens a finished comparison by itself only while it belongs to the run the lab
    folder points at, live or ended: a finished lab still shows its result in a second browser,
    and a lab started over, or a newer run in the same folder, brings no old result back."""
    run = "friday-20261030T140000Z-aaaaaaaa"
    live_run = {"id": run}
    pointer = {"id": run}
    svc = build_service(
        monkeypatch,
        tmp_path,
        lane_runs=lambda lab: live_run["id"],
        lane_pointers=lambda lab: pointer["id"],
    )
    write_run(svc.participant, live_state())
    svc.invoke, svc.review = answered(svc), passing_review
    asyncio.run(finish(svc, paired(1, "friday"), owner="owner-a"))

    [item] = svc.retained_for("owner-a", "friday")
    assert item["lane_run_id"] == run and item["current_run"] is True
    live_run["id"] = None  # the run was stopped or expired; the folder still points at it
    assert svc.retained_for("owner-a", "friday")[0]["current_run"] is True
    pointer["id"] = "friday-20261030T150000Z-bbbbbbbb"  # a new run in the same folder
    assert svc.retained_for("owner-a", "friday")[0]["current_run"] is False
    pointer["id"] = None  # Start over archived the folder
    assert svc.retained_for("owner-a", "friday")[0]["current_run"] is False


def test_the_default_pointer_resolver_reads_the_folders_run_live_or_not(monkeypatch, tmp_path):
    svc = build_service(monkeypatch, tmp_path)
    assert svc.lane_pointers("friday") is None
    write_pointer(svc, "friday", "friday-20261030T140000Z-aaaaaaaa\n")
    assert svc.lane_pointers("friday") == "friday-20261030T140000Z-aaaaaaaa"
    assert svc.lane_runs("friday") is None, "no state.json: not live, still the folder's run"
    write_pointer(svc, "friday", "midweek-20261030T140000Z-aaaaaaaa\n")
    assert svc.lane_pointers("friday") is None, "another lab's run is not this lab's pointer"


def test_the_list_counts_only_runs_with_both_reviews(service):  # noqa: F811
    service.invoke = answered(service)
    calls = []

    def one_judge(rubric, row, judge):
        calls.append(judge)
        if judge == service.judges[1]:
            raise ValueError("invalid review")
        return passing_review(rubric, row, judge)

    service.review = one_judge
    result = asyncio.run(finish(service, paired(1, "friday")))
    [item] = service.retained_for("owner-a", "friday")
    assert item["id"] == result["id"]
    assert item["runs_reviewed"] == 0 and item["runs_planned"] == 2


def test_the_list_is_bounded(service):  # noqa: F811
    first = retained(service, "friday")
    for day in range(1, live.LIST_LIMIT + 3):
        copy_job(service, service.jobs[first["id"]], f"2030-01-{day:02d}T00:00:00+00:00")
    assert len(service.retained_for("owner-a", "friday")) == live.LIST_LIMIT


def test_the_list_refuses_an_unknown_lab(service):  # noqa: F811
    with pytest.raises(HTTPException) as refused:
        service.retained_for("owner-a", "monday")
    assert refused.value.status_code == 404


def test_the_client_header_still_binds_the_participant():
    assert CLIENT.startswith("auth:cognito:")


def client_for(service):  # noqa: F811
    """The comparison routes on an app whose settings carry an API key."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.state.settings = type("Settings", (), {"api_key": "key"})()
    app.state.live_comparisons = service
    app.include_router(live.router)
    return TestClient(app)


def headers(client_id):
    return {"X-API-Key": "key", "X-Workshop-Client-ID": client_id}


def test_the_routes_list_and_verify_only_the_callers_comparisons(service):  # noqa: F811
    client = client_for(service)
    mine = headers("auth:cognito:a")
    owner = _owner_of(client, mine)
    service.invoke, service.review = answered(service), passing_review
    result = asyncio.run(finish(service, paired(1, "friday"), owner=owner))
    listed = client.get("/agenteats/agent/comparisons/lab/friday", headers=mine)
    assert [item["id"] for item in listed.json()] == [result["id"]]
    other = client.get("/agenteats/agent/comparisons/lab/friday", headers=headers("auth:cognito:b"))
    assert other.json() == []
    body = {"comparison_id": result["id"], "sha256": live.report_digest(result["report"])}
    assert client.post("/agenteats/agent/comparisons/verify", json=body, headers=mine).json() == {
        "verified": True
    }
    theirs = headers("auth:cognito:b")
    assert client.post("/agenteats/agent/comparisons/verify", json=body, headers=theirs).json() == {
        "verified": False
    }
    assert client.get("/agenteats/agent/comparisons/lab/monday", headers=mine).status_code == 404
    assert client.get("/agenteats/agent/comparisons/lab/friday").status_code == 401
    bad = {"comparison_id": result["id"], "sha256": "x"}
    assert (
        client.post("/agenteats/agent/comparisons/verify", json=bad, headers=mine).status_code
        == 422
    )


def _owner_of(client, request_headers):
    """The subject the routes derive for these headers."""
    from types import SimpleNamespace

    from workshop_backend.auth import request_subject

    fake = SimpleNamespace(
        client=SimpleNamespace(host="test"),
        headers=request_headers,
        app=client.app,
    )
    return request_subject(fake)


def freeze_facts(monkeypatch, skill="s" * 64):
    """Stand-in workspace facts: the frozen package and SKILL.md the grading rule compares to."""
    from workshop_backend import grading_choice

    package = {"file": "eval-freeze-aaaaaaaaaaaa.json", "sha256": "f" * 64, "rubric_source": "{}"}
    facts = {"package": package, "skill_sha256": skill, "run": None}
    monkeypatch.setattr(grading_choice, "workspace_facts", lambda root, lab: facts)
    return package


def frozen_copy(service, job, package, started_at, *, skill="s" * 64, reviews=2):  # noqa: F811
    import hashlib

    clone = copy_job(service, job, started_at)
    report = clone["report"]
    report["eval_package"] = {"file": package["file"], "sha256": package["sha256"]}
    report["skill_sha256"] = skill
    report["rubric_sha256"] = hashlib.sha256(package["rubric_source"].encode()).hexdigest()
    report["live"].update(revision_check="MATCH", verified=True, lane_run_id="friday-run")
    for row in report["rows"]:
        row["reviews"] = row["reviews"][:reviews]
    return clone


def test_the_list_names_the_comparison_grade_takes_and_why_it_skips_another(
    service,  # noqa: F811
    monkeypatch,
):
    package = freeze_facts(monkeypatch)
    first = retained(service, "friday")
    template = service.jobs[first["id"]]
    full = frozen_copy(service, template, package, "2026-10-06T12:00:00+00:00")
    short = frozen_copy(service, template, package, "2026-10-06T13:00:00+00:00", reviews=1)
    stale = frozen_copy(service, template, package, "2026-10-06T14:00:00+00:00", skill="x" * 64)
    by_id = {item["id"]: item for item in service.retained_for("owner-a", "friday")}
    assert by_id[full["id"]]["grade_target"] is True
    assert by_id[full["id"]]["grade_skip"] is None
    assert by_id[short["id"]]["grade_target"] is False
    assert by_id[short["id"]]["grade_skip"] == "missing_review"
    assert by_id[stale["id"]]["grade_skip"] == "another_skill"


def test_every_item_is_marked_stale_freeze_when_grade_has_no_current_freeze(
    service,  # noqa: F811
    monkeypatch,
):
    from workshop_backend import grading_choice

    monkeypatch.setattr(grading_choice, "workspace_facts", lambda root, lab: None)
    retained(service, "friday")
    [item] = service.retained_for("owner-a", "friday")
    assert (item["grade_target"], item["grade_skip"]) == (False, "stale_freeze")


def many_frozen(service, monkeypatch):  # noqa: F811
    """Twelve comparisons of one lab, oldest first: only the oldest has every review."""
    package = freeze_facts(monkeypatch)
    first = retained(service, "friday")
    template = service.jobs[first["id"]]
    made = []
    for hour in range(12):
        made.append(
            frozen_copy(
                service,
                template,
                package,
                f"2026-10-06T{hour:02d}:00:00+00:00",
                reviews=2 if hour == 0 else 1,
            )
        )
    return made


def test_the_list_always_holds_the_comparison_grade_takes_even_past_the_limit(
    service,  # noqa: F811
    monkeypatch,
):
    made = many_frozen(service, monkeypatch)
    listed = service.retained_for("owner-a", "friday")
    by_id = {item["id"]: item for item in listed}
    oldest = made[0]["id"]
    assert oldest in by_id, "the comparison grade takes is listed, however old"
    assert by_id[oldest]["grade_target"] is True
    assert len(listed) <= live.LIST_LIMIT + 1


def test_the_list_holds_the_comparison_the_page_asks_for_by_id(service, monkeypatch):  # noqa: F811
    made = many_frozen(service, monkeypatch)
    asked = made[1]["id"]
    assert asked not in {i["id"] for i in service.retained_for("owner-a", "friday")}
    listed = service.retained_for("owner-a", "friday", include=asked)
    item = next(i for i in listed if i["id"] == asked)
    assert item["grade_skip"] == "missing_review"
    assert asked not in {i["id"] for i in service.retained_for("owner-b", "friday", include=asked)}


def test_the_route_takes_an_include_id_and_refuses_a_malformed_one(service):  # noqa: F811
    client = client_for(service)
    mine = headers("auth:cognito:a")
    owner = _owner_of(client, mine)
    service.invoke, service.review = answered(service), passing_review
    result = asyncio.run(finish(service, paired(1, "friday"), owner=owner))
    url = "/agenteats/agent/comparisons/lab/friday"
    assert [i["id"] for i in client.get(url, params={"include": result["id"]}, headers=mine).json()]
    assert client.get(url, params={"include": "not-an-id"}, headers=mine).status_code == 422
