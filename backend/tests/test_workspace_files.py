"""Workspace loaders: verified sign-in only, confined reads, newest valid report, run matching."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from workshop_backend import agentcore_auth
from workshop_backend import live_comparison as live
from workshop_backend import workspace_files as workspace
from workshop_backend.app import create_app
from workshop_backend.lab_names import shown_lab

API_KEY = "relay-secret"
ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_Workshop1"
APP_CLIENT = "workshop-app-client"
SUB = "11111111-2222-4333-8444-555555555555"
OTHER = "99999999-2222-4333-8444-555555555555"
CLIENT = f"auth:cognito:{SUB}"
RUN = "friday-20260927T112241Z-0bdff787"
EARLIER = "friday-20260927T104912Z-3cbe2f25"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
STRANGER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SECRET = "db-password-do-not-echo"
ROUTES = ("skill", "report", "receipt")
#: Every workspace route, the three file loaders and the live run's status.
GUARDED = (*ROUTES, "live")
COMMANDS = {
    "skill": ".venv/bin/python scripts/workshop.py init friday",
    "report": ".venv/bin/python scripts/workshop.py submit friday",
    "receipt": ".venv/bin/python scripts/workshop.py live friday finish",
}
MISSING: dict[str, dict[str, str | None]] = {
    route: {"error": "missing", "command": COMMANDS[route]} for route in ROUTES
}
# A missing receipt also says which run is current: none here.
MISSING["receipt"] = {**MISSING["receipt"], "current_run_id": None}
REFUSED = {"error": "refused"}
EVALUATOR = b"def recovered(evidence):\n    return False\n"
REPO = Path(__file__).resolve().parents[2]
# The CLI's own lint, imported as scripts/workshop.py imports it: from the labs folder on the
# path, which mypy does not search, so it cannot see these modules.
sys.path.insert(0, str(REPO / "workshop" / "labs"))
import lab_lint  # type: ignore[import-not-found]  # noqa: E402
import lab_manifest  # type: ignore[import-not-found]  # noqa: E402


def cli_lint(data, lab="friday"):
    """What ``workshop.py lint`` finds in these bytes, in the loader's shape."""
    manifest = lab_manifest.load_manifest(REPO, lab)
    findings = lab_lint.lint_skill(
        data, manifest, (REPO / manifest["scaffold"]["path"]).read_bytes()
    )
    return {
        "passed": not lab_lint.has_errors(findings),
        "problems": [
            {"level": item.level, "line": item.line, "message": item.message} for item in findings
        ],
    }


def token(sub=SUB, *, key=KEY, issuer=ISSUER, client=APP_CLIENT, use="access", lifetime=600):
    issued = int(time.time())
    claims = {
        "sub": sub,
        "iss": issuer,
        "client_id": client,
        "token_use": use,
        "iat": issued,
        "exp": issued + lifetime,
    }
    return jwt.encode(claims, key, algorithm="RS256")


class KeySet:
    """The user pool's published key set: only ``KEY`` signs its tokens."""

    def get_signing_key_from_jwt(self, _token):
        return SimpleNamespace(key=KEY.public_key())


def build(monkeypatch, tmp_path, *, api_key=API_KEY, local=False, isolated="1"):
    if isolated is None:
        monkeypatch.delenv("WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT", raising=False)
    else:
        monkeypatch.setenv("WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT", isolated)
    if api_key:
        monkeypatch.setenv("WORKSHOP_API_KEY", api_key)
    else:
        monkeypatch.delenv("WORKSHOP_API_KEY", raising=False)
    monkeypatch.setenv("COGNITO_ISSUER", ISSUER)
    monkeypatch.setenv("COGNITO_CLIENT_ID", APP_CLIENT)
    monkeypatch.delenv("WORKSHOP_AGENTCORE_RUNTIME_ARN", raising=False)
    monkeypatch.setattr(agentcore_auth, "key_set", lambda issuer: KeySet())
    app = create_app(local_bind_host="127.0.0.1" if local else None)
    return app


@pytest.fixture
def client(monkeypatch, tmp_path):
    app = build(monkeypatch, tmp_path)
    with TestClient(app) as test_client:
        app.state.live_comparisons.participant = tmp_path / "participant"
        yield test_client


@pytest.fixture
def opened(monkeypatch):
    """Every directory the loaders open, which is where every workspace read starts."""
    calls = []
    real = workspace.directory

    def spy(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(workspace, "directory", spy)
    return calls


def participant(client):
    return client.app.state.live_comparisons.participant


def folder_for(client, lab="friday"):
    folder = participant(client) / live.LANE_LAB_FOLDER[lab]
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def headers(*, client_id=CLIENT, access="", api_key=API_KEY):
    result = {"x-workshop-client-id": client_id}
    if api_key is not None:
        result["x-api-key"] = api_key
    if access is not None:
        result["x-workshop-agent-token"] = access or token()
    return result


def get(client, route, lab="friday", **overrides):
    return client.get(f"/agenteats/workspace/{lab}/{route}", headers=headers(**overrides))


def report_record(folder, exported_at="2026-09-27T12:00:00+00:00", evaluator=None):
    record = {
        "schema_version": 1,
        "evidence_kind": "authored_practice",
        "scenario": folder.name,
        "artifacts": {
            "SKILL.md": "1" * 64,
            "evaluator.py": evaluator or hashlib.sha256(EVALUATOR).hexdigest(),
        },
        "suites": [],
    }
    if exported_at is not None:
        record["exported_at"] = exported_at
    return record


def write_report(folder, name, **fields):
    record = report_record(folder, **fields)
    (folder / name).write_text(json.dumps(record, indent=2) + "\n")
    return record


def write_pointer(folder, content):
    live = folder / "live"
    live.mkdir(exist_ok=True)
    (live / "current.txt").write_text(content)


def write_receipt(folder, run_id=RUN):
    receipt = {"schema_version": "live-receipt-v1", "scenario": folder.name}
    if run_id is not None:
        receipt["run_id"] = run_id
    (folder / "live-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def full_workspace(client, lab="friday"):
    folder = folder_for(client, lab)
    (folder / "SKILL.md").write_text("# Operating skill\n")
    (folder / "evaluator.py").write_bytes(EVALUATOR)
    write_report(folder, "report-aaaaaaaaaaaa.json")
    write_receipt(folder)
    write_pointer(folder, f"{RUN}\n")
    return folder


def outside_secret(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text(f"{SECRET}\n")
    return secret


def assert_quiet(response, tmp_path):
    """An error names neither a path nor anything read from a file."""
    assert str(tmp_path) not in response.text
    assert SECRET not in response.text
    assert "Operating skill" not in response.text


# -- verified sign-in ---------------------------------------------------------------------


DENIED = {
    "wrong API key": (lambda: headers(api_key="guess"), 401),
    "no API key": (lambda: headers(api_key=None), 401),
    "local identity": (lambda: headers(client_id="local:" + "a" * 43), 403),
    "no identity": (lambda: headers(client_id=""), 403),
    "non-Cognito identity": (lambda: headers(client_id="auth:verified-user-42"), 403),
    "hashed identity": (lambda: headers(client_id="auth-sha256:" + "b" * 43), 403),
    "no token": (lambda: headers(access=None), 401),
    "empty token": (lambda: {**headers(), "x-workshop-agent-token": ""}, 401),
    "garbage token": (lambda: headers(access="not-a-jwt"), 401),
    "token signed by another key": (lambda: headers(access=token(key=STRANGER)), 401),
    "token from another issuer": (
        lambda: headers(access=token(issuer=ISSUER.replace("Workshop1", "Other1"))),
        401,
    ),
    "token for another app client": (lambda: headers(access=token(client="other-app")), 401),
    "ID token": (lambda: headers(access=token(use="id")), 401),
    "expired token": (lambda: headers(access=token(lifetime=-60)), 401),
    "token of another subject": (lambda: headers(access=token(OTHER)), 403),
    "identity of another subject": (lambda: headers(client_id=f"auth:cognito:{OTHER}"), 403),
}


@pytest.mark.parametrize("route", GUARDED)
@pytest.mark.parametrize("case", sorted(DENIED))
def test_only_the_verified_signed_in_participant_reads_workspace_files(
    client, opened, tmp_path, route, case
):
    full_workspace(client)
    make, status = DENIED[case]

    response = client.get(f"/agenteats/workspace/friday/{route}", headers=make())

    assert response.status_code == status
    assert opened == []
    assert_quiet(response, tmp_path)


@pytest.mark.parametrize("route", GUARDED)
def test_the_verified_participant_reads_each_file(client, route):
    full_workspace(client)

    response = get(client, route)

    assert response.status_code == 200
    assert response.json()["lab"] == "friday"


@pytest.mark.parametrize("route", GUARDED)
def test_a_local_identity_reads_nothing_even_in_an_isolated_deployment(
    monkeypatch, tmp_path, route
):
    app = build(monkeypatch, tmp_path, isolated="1")
    with TestClient(app) as local:
        app.state.live_comparisons.participant = tmp_path / "participant"
        full_workspace(local)
        calls = []
        real = workspace.directory
        monkeypatch.setattr(workspace, "directory", lambda *args: calls.append(args) or real(*args))
        checked = []
        verify = live.access_subject
        monkeypatch.setattr(
            live, "access_subject", lambda *args: checked.append(1) or verify(*args)
        )
        for access in (None, token()):
            response = get(local, route, client_id="local:" + "a" * 43, access=access)
            assert response.status_code == 403
        assert calls == []
        assert checked == [], "a local identity is refused before any token is checked"


@pytest.mark.parametrize("route", GUARDED)
def test_without_the_api_key_relay_nothing_is_read(monkeypatch, tmp_path, route):
    app = build(monkeypatch, tmp_path, api_key="", local=True)
    with TestClient(app) as keyless:
        app.state.live_comparisons.participant = tmp_path / "participant"
        full_workspace(keyless)
        calls = []
        real = workspace.directory
        monkeypatch.setattr(workspace, "directory", lambda *args: calls.append(args) or real(*args))
        response = get(keyless, route, api_key=None)
        assert response.status_code == 403
        assert calls == []


@pytest.mark.parametrize("isolated", [None, "", "0", "false", "shared"])
def test_outside_an_isolated_participant_deployment_nothing_is_read(
    monkeypatch, tmp_path, isolated
):
    app = build(monkeypatch, tmp_path, isolated=isolated)
    with TestClient(app) as shared:
        app.state.live_comparisons.participant = tmp_path / "participant"
        full_workspace(shared)
        calls = []
        real = workspace.directory
        monkeypatch.setattr(workspace, "directory", lambda *args: calls.append(args) or real(*args))
        for route in GUARDED:
            assert get(shared, route).status_code == 403
        assert calls == []


@pytest.mark.parametrize("isolated", ["1", "true", "YES", " yes "])
def test_an_isolated_participant_deployment_is_named_as_the_app_names_it(
    monkeypatch, tmp_path, isolated
):
    app = build(monkeypatch, tmp_path, isolated=isolated)
    with TestClient(app) as single:
        app.state.live_comparisons.participant = tmp_path / "participant"
        full_workspace(single)
        assert get(single, "skill").status_code == 200


@pytest.mark.parametrize("lab", ["week", "Friday", "friday.json", "midweek-friday"])
def test_only_the_three_labs_exist(client, opened, lab):
    full_workspace(client)
    response = get(client, "skill", lab=lab)
    assert response.status_code == 404
    assert response.json() != MISSING["skill"]
    assert opened == []


def test_unknown_files_are_not_routes(client):
    full_workspace(client)
    for route in ("evaluator", "SKILL.md", "worksheet"):
        assert get(client, route).status_code == 404


# -- SKILL.md -----------------------------------------------------------------------------


def test_the_skill_carries_its_hash_saved_time_and_text(client):
    folder = folder_for(client)
    data = "# Operating skill\r\ncafé ☕\n".encode()
    (folder / "SKILL.md").write_bytes(data)
    saved = datetime(2026, 9, 27, 11, 21, 5, tzinfo=UTC).timestamp()
    os.utime(folder / "SKILL.md", (saved, saved))

    response = get(client, "skill")

    assert response.status_code == 200
    assert response.json() == {
        "lab": "friday",
        "file": "SKILL.md",
        "sha256": hashlib.sha256(data).hexdigest(),
        "modified_at": "2026-09-27T11:21:05+00:00",
        "text": data.decode(),
        "lint": cli_lint(data),
    }


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl"])
def test_the_skill_carries_the_clis_lint_of_the_scaffold(client, lab):
    data = (REPO / lab_manifest.load_manifest(REPO, lab)["scaffold"]["path"]).read_bytes()
    (folder_for(client, lab) / "SKILL.md").write_bytes(data)

    lint = get(client, "skill", lab=lab).json()["lint"]

    assert lint == cli_lint(data, lab)
    assert lint["passed"] is False
    authored = lab_manifest.load_manifest(REPO, lab)["authored_sections"]
    todo = [item for item in lint["problems"] if item["level"] == "error"]
    assert [item["message"] for item in todo] == [
        "Remove the TODO marker once the section is written."
    ] * len(authored)


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl"])
def test_a_written_skill_passes_the_clis_lint(client, lab):
    manifest = lab_manifest.load_manifest(REPO, lab)
    data = (REPO / manifest["reference_candidate"]["path"]).read_bytes()
    (folder_for(client, lab) / "SKILL.md").write_bytes(data)

    lint = get(client, "skill", lab=lab).json()["lint"]

    assert lint == cli_lint(data, lab)
    assert lint["passed"] is True
    assert all(item["level"] != "error" for item in lint["problems"])


def test_without_a_readable_manifest_the_skill_has_no_lint(client, monkeypatch, tmp_path):
    (folder_for(client) / "SKILL.md").write_text("# Operating skill\n")
    monkeypatch.setattr(workspace, "REPO", tmp_path)
    monkeypatch.setattr(workspace, "MANIFESTS", {})
    response = get(client, "skill")
    assert response.status_code == 200
    assert response.json()["lint"] is None
    assert workspace.MANIFESTS == {}, "a manifest that could not be read is not kept"


def test_lab_manifest_returns_none_for_any_failure_not_only_os_or_value_errors(monkeypatch):
    """A broken lab module (an ``ImportError`` from a missing spec, or a ``SyntaxError`` from
    ``exec_module``) must not become a 500 on the skill route: `lab_manifest` returns None for
    it, same as the OSError and ValueError a bad manifest file raises."""
    monkeypatch.setattr(workspace, "MANIFESTS", {})

    def broken_import(name):
        raise RuntimeError("workshop/labs/lab_manifest.py cannot be loaded")

    monkeypatch.setattr(workspace, "lab_module", broken_import)

    assert workspace.lab_manifest("friday") is None


def test_a_lab_module_that_fails_to_import_is_forgotten_and_tried_again(monkeypatch, tmp_path):
    """`lab_module` registers its module in `sys.modules` before `exec_module`, so a module
    that raises partway through import must pop that registration; otherwise a later, fixed
    import would find the half-built module already there instead of importing fresh."""
    monkeypatch.setattr(workspace, "LAB_MODULES", tmp_path)
    qualified = "workshop_labs_broken"
    (tmp_path / "broken.py").write_text("def broken(:\n")  # a SyntaxError, not OS or ValueError

    with pytest.raises(SyntaxError):
        workspace.lab_module("broken")
    assert qualified not in sys.modules

    (tmp_path / "broken.py").write_text("value = 1\n")
    try:
        assert workspace.lab_module("broken").value == 1
    finally:
        workspace.lab_module.cache_clear()
        sys.modules.pop(qualified, None)


def test_skill_lint_caps_problems_at_100_but_keeps_the_real_passed_verdict(monkeypatch):
    """The app's schema for `lint.problems` refuses a list over 100 and falls the whole lint
    back to null (`workspace-files.ts`), so the server must cap it while still reporting the
    true `passed` computed from every finding, not only the capped ones."""
    scaffold = lab_manifest.load_manifest(REPO, "friday")["scaffold"]
    monkeypatch.setattr(workspace, "MANIFESTS", {"friday": {"scaffold": scaffold}})
    findings = [SimpleNamespace(level="warning", line=i + 1, message="x") for i in range(150)]
    fake_lint = SimpleNamespace(
        lint_skill=lambda data, manifest, scaffold: findings, has_errors=lambda f: False
    )
    monkeypatch.setattr(workspace, "lab_module", lambda name: fake_lint)

    result = workspace.skill_lint(b"whatever", "friday")

    assert result["passed"] is True
    assert len(result["problems"]) == 100
    assert result["problems"][0] == {"level": "warning", "line": 1, "message": "x"}


@pytest.mark.parametrize("text", ["x" * 32_000, "é" * 32_000, "\U0001f35c" * 32_000])
def test_a_skill_of_the_comparisons_full_length_loads(client, text):
    (folder_for(client) / "SKILL.md").write_text(text, encoding="utf-8")
    response = get(client, "skill")
    assert response.status_code == 200
    assert response.json()["text"] == text


@pytest.mark.parametrize("text", ["x" * 32_001, "é" * 32_001, "\U0001f35c" * 32_001])
def test_a_skill_longer_than_the_comparison_accepts_is_refused(client, tmp_path, text):
    (folder_for(client) / "SKILL.md").write_text(text, encoding="utf-8")
    response = get(client, "skill")
    assert (response.status_code, response.json()) == (404, REFUSED)
    assert_quiet(response, tmp_path)


def test_a_skill_that_is_not_utf8_is_refused(client, tmp_path):
    (folder_for(client) / "SKILL.md").write_bytes(b"# Operating skill\n\xff\xfe caf\xe9\n")
    response = get(client, "skill")
    assert (response.status_code, response.json()) == (404, REFUSED)
    assert_quiet(response, tmp_path)


@pytest.mark.parametrize("absent", ["file", "lab", "participant"])
def test_a_missing_skill_names_the_command_that_creates_it(client, absent):
    if absent == "file":
        (full_workspace(client) / "SKILL.md").unlink()
    elif absent == "lab":
        full_workspace(client, "midweek")

    response = get(client, "skill")

    assert (response.status_code, response.json()) == (404, MISSING["skill"])


# -- confinement --------------------------------------------------------------------------


def link_skill(client, tmp_path):
    (folder_for(client) / "SKILL.md").symlink_to(outside_secret(tmp_path))


def link_lab(client, tmp_path):
    real = tmp_path / "real-lab"
    real.mkdir()
    (real / "SKILL.md").write_text(f"{SECRET}\n")
    participant(client).mkdir(parents=True)
    (participant(client) / "02-friday-frenzy").symlink_to(real, target_is_directory=True)


def link_participant(client, tmp_path):
    real = tmp_path / "real-participant"
    (real / "02-friday-frenzy").mkdir(parents=True)
    (real / "02-friday-frenzy" / "SKILL.md").write_text(f"{SECRET}\n")
    participant(client).symlink_to(real, target_is_directory=True)


def dangling_skill(client, tmp_path):
    (folder_for(client) / "SKILL.md").symlink_to(tmp_path / "nowhere.md")


def directory_skill(client, tmp_path):
    (folder_for(client) / "SKILL.md").mkdir()


def file_for_lab(client, tmp_path):
    participant(client).mkdir(parents=True)
    (participant(client) / "02-friday-frenzy").write_text(f"{SECRET}\n")


REFUSED_SKILLS = {
    "symlinked file": link_skill,
    "symlinked lab directory": link_lab,
    "symlinked participant root": link_participant,
    "dangling symlink": dangling_skill,
    "directory in place of the file": directory_skill,
    "file in place of the lab directory": file_for_lab,
}


@pytest.mark.parametrize("case", sorted(REFUSED_SKILLS))
def test_a_link_or_a_wrong_file_type_anywhere_is_refused(client, tmp_path, case):
    REFUSED_SKILLS[case](client, tmp_path)
    response = get(client, "skill")
    assert (response.status_code, response.json()) == (404, REFUSED)
    assert_quiet(response, tmp_path)


def read_in_thread(client, route):
    found = []
    reader = threading.Thread(target=lambda: found.append(get(client, route)), daemon=True)
    reader.start()
    reader.join(5)
    return reader, found


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs POSIX named pipes")
@pytest.mark.parametrize(
    ("route", "name"),
    [
        ("skill", "SKILL.md"),
        ("report", "report-aaaaaaaaaaaa.json"),
        ("report", "evaluator.py"),
        ("receipt", "live-receipt.json"),
        ("receipt", "live/current.txt"),
    ],
)
def test_a_named_pipe_is_refused_without_blocking(client, tmp_path, route, name):
    path = full_workspace(client) / name
    path.unlink()
    os.mkfifo(path)
    reader, found = read_in_thread(client, route)
    blocked = reader.is_alive()
    if blocked:  # let the stuck reader finish so the process can exit
        os.close(os.open(path, os.O_WRONLY | os.O_NONBLOCK))
    assert not blocked
    assert (found[0].status_code, found[0].json()) == (404, REFUSED)


# -- the newest valid report --------------------------------------------------------------


def test_the_newest_report_is_chosen_by_its_own_exported_at(client):
    folder = full_workspace(client)
    newest = write_report(folder, "report-000000000000.json", exported_at="2026-09-27T13:00:00Z")
    write_report(folder, "report-ffffffffffff.json", exported_at="2026-09-27T12:30:00+00:00")
    old = time.time() - 3600
    os.utime(folder / "report-000000000000.json", (old, old))

    body = get(client, "report").json()

    assert body["file"] == "report-000000000000.json"
    assert body["exported_at"] == "2026-09-27T13:00:00Z"
    assert body["report"] == newest


def test_report_times_are_compared_as_instants(client):
    folder = full_workspace(client)
    write_report(folder, "report-bbbbbbbbbbbb.json", exported_at="2026-09-27T14:30:00+02:00")
    write_report(folder, "report-cccccccccccc.json", exported_at="2026-09-27T12:45:00+00:00")
    assert get(client, "report").json()["file"] == "report-cccccccccccc.json"


def test_a_tie_goes_to_the_later_file_name(client):
    folder = full_workspace(client)
    for name in ("report-dddddddddddd.json", "report-eeeeeeeeeeee.json"):
        write_report(folder, name, exported_at="2026-09-27T14:00:00+00:00")
    assert get(client, "report").json()["file"] == "report-eeeeeeeeeeee.json"


UNUSABLE_REPORTS = {
    "not JSON": b'{"exported_at": "2026-09-28T00:00:00+00:00", "suites": [',
    "not UTF-8": b'{"exported_at": "2026-09-28T00:00:00+00:00", "note": "caf\xe9"}',
    "not an object": b'[{"exported_at": "2026-09-28T00:00:00+00:00"}]',
    "no exported_at": b'{"schema_version": 1}',
    "exported_at not a string": b'{"exported_at": 1790000000}',
    "exported_at not a time": b'{"exported_at": "tomorrow"}',
    "exported_at without a time zone": b'{"exported_at": "2026-09-28T00:00:00"}',
    "a NaN": b'{"exported_at": "2026-09-28T00:00:00+00:00", "x": NaN}',
    "a lone surrogate": b'{"exported_at": "2026-09-28T00:00:00+00:00", "x": "\\ud800"}',
    "too deep": b'{"exported_at": "2026-09-28T00:00:00+00:00", "x": '
    + b"[" * 10_000
    + b"]" * 10_000
    + b"}",
}


@pytest.mark.parametrize("case", sorted(UNUSABLE_REPORTS))
def test_an_unusable_newer_report_is_skipped(client, case):
    folder = full_workspace(client)
    (folder / "report-zzzzzzzzzzzz.json").write_bytes(UNUSABLE_REPORTS[case])

    response = get(client, "report")

    assert response.status_code == 200
    assert response.json()["file"] == "report-aaaaaaaaaaaa.json"


def test_without_a_usable_report_the_report_command_is_named(client):
    folder = full_workspace(client)
    (folder / "report-aaaaaaaaaaaa.json").unlink()
    for index, content in enumerate(UNUSABLE_REPORTS.values()):
        (folder / f"report-{index:012d}.json").write_bytes(content)

    response = get(client, "report")

    assert (response.status_code, response.json()) == (404, MISSING["report"])


def test_hidden_temporary_and_other_files_are_never_reports(client):
    folder = full_workspace(client)
    late = "2026-12-31T00:00:00+00:00"
    for name in (
        ".report-bbbbbbbbbbbb.json.1234abcd.tmp",
        ".report-bbbbbbbbbbbb.json",
        "report-bbbbbbbbbbbb.json.tmp",
        "result-practice-bbbbbbbbbbbb.json",
        "freeze-bbbbbbbbbbbb.json",
        "report-.json",
        "report-with space.json",
    ):
        write_report(folder, name, exported_at=late)

    assert get(client, "report").json()["file"] == "report-aaaaaaaaaaaa.json"


def test_a_crashed_report_write_is_never_loaded(client):
    folder = full_workspace(client)
    (folder / "report-aaaaaaaaaaaa.json").unlink()
    (folder / ".report-bbbbbbbbbbbb.json.1234abcd.tmp").write_text('{"exported_at": "2026-')

    response = get(client, "report")

    assert (response.status_code, response.json()) == (404, MISSING["report"])


def test_a_report_at_the_browser_import_limit_loads(client):
    folder = full_workspace(client)
    record = report_record(folder, exported_at="2026-09-28T00:00:00+00:00")
    record["padding"] = ""
    size = len(json.dumps(record).encode())
    record["padding"] = "x" * (24_000 - size)
    (folder / "report-bbbbbbbbbbbb.json").write_text(json.dumps(record))
    assert (folder / "report-bbbbbbbbbbbb.json").stat().st_size == 24_000

    assert get(client, "report").json()["file"] == "report-bbbbbbbbbbbb.json"


def oversized_report(folder, tmp_path):
    record = report_record(folder, exported_at="2026-09-28T00:00:00+00:00")
    record["padding"] = "x" * 24_000
    (folder / "report-bbbbbbbbbbbb.json").write_text(json.dumps(record))


def linked_report(folder, tmp_path):
    target = tmp_path / "outside-report.json"
    target.write_text(json.dumps({**report_record(folder), "note": SECRET}))
    (folder / "report-bbbbbbbbbbbb.json").symlink_to(target)


def linked_evaluator(folder, tmp_path):
    (folder / "evaluator.py").unlink()
    (folder / "evaluator.py").symlink_to(outside_secret(tmp_path))


def directory_report(folder, tmp_path):
    (folder / "report-bbbbbbbbbbbb.json").mkdir()


REFUSED_REPORTS = {
    "oversized report": oversized_report,
    "symlinked report": linked_report,
    "symlinked evaluator": linked_evaluator,
    "directory named like a report": directory_report,
}


@pytest.mark.parametrize("case", sorted(REFUSED_REPORTS))
def test_a_report_that_cannot_be_read_safely_is_refused(client, tmp_path, case):
    REFUSED_REPORTS[case](full_workspace(client), tmp_path)
    response = get(client, "report")
    assert (response.status_code, response.json()) == (404, REFUSED)
    assert_quiet(response, tmp_path)


HARD_LINKS = {
    ("skill", "SKILL.md"): f"{SECRET}\n",
    ("report", "evaluator.py"): f"{SECRET}\n",
    ("receipt", "live-receipt.json"): json.dumps({"run_id": RUN, "note": SECRET}),
    ("receipt", "live/current.txt"): f"{RUN}\n",
}


@pytest.mark.parametrize(("route", "name"), sorted(HARD_LINKS))
def test_a_hard_link_to_a_file_outside_the_workspace_is_refused(client, tmp_path, route, name):
    path = full_workspace(client) / name
    outside = tmp_path / "outside-file"
    outside.write_text(HARD_LINKS[(route, name)])
    path.unlink()
    os.link(outside, path)

    response = get(client, route)

    assert (response.status_code, response.json()) == (404, REFUSED)
    assert_quiet(response, tmp_path)


def test_a_hard_linked_report_is_skipped_as_write_json_publishes_it(client):
    folder = full_workspace(client)
    hidden = folder / ".report-bbbbbbbbbbbb.json.1234abcd.tmp"
    hidden.write_text(json.dumps(report_record(folder, exported_at="2026-12-31T00:00:00+00:00")))
    os.link(hidden, folder / "report-bbbbbbbbbbbb.json")

    assert get(client, "report").json()["file"] == "report-aaaaaaaaaaaa.json"
    (folder / "report-aaaaaaaaaaaa.json").unlink()
    response = get(client, "report")
    assert (response.status_code, response.json()) == (404, MISSING["report"])


# -- the evaluator the report tested ------------------------------------------------------


def test_a_report_of_the_current_evaluator_matches(client):
    full_workspace(client)
    current = hashlib.sha256(EVALUATOR).hexdigest()

    body = get(client, "report").json()

    assert body["report_evaluator_sha256"] == current
    assert body["current_evaluator_sha256"] == current
    assert body["matches_current_evaluator"] is True


def test_a_report_of_an_earlier_evaluator_does_not_match(client):
    folder = full_workspace(client)
    edited = EVALUATOR + b"# edited after the report\n"
    (folder / "evaluator.py").write_bytes(edited)

    body = get(client, "report").json()

    assert body["report_evaluator_sha256"] == hashlib.sha256(EVALUATOR).hexdigest()
    assert body["current_evaluator_sha256"] == hashlib.sha256(edited).hexdigest()
    assert body["matches_current_evaluator"] is False


def test_without_an_evaluator_nothing_matches(client):
    folder = full_workspace(client)
    (folder / "evaluator.py").unlink()

    body = get(client, "report").json()

    assert body["current_evaluator_sha256"] is None
    assert body["matches_current_evaluator"] is False


@pytest.mark.parametrize(
    "artifacts",
    [None, "not an object", {}, {"evaluator.py": "short"}, {"evaluator.py": "A" * 64}],
)
def test_a_report_without_a_valid_evaluator_hash_never_matches(client, artifacts):
    folder = full_workspace(client)
    (folder / "evaluator.py").unlink()
    record = report_record(folder, exported_at="2026-09-28T00:00:00+00:00")
    record["artifacts"] = artifacts
    (folder / "report-bbbbbbbbbbbb.json").write_text(json.dumps(record))

    body = get(client, "report").json()

    assert body["file"] == "report-bbbbbbbbbbbb.json"
    assert body["report_evaluator_sha256"] is None
    assert body["current_evaluator_sha256"] is None
    assert body["matches_current_evaluator"] is False


# -- the receipt and the current run ------------------------------------------------------


def test_a_receipt_of_the_current_run_matches_without_live_workers(client):
    folder = full_workspace(client)

    response = get(client, "receipt")

    assert not (folder / "live" / RUN / "state.json").exists()
    assert response.status_code == 200
    assert response.json() == {
        "lab": "friday",
        "current_run_id": RUN,
        "receipt_run_id": RUN,
        "matches_current_run": True,
        "receipt": json.loads((folder / "live-receipt.json").read_text()),
    }


def test_a_receipt_of_an_earlier_run_does_not_match(client):
    folder = full_workspace(client)
    write_receipt(folder, EARLIER)

    body = get(client, "receipt").json()

    assert (body["current_run_id"], body["receipt_run_id"]) == (RUN, EARLIER)
    assert body["matches_current_run"] is False


POINTERS = {
    "no pointer": None,
    "another lab's run": "midweek-20260927T112241Z-0bdff787\n",
    "not a run ID": "../../etc/passwd\n",
    "not ASCII": "friday-20260927T112241Z-0bdff78é\n",
    "empty": "",
}


@pytest.mark.parametrize("case", sorted(POINTERS))
def test_without_a_valid_pointer_there_is_no_current_run(client, case):
    folder = full_workspace(client)
    (folder / "live" / "current.txt").unlink()
    if POINTERS[case] is not None:
        write_pointer(folder, POINTERS[case])

    body = get(client, "receipt").json()

    assert body["current_run_id"] is None
    assert body["receipt_run_id"] == RUN
    assert body["matches_current_run"] is False


def test_a_receipt_without_a_run_never_matches_an_absent_pointer(client):
    folder = full_workspace(client)
    (folder / "live" / "current.txt").unlink()
    write_receipt(folder, None)

    body = get(client, "receipt").json()

    assert (body["current_run_id"], body["receipt_run_id"]) == (None, None)
    assert body["matches_current_run"] is False


@pytest.mark.parametrize("receipt", [[RUN], {"run_id": "../../etc/passwd"}, {"run_id": 7}])
def test_the_backend_labels_but_does_not_judge_the_receipt(client, receipt):
    folder = full_workspace(client)
    (folder / "live-receipt.json").write_text(json.dumps(receipt))

    body = get(client, "receipt").json()

    assert body["receipt"] == receipt
    assert body["receipt_run_id"] is None
    assert body["matches_current_run"] is False


def test_a_missing_receipt_names_finish_and_the_current_run(client):
    folder = full_workspace(client)
    (folder / "live-receipt.json").unlink()
    response = get(client, "receipt")
    assert (response.status_code, response.json()) == (
        404,
        {**MISSING["receipt"], "current_run_id": RUN},
    )


@pytest.mark.parametrize("case", sorted(POINTERS))
def test_a_missing_receipt_names_no_run_without_a_valid_pointer(client, case):
    folder = full_workspace(client)
    (folder / "live-receipt.json").unlink()
    (folder / "live" / "current.txt").unlink()
    if POINTERS[case] is not None:
        write_pointer(folder, POINTERS[case])
    response = get(client, "receipt")
    assert (response.status_code, response.json()) == (404, MISSING["receipt"])


def test_a_missing_receipt_with_an_unsafe_pointer_is_refused(client, tmp_path):
    folder = full_workspace(client)
    (folder / "live-receipt.json").unlink()
    linked_pointer(folder, tmp_path)
    response = get(client, "receipt")
    assert (response.status_code, response.json()) == (404, REFUSED)
    assert_quiet(response, tmp_path)


def test_a_manifest_that_could_not_be_read_is_read_again(client, monkeypatch):
    folder = full_workspace(client)
    monkeypatch.setattr(workspace, "MANIFESTS", {})
    real = workspace.lab_module("lab_manifest").load_manifest
    calls = []

    def flaky(repo, lab):
        calls.append(lab)
        if len(calls) == 1:
            raise OSError("transient")
        return real(repo, lab)

    monkeypatch.setattr(workspace.lab_module("lab_manifest"), "load_manifest", flaky)
    assert get(client, "skill").json()["lint"] is None
    assert get(client, "skill").json()["lint"] == cli_lint((folder / "SKILL.md").read_bytes())
    assert calls == ["friday", "friday"]


def test_a_receipt_at_the_app_import_limit_loads(client):
    folder = full_workspace(client)
    receipt = {"run_id": RUN, "padding": ""}
    receipt["padding"] = "x" * (65_536 - len(json.dumps(receipt).encode()))
    (folder / "live-receipt.json").write_text(json.dumps(receipt))
    assert (folder / "live-receipt.json").stat().st_size == 65_536

    assert get(client, "receipt").json()["matches_current_run"] is True


def oversized_receipt(folder, tmp_path):
    (folder / "live-receipt.json").write_text(json.dumps({"run_id": RUN, "x": "x" * 65_536}))


def unparsable_receipt(folder, tmp_path):
    (folder / "live-receipt.json").write_text(f'{{"run_id": "{RUN}", "note": "{SECRET}"')


def non_utf8_receipt(folder, tmp_path):
    (folder / "live-receipt.json").write_bytes(b'{"run_id": "caf\xe9"}')


def linked_receipt(folder, tmp_path):
    (folder / "live-receipt.json").unlink()
    (folder / "live-receipt.json").symlink_to(outside_secret(tmp_path))


def linked_live(folder, tmp_path):
    real = tmp_path / "real-live"
    real.mkdir()
    (real / "current.txt").write_text(f"{RUN}\n")
    for path in (folder / "live").iterdir():
        path.unlink()
    (folder / "live").rmdir()
    (folder / "live").symlink_to(real, target_is_directory=True)


def linked_pointer(folder, tmp_path):
    target = tmp_path / "pointer.txt"
    target.write_text(f"{RUN}\n")
    (folder / "live" / "current.txt").unlink()
    (folder / "live" / "current.txt").symlink_to(target)


def oversized_pointer(folder, tmp_path):
    write_pointer(folder, f"{RUN}\n" + " " * 64)


REFUSED_RECEIPTS = {
    "oversized receipt": oversized_receipt,
    "receipt not JSON": unparsable_receipt,
    "receipt not UTF-8": non_utf8_receipt,
    "symlinked receipt": linked_receipt,
    "symlinked live directory": linked_live,
    "symlinked pointer": linked_pointer,
    "oversized pointer": oversized_pointer,
}


@pytest.mark.parametrize("case", sorted(REFUSED_RECEIPTS))
def test_a_receipt_that_cannot_be_read_safely_is_refused(client, tmp_path, case):
    REFUSED_RECEIPTS[case](full_workspace(client), tmp_path)
    response = get(client, "receipt")
    assert (response.status_code, response.json()) == (404, REFUSED)
    assert_quiet(response, tmp_path)


@pytest.mark.parametrize("lab", ["midweek", "superbowl"])
def test_each_lab_reads_only_its_own_folder(client, lab):
    full_workspace(client, "friday")
    for route in ROUTES:
        response = get(client, route, lab=lab)
        expected = {
            "error": "missing",
            "command": COMMANDS[route].replace("friday", shown_lab(lab)),
        }
        if route == "receipt":
            expected["current_run_id"] = None
        assert (response.status_code, response.json()) == (404, expected)
    folder = full_workspace(client, lab)
    write_pointer(folder, f"{lab}-20260927T112241Z-0bdff787\n")
    write_receipt(folder, f"{lab}-20260927T112241Z-0bdff787")
    assert get(client, "receipt", lab=lab).json()["matches_current_run"] is True


# -- the live run's status ----------------------------------------------------------------


LIFETIME = timedelta(seconds=live.LANE_WORKER_LIFETIME_SECONDS)


def write_state(folder, run=RUN, *, started=None, workers=True, **fields):
    """A run's ``state.json`` as ``LaneRun.begin`` writes it, and the pointer naming it."""
    started = started or datetime.now(UTC) - timedelta(minutes=10)
    run_folder = folder / "live" / run
    run_folder.mkdir(parents=True, exist_ok=True)
    state = {
        "run_id": run,
        "started_at": started.isoformat(),
        "pids": {"order-a": {"pid": 4242}} if workers else {},
        **fields,
    }
    (run_folder / "state.json").write_text(json.dumps(state) + "\n")
    write_pointer(folder, f"{run}\n")
    return started


def live_status(client, lab="friday"):
    response = get(client, "live", lab=lab)
    assert response.status_code == 200
    return response.json()


def test_without_a_run_the_live_status_is_none(client):
    folder_for(client)
    body = live_status(client)
    assert {key: body[key] for key in ("lab", "run_id", "state", "deadline_at")} == {
        "lab": "friday",
        "run_id": None,
        "state": "none",
        "deadline_at": None,
    }


def test_before_init_there_is_no_run_rather_than_a_missing_file(client):
    assert live_status(client, "midweek")["state"] == "none"


def test_a_started_run_carries_its_worker_deadline_and_its_finish_deadline(client):
    started = write_state(folder_for(client))
    body = live_status(client)
    assert (body["state"], body["run_id"], body["incident_established"]) == (
        "started",
        RUN,
        False,
    )
    assert body["started_at"] == started.isoformat()
    assert body["expires_at"] == (started + LIFETIME).isoformat()
    verb, need = workspace.DEADLINES["friday"]
    assert (body["deadline_verb"], verb) == ("finish", "finish")
    assert body["deadline_at"] == (started + LIFETIME - timedelta(seconds=need)).isoformat()
    assert datetime.fromisoformat(body["observed_at"]).tzinfo is not None


@pytest.mark.parametrize(
    ("lab", "fields"),
    [
        ("midweek", {"incident_established": True}),
        ("friday", {"incident_established": True}),
        ("superbowl", {"incident": {"established": True}}),
    ],
)
def test_each_labs_established_incident_is_observed(client, lab, fields):
    run = f"{lab}-20260930T021550Z-0393b4bc"
    write_state(folder_for(client, lab), run, **fields)
    body = live_status(client, lab)
    assert (body["state"], body["run_id"], body["incident_established"]) == (
        "incident",
        run,
        True,
    )


@pytest.mark.parametrize(
    "fields",
    [
        {"incident": {"established": False}},
        {"incident_established": False},
        {"incident_established": "yes"},
        {"incident": "established"},
    ],
)
def test_an_incident_not_established_leaves_the_run_started(client, fields):
    write_state(folder_for(client), **fields)
    assert live_status(client)["state"] == "started"


@pytest.mark.parametrize(
    ("track", "blocker"),
    [("eta", "eta"), ("protected", "settlement")],
)
def test_fridays_established_incident_names_the_blocker_the_run_started_with(
    client, track, blocker
):
    """``inject`` records the track it started; the live status carries it, so a page that loads
    after the inject left the journal's newest records still knows the run's route."""
    write_state(folder_for(client), incident_established=True, track=track)
    body = live_status(client)
    assert (body["state"], body["blocker"]) == ("incident", blocker)


@pytest.mark.parametrize(
    ("lab", "fields"),
    [
        ("friday", {"track": "eta"}),
        ("friday", {"incident_established": True, "track": "other"}),
        ("friday", {"incident_established": True}),
        ("midweek", {"incident_established": True, "track": "eta"}),
        ("superbowl", {"incident": {"established": True}, "track": "eta"}),
    ],
)
def test_no_blocker_is_named_before_the_incident_or_outside_friday(client, lab, fields):
    run = RUN if lab == "friday" else f"{lab}-20260930T021550Z-0393b4bc"
    write_state(folder_for(client, lab), run, **fields)
    assert live_status(client, lab)["blocker"] is None


def test_a_lab_with_no_run_names_no_blocker(client):
    folder_for(client)
    assert live_status(client)["blocker"] is None


def test_a_run_that_owns_no_workers_is_stopped(client):
    write_state(folder_for(client), workers=False, incident_established=True)
    assert live_status(client)["state"] == "stopped"


def test_a_run_whose_workers_died_with_the_host_is_stopped(client, fake_proc):
    """A restart leaves ``pids`` recorded and nothing running: not an incident for 4 hours."""
    write_state(folder_for(client), incident_established=True)
    assert live_status(client)["state"] == "stopped"


def test_a_run_with_a_running_worker_keeps_its_incident(client, fake_proc):
    fake_proc.process(4242, ("java", "x"))
    worker = {"pid": 4242, "birth": "1000", "identity": "x"}
    write_state(folder_for(client), incident_established=True, pids={"order-a": worker})
    assert live_status(client)["state"] == "incident"


def test_a_run_being_finished_keeps_its_incident_until_the_receipt(client):
    """On the 8 November 2026 test event Finish had stopped the workers and was judging them,
    and the app read Run stopped: Customer impact lost its check and Start traffic would have
    opened mid-Finish. ``finishing_at`` keeps the run in its incident until the receipt."""
    marked = (datetime.now(UTC) - timedelta(seconds=20)).isoformat()
    write_state(folder_for(client), workers=False, incident_established=True, finishing_at=marked)
    assert live_status(client)["state"] == "incident"


def test_a_finish_mark_older_than_any_finish_is_a_stopped_run(client):
    """A Finish that was killed leaves its mark; after ``FINISHING_SECONDS`` the run is stopped."""
    old = datetime.now(UTC) - timedelta(seconds=workspace.FINISHING_SECONDS + 1)
    write_state(
        folder_for(client), workers=False, incident_established=True, finishing_at=old.isoformat()
    )
    assert live_status(client)["state"] == "stopped"


def test_a_run_past_its_worker_lifetime_is_expired_whatever_its_pids_say(client):
    write_state(
        folder_for(client),
        started=datetime.now(UTC) - LIFETIME - timedelta(seconds=1),
        incident_established=True,
    )
    assert live_status(client)["state"] == "expired"


@pytest.mark.parametrize("recovered", [True, False])
def test_a_receipt_for_the_current_run_finishes_it(client, recovered):
    folder = folder_for(client)
    write_state(folder, workers=False, incident_established=True)
    receipt = {"schema_version": "live-receipt-v1", "run_id": RUN, "recovered": recovered}
    (folder / "live-receipt.json").write_text(json.dumps(receipt))
    body = live_status(client)
    assert (body["state"], body["recovered"]) == ("finished", recovered)


def test_a_receipt_for_an_earlier_run_does_not_finish_the_current_one(client):
    folder = folder_for(client)
    write_state(folder, incident_established=True)
    write_receipt(folder, EARLIER)
    body = live_status(client)
    assert (body["state"], body["recovered"]) == ("incident", None)


@pytest.mark.parametrize(
    "state",
    [None, "not json", "[]", json.dumps({"run_id": EARLIER, "pids": {}}), json.dumps({})],
)
def test_a_run_whose_state_cannot_be_read_is_unknown(client, state):
    folder = folder_for(client)
    write_pointer(folder, f"{RUN}\n")
    if state is not None:
        (folder / "live" / RUN).mkdir()
        (folder / "live" / RUN / "state.json").write_text(state)
    assert live_status(client)["state"] == "unknown"


def test_another_labs_run_is_not_this_labs_run(client):
    folder = folder_for(client, "midweek")
    write_state(folder, run=RUN)
    assert live_status(client, "midweek")["state"] == "none"


def linked_state(folder, tmp_path):
    write_state(folder)
    state = folder / "live" / RUN / "state.json"
    outside = tmp_path / "state.json"
    outside.write_text(state.read_text().replace("order-a", SECRET))
    state.unlink()
    state.symlink_to(outside)


def linked_run(folder, tmp_path):
    write_state(folder)
    outside = tmp_path / "elsewhere"
    (folder / "live" / RUN).rename(outside)
    (folder / "live" / RUN).symlink_to(outside, target_is_directory=True)


def oversized_state(folder, tmp_path):
    write_state(folder, padding="x" * live.MAX_STATE_BYTES)


@pytest.mark.parametrize("make", [linked_state, linked_run, oversized_state])
def test_a_state_that_cannot_be_read_safely_is_refused(client, tmp_path, make):
    make(folder_for(client), tmp_path)
    response = get(client, "live")
    assert (response.status_code, response.json()) == (404, REFUSED)
    assert_quiet(response, tmp_path)


PARITY = {
    "no workers": {"workers": False},
    "workers": {},
    "established": {"incident_established": True},
    "expired": {"started": datetime.now(UTC) - LIFETIME - timedelta(seconds=1)},
    "a minute left": {"started": datetime.now(UTC) - LIFETIME + timedelta(minutes=1)},
}


@pytest.mark.parametrize("case", sorted(PARITY))
def test_the_status_says_live_exactly_when_a_comparison_records_the_run(client, case):
    """``started`` and ``incident`` are the states whose comparison records a live run."""
    folder = folder_for(client)
    write_state(folder, **PARITY[case])
    recorded = live.lane_run_id(participant(client), "friday")
    assert (live_status(client)["state"] in {"started", "incident"}) == (recorded is not None)


ARTIFACT_ROUTE = "/agenteats/workspace/midweek/eval-artifacts"


def upload_artifact(
    client, name="grader.py", text="raise RuntimeError('must never execute')\n", digest=None, **auth
):
    return client.post(
        ARTIFACT_ROUTE,
        headers=headers(**auth),
        json={
            "file": name,
            "text": text,
            "expected_sha256": digest,
        },
    )


def test_midweek_authored_upload_is_saved_not_executed_and_preserves_prior_file(client):
    folder = folder_for(client, "midweek")
    prior = b"def confirmed(evidence): return False\n"
    (folder / "grader.py").write_bytes(prior)
    digest = hashlib.sha256(prior).hexdigest()
    result = upload_artifact(client, digest=digest)
    assert result.status_code == 200
    assert result.json()["saved"]
    assert (folder / result.json()["backup"]).read_bytes() == prior
    saved = (folder / "grader.py").read_text()
    assert saved.startswith("raise RuntimeError")
    files = get(client, "eval-artifacts", "midweek").json()["files"]
    assert files["grader.py"]["text"] == saved
    retry = upload_artifact(client, digest=digest)
    assert retry.json()["unchanged"] is True
    assert len(list(folder.glob("*.before-upload-*"))) == 1
    assert not list(folder.glob(".eval-upload-*"))


@pytest.mark.parametrize(
    "auth",
    [
        {"client_id": "local:anonymous"},
        {"access": token(key=STRANGER)},
        {"api_key": "wrong"},
    ],
)
def test_midweek_upload_requires_verified_participant_and_relay(client, opened, auth):
    assert upload_artifact(client, **auth).status_code in (401, 403)
    assert opened == []


def test_midweek_upload_requires_isolated_host(client, monkeypatch, opened):
    monkeypatch.setenv("WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT", "0")
    assert upload_artifact(client).status_code == 403
    assert opened == []


@pytest.mark.parametrize("name", ["../.env", "eval-loop.json", "live/current.txt", "notes.md"])
def test_midweek_upload_cannot_write_records_or_arbitrary_paths(client, name):
    folder = folder_for(client, "midweek")
    assert upload_artifact(client, name=name).status_code == 422
    assert list(folder.iterdir()) == []


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "lock-symlink"])
def test_midweek_upload_refuses_links_and_does_not_change_their_target(client, tmp_path, kind):
    folder = folder_for(client, "midweek")
    secret = tmp_path / "outside.txt"
    secret.write_text(SECRET)
    if kind == "symlink":
        (folder / "grader.py").symlink_to(secret)
    elif kind == "hardlink":
        os.link(secret, folder / "grader.py")
    else:
        (folder / "live").mkdir()
        (folder / "live/.authored.lock").symlink_to(secret)
    response = upload_artifact(client)
    assert response.status_code == 400
    assert SECRET not in response.text
    assert secret.read_text() == SECRET


def test_midweek_upload_refuses_concurrent_command_and_changed_editor_file(client):
    folder = folder_for(client, "midweek")
    (folder / "live").mkdir()
    with (folder / "live/.authored.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        busy = upload_artifact(client)
        assert (busy.status_code, busy.json()) == (409, {"error": "busy"})
        assert not (folder / "grader.py").exists()
    (folder / "grader.py").write_text("new editor work")
    changed = upload_artifact(client)
    assert (changed.status_code, changed.json()) == (409, {"error": "changed"})
    assert (folder / "grader.py").read_text() == "new editor work"


def test_worksheet_notes_are_saved_not_executed_and_keep_the_previous_file(client):
    folder = folder_for(client, "midweek")
    prior = b"# Worksheet\n\nnotes\n"
    (folder / "worksheet.md").write_bytes(prior)
    digest = hashlib.sha256(prior).hexdigest()
    text = "# Worksheet\n\n$(touch pwned) `rm -rf /` notes, edited\n"
    saved = upload_artifact(client, name="worksheet.md", text=text, digest=digest)
    assert saved.status_code == 200 and saved.json()["saved"]
    assert (folder / "worksheet.md").read_text() == text
    assert (folder / saved.json()["backup"]).read_bytes() == prior
    assert not (folder / "pwned").exists()
    listed = get(client, "eval-artifacts", "midweek").json()["files"]["worksheet.md"]
    assert listed == {"text": text, "sha256": hashlib.sha256(text.encode()).hexdigest()}
    stale = upload_artifact(client, name="worksheet.md", text=text + "more\n", digest=digest)
    assert (stale.status_code, stale.json()) == (409, {"error": "changed"})
    assert (folder / "worksheet.md").read_text() == text


def test_worksheet_save_waits_for_the_authored_lock_and_refuses_links_and_size(client, tmp_path):
    folder = folder_for(client, "midweek")
    (folder / "live").mkdir()
    with (folder / "live/.authored.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        busy = upload_artifact(client, name="worksheet.md", text="notes\n")
        assert (busy.status_code, busy.json()) == (409, {"error": "busy"})
        assert not (folder / "worksheet.md").exists()
    assert upload_artifact(client, name="worksheet.md", text="é" * 16_001).status_code == 400
    assert upload_artifact(client, name="worksheet.md", text="x" * 32_001).status_code == 422
    secret = tmp_path / "outside.txt"
    secret.write_text(SECRET)
    (folder / "worksheet.md").symlink_to(secret)
    response = upload_artifact(client, name="worksheet.md", text="notes\n")
    assert response.status_code == 400 and SECRET not in response.text
    assert secret.read_text() == SECRET
    # A linked worksheet is left out of the listing, never hiding the other files.
    (folder / "SKILL.md").write_text("# skill\n")
    files = get(client, "eval-artifacts", "midweek").json()["files"]
    assert "SKILL.md" in files and "worksheet.md" not in files


def test_skill_save_answers_busy_while_a_command_runs_and_then_succeeds_unchanged(client):
    """A busy refusal writes nothing and keeps the digest valid: the same save works after."""
    folder = folder_for(client, "midweek")
    prior = b"---\nname: x\n---\n\n## Execution sequence\n\nTODO\n"
    (folder / "SKILL.md").write_bytes(prior)
    digest = hashlib.sha256(prior).hexdigest()
    text = prior.decode().replace("TODO", "- [persist_corrected_config] Ask the owner.")
    (folder / "live").mkdir()
    with (folder / "live/.authored.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        busy = upload_artifact(client, name="SKILL.md", text=text, digest=digest)
        assert (busy.status_code, busy.json()) == (409, {"error": "busy"})
        assert (folder / "SKILL.md").read_bytes() == prior
        assert not list(folder.glob("*.before-upload-*"))
    saved = upload_artifact(client, name="SKILL.md", text=text, digest=digest)
    assert saved.status_code == 200
    assert (folder / "SKILL.md").read_text() == text
    assert (folder / saved.json()["backup"]).read_bytes() == prior
    stale = upload_artifact(client, name="SKILL.md", text=text + "more\n", digest=digest)
    assert (stale.status_code, stale.json()) == (409, {"error": "changed"})


def test_skill_save_lands_while_a_live_command_holds_the_command_lock(client):
    """Start incident holds the command lock for minutes and never reads SKILL.md, so a save
    made while it runs lands at once instead of waiting for it."""
    folder = folder_for(client, "midweek")
    prior = b"---\nname: x\n---\n\n## Execution sequence\n\nTODO\n"
    (folder / "SKILL.md").write_bytes(prior)
    digest = hashlib.sha256(prior).hexdigest()
    text = prior.decode().replace("TODO", "- [persist_corrected_config] Ask the owner.")
    (folder / "live").mkdir()
    with (folder / "live/.command.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        saved = upload_artifact(client, name="SKILL.md", text=text, digest=digest)
        assert saved.status_code == 200
        assert (folder / "SKILL.md").read_text() == text


STARTER = (REPO / "labs/02-friday-frenzy/evaluator-starter.py").read_text()
BLOCK_LINE = "        protected = False\n"


def with_block(text, replacement="        protected = evidence['checkpoint_committed']\n"):
    assert text.count(BLOCK_LINE) == 1
    return text.replace(BLOCK_LINE, replacement)


def evaluator_in(client, text=STARTER, lab="friday"):
    folder = folder_for(client, lab)
    (folder / "evaluator.py").write_text(text)
    return folder, hashlib.sha256(text.encode()).hexdigest()


def save_evaluator(client, text, digest, lab="friday"):
    return client.post(
        f"/agenteats/workspace/{lab}/eval-artifacts",
        headers=headers(),
        json={"file": "evaluator.py", "text": text, "expected_sha256": digest},
    )


def test_an_evaluator_save_changes_only_the_marked_block_and_keeps_the_previous_file(client):
    folder, digest = evaluator_in(client)
    edited = with_block(STARTER)
    result = save_evaluator(client, edited, digest)
    assert (result.status_code, result.json()["saved"]) == (200, True)
    assert (folder / "evaluator.py").read_text() == edited
    assert (folder / result.json()["backup"]).read_text() == STARTER
    listed = get(client, "eval-artifacts", "friday").json()["files"]["evaluator.py"]
    assert listed == {"text": edited, "sha256": hashlib.sha256(edited.encode()).hexdigest()}


def test_an_evaluator_save_is_never_executed(client, tmp_path):
    _, digest = evaluator_in(client)
    proof = tmp_path / "ran"
    edited = with_block(
        STARTER, f"        open({str(proof)!r}, 'w').close()\n        protected = False\n"
    )
    assert save_evaluator(client, edited, digest).status_code == 200
    assert not proof.exists()


@pytest.mark.parametrize(
    "outside",
    [
        lambda text: text.replace("def recovered", "def recovered_elsewhere"),
        lambda text: "import os\n" + text,
        lambda text: text + "\nprint('after the block')\n",
        lambda text: text.replace(
            "        # WORKSHOP START", "        # WORKSHOP START\n        # WORKSHOP START"
        ),
        lambda text: text.replace(
            "        # WORKSHOP END", "        # WORKSHOP END\n        # WORKSHOP END"
        ),
        lambda text: text.replace("        # WORKSHOP START", "        # WORKSHOP BEGIN"),
        lambda text: text.replace("        # WORKSHOP END", ""),
        lambda text: text.replace("        # WORKSHOP START", "  # WORKSHOP START"),
    ],
)
def test_an_evaluator_save_that_changes_text_outside_the_markers_is_refused(client, outside):
    folder, digest = evaluator_in(client)
    refused = save_evaluator(client, outside(STARTER), digest)
    assert (refused.status_code, refused.json()) == (400, {"error": "refused"})
    assert (folder / "evaluator.py").read_text() == STARTER
    assert not list(folder.glob("*.before-upload-*"))


def test_an_evaluator_whose_markers_are_gone_cannot_be_saved_over_from_the_app(client):
    broken = STARTER.replace("        # WORKSHOP END", "")
    folder, digest = evaluator_in(client, broken)
    refused = save_evaluator(client, STARTER, digest)
    assert refused.status_code == 400
    assert (folder / "evaluator.py").read_text() == broken


def test_a_save_never_creates_an_evaluator(client):
    folder = folder_for(client, "friday")
    assert save_evaluator(client, STARTER, None).status_code == 400
    assert not (folder / "evaluator.py").exists()


def test_an_evaluator_save_answers_busy_and_changed_like_the_skill_save(client):
    folder, digest = evaluator_in(client)
    edited = with_block(STARTER)
    (folder / "live").mkdir()
    with (folder / "live/.authored.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        busy = save_evaluator(client, edited, digest)
        assert (busy.status_code, busy.json()) == (409, {"error": "busy"})
    assert (folder / "evaluator.py").read_text() == STARTER
    (folder / "evaluator.py").write_text(STARTER + "# Code Editor was here\n")
    changed = save_evaluator(client, edited, digest)
    assert (changed.status_code, changed.json()) == (409, {"error": "changed"})


def test_an_evaluator_save_refuses_links_and_over_the_cap(client, tmp_path):
    folder, digest = evaluator_in(client)
    huge = with_block(STARTER, "        protected = False  # " + "x" * 33_000 + "\n")
    assert save_evaluator(client, huge, digest).status_code == 422
    secret = tmp_path / "outside.txt"
    secret.write_text(SECRET)
    (folder / "evaluator.py").unlink()
    os.link(secret, folder / "evaluator.py")
    assert save_evaluator(client, with_block(STARTER), digest).status_code == 400
    assert secret.read_text() == SECRET


def test_an_evaluator_that_cannot_be_listed_never_hides_the_other_files(client):
    folder = folder_for(client, "friday")
    (folder / "grader.py").write_text("x")
    (folder / "evaluator.py").write_bytes(b"#" * 40_000)
    files = get(client, "eval-artifacts", "friday").json()["files"]
    assert list(files) == ["grader.py"]


@pytest.mark.parametrize("text", ["[]", "NaN", "{", '{"x": NaN}', '"scalar"'])
def test_midweek_upload_refuses_invalid_json(client, text):
    folder = folder_for(client, "midweek")
    assert upload_artifact(client, name="rubric.json", text=text).status_code == 400
    assert not (folder / "rubric.json").exists()


def test_lab_upload_bounds_bytes_and_keeps_workspaces_separate(client):
    folder_for(client, "midweek")
    assert upload_artifact(client, text="λ" * 20_000).status_code == 400
    for lab in ("friday", "superbowl"):
        folder = folder_for(client, lab)
        response = client.post(
            f"/agenteats/workspace/{lab}/eval-artifacts",
            headers=headers(),
            json={"file": "grader.py", "text": "x"},
        )
        assert response.status_code == 200
        assert (folder / "grader.py").read_text() == "x"


# -- the Start incident record ------------------------------------------------------------


def start_record(**changes):
    """A Start incident record as ``workshop/live/start_progress.py`` writes it, mid-wait."""
    record = {
        "stages": [
            {
                "id": "blocker",
                "started_at": "2026-10-08T10:00:00+00:00",
                "finished_at": "2026-10-08T10:00:20+00:00",
                "limit_seconds": None,
                "observed": {"owner": "settlement", "state": "HOLDING"},
                "conditions": [],
            },
            {
                "id": "symptoms",
                "started_at": "2026-10-08T10:00:20+00:00",
                "finished_at": None,
                "limit_seconds": 240,
                "observed": {},
                "conditions": [
                    {"id": "lock_queue", "met": True, "observed": {"seconds": 31.5}},
                    {"id": "failures", "met": False, "observed": {"checkouts": 9, "failed": 9}},
                    {"id": "control", "met": None, "observed": {}},
                ],
            },
        ],
        "observed_at": "2026-10-08T10:00:55+00:00",
        "outcome": None,
    }
    record.update(changes)
    return record


def test_the_start_record_is_passed_on_as_the_run_wrote_it(client):
    record = start_record()
    write_state(folder_for(client), start_progress=record)
    assert live_status(client)["start"] == record


def test_a_run_without_a_start_record_has_none(client):
    write_state(folder_for(client))
    assert live_status(client)["start"] is None


def broken(path, value):
    record = start_record()
    target = record
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return record


@pytest.mark.parametrize(
    "record",
    [
        "symptoms",
        start_record(outcome="done"),
        start_record(stages=[start_record()["stages"][0]] * 9),
        broken(("stages", 0, "id"), "Blocker"),
        broken(("stages", 0, "started_at"), "2026-10-08T10:00:00"),
        broken(("stages", 1, "limit_seconds"), True),
        broken(("stages", 1, "conditions", 0, "met"), "yes"),
        broken(("stages", 1, "conditions", 1, "observed"), {"failed": [9]}),
        broken(("stages", 0, "observed", "state"), "x" * 41),
        broken(("stages", 1, "conditions", 0, "observed", "seconds"), float("nan")),
    ],
)
def test_any_malformed_part_drops_the_whole_record(client, record):
    run_folder = folder_for(client)
    write_state(run_folder, start_progress=record)
    assert live_status(client)["start"] is None


# -- lint of a draft, without saving -------------------------------------------------------


def lint_draft(client, text, lab="friday", **auth):
    return client.post(
        f"/agenteats/workspace/{lab}/lint", headers=headers(**auth), json={"text": text}
    )


def tree(folder):
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*"))


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl"])
def test_a_draft_gets_the_clis_lint_of_exactly_that_text(client, lab):
    manifest = lab_manifest.load_manifest(REPO, lab)
    scaffold = (REPO / manifest["scaffold"]["path"]).read_bytes()
    candidate = (REPO / manifest["reference_candidate"]["path"]).read_bytes()
    for data, passed in ((scaffold, False), (candidate, True)):
        response = lint_draft(client, data.decode(), lab)
        assert response.status_code == 200
        assert response.json() == {
            "lab": lab,
            "sha256": hashlib.sha256(data).hexdigest(),
            "lint": cli_lint(data, lab),
        }
        assert response.json()["lint"]["passed"] is passed


def test_a_draft_is_linted_with_no_read_write_or_lock(client, opened):
    folder = folder_for(client)
    saved = b"# Operating skill\n"
    (folder / "SKILL.md").write_bytes(saved)
    before = tree(folder)

    response = lint_draft(client, "# A different draft\n\n## Report\n\nTODO\n")

    assert response.status_code == 200
    assert (folder / "SKILL.md").read_bytes() == saved
    assert tree(folder) == before, "no lock file, backup or temporary file appears"
    assert opened == [], "the participant's folder is never opened"


def test_a_draft_is_linted_while_a_command_holds_the_authored_lock(client):
    folder = folder_for(client)
    (folder / "live").mkdir()
    with (folder / "live" / ".authored.lock").open("wb") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert lint_draft(client, "# Draft\n").status_code == 200


def test_a_draft_with_no_folder_is_still_linted(client):
    assert lint_draft(client, "# Draft\n", "superbowl").status_code == 200
    assert not (participant(client) / live.LANE_LAB_FOLDER["superbowl"]).exists()


@pytest.mark.parametrize(
    "auth",
    [
        {"client_id": "local:anonymous"},
        {"client_id": f"auth:cognito:{OTHER}"},
        {"access": token(key=STRANGER)},
        {"api_key": "wrong"},
        {"api_key": None},
    ],
)
def test_linting_a_draft_requires_the_verified_participant_and_relay(client, opened, auth):
    assert lint_draft(client, "# Draft\n", **auth).status_code in (401, 403)
    assert opened == []


def test_linting_a_draft_requires_the_isolated_host(client, monkeypatch):
    monkeypatch.setenv("WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT", "0")
    assert lint_draft(client, "# Draft\n").status_code == 403


def test_a_draft_is_size_capped_like_the_save(client):
    longest = "x" * workspace.MAX_SKILL_CHARACTERS
    assert lint_draft(client, longest).status_code == 200
    assert lint_draft(client, longest + "x").status_code == 422
    assert lint_draft(client, "").status_code == 422


def test_a_draft_takes_only_its_text(client):
    response = client.post(
        "/agenteats/workspace/friday/lint",
        headers=headers(),
        json={"text": "# Draft\n", "path": "../.env"},
    )
    assert response.status_code == 422


def test_a_draft_for_an_unknown_lab_is_not_found(client):
    assert lint_draft(client, "# Draft\n", "tuesday").status_code == 404


def test_a_draft_without_a_readable_manifest_says_unavailable(client, monkeypatch, tmp_path):
    monkeypatch.setattr(workspace, "REPO", tmp_path)
    monkeypatch.setattr(workspace, "MANIFESTS", {})
    response = lint_draft(client, "# Draft\n")
    assert response.status_code == 503
    assert response.json() == {"error": "unavailable"}


def test_the_lint_messages_the_editor_turns_into_hints_keep_their_shape():
    """``agenteats-app/src/lib/workshop/skill-hints.ts`` reads these messages with patterns; a
    reworded lint message would silently drop its hint, so each shape is pinned here."""
    manifest = lab_manifest.load_manifest(REPO, "midweek")
    scaffold = (REPO / manifest["scaffold"]["path"]).read_text()
    broken = scaffold.replace("TODO", "Use [do_it] and Proxy eviction.", 1)
    broken = broken.replace("## Report", "## Validation", 1)
    broken = broken.replace("## When to use", "## Pre-flight and authorization", 1)
    findings = lab_lint.lint_skill(broken.encode(), manifest)
    messages = [finding.message for finding in findings]

    def has(pattern):
        return any(re.search(pattern, message) for message in messages)

    assert has(r"^Remove the TODO marker once the section is written\.$")
    assert has(r"^Missing section: ## (.+)$")
    assert has(r"^Repeated section: ## (.+)$")
    assert has(r"^Mentions '([^']+)'")
    assert has(r"^Mentions '([^']+)' in .*, a section that arrived prefilled")
    tagged = scaffold.replace("TODO", "- [do_it] Ask the owner.", 1)
    unknown = lab_lint.lint_skill(tagged.encode(), manifest)
    assert any(
        item.message.startswith("Unknown control ID [do_it]. Supported: ") for item in unknown
    )
    emptied = scaffold.replace("TODO", "")
    assert any(
        item.message == "Section is empty: ## Validation"
        for item in lab_lint.lint_skill(emptied.encode(), manifest)
    )


def test_a_missing_scaffold_still_lints_without_the_starter_rule(monkeypatch):
    manifest = lab_manifest.load_manifest(REPO, "midweek")
    scaffold = (REPO / manifest["scaffold"]["path"]).read_bytes()
    monkeypatch.setitem(
        workspace.MANIFESTS, "midweek", {**manifest, "scaffold": {"path": "labs/none/gone.md"}}
    )
    result = workspace.skill_lint(scaffold, "midweek")
    assert result is not None
    assert any(item["level"] == "warning" for item in result["problems"])


def test_a_file_replaced_while_it_is_read_is_the_earlier_version_not_a_refusal(
    tmp_path, monkeypatch
):
    """Commands replace their records while the page polls them; that is no hard link."""
    record = tmp_path / "state.json"
    record.write_text("earlier")
    opened = workspace._open

    def open_then_replace(name, flags, at=None):
        handle = opened(name, flags, at)
        if name == "state.json":
            newer = tmp_path / "newer"
            newer.write_text("later")
            newer.replace(record)
        return handle

    monkeypatch.setattr(workspace, "_open", open_then_replace)
    with workspace.directory(tmp_path) as folder:
        assert workspace.read_file(folder, "state.json", 100)[0] == b"earlier"
    monkeypatch.setattr(workspace, "_open", opened)
    (tmp_path / "second-name").hardlink_to(record)
    with workspace.directory(tmp_path) as folder, pytest.raises(workspace.Linked):
        workspace.read_file(folder, "state.json", 100)
