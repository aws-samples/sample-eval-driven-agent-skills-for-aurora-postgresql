"""The run journal: what one command's record holds, written once, and shown only safely."""

import hashlib
import json
import sys
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from workshop_backend import run_journal as journal
from workshop_backend.workspace_files import Missing, Refused, directory

RUN = "friday-20261007T120000Z-12345678"
REQUEST = "0f8a3c1e-0000-4000-8000-000000000001"
NAME = f"20261007T120000000001Z-{REQUEST}.json"


def allow(decision="ALLOW", consumed=True, identifier="A" * 24):
    return {
        "tool": "request_checkpoint",
        "owner": "settlement",
        "authorization_id": identifier,
        "decision": decision,
        "consumed": consumed,
    }


def lab_folder(tmp_path):
    """A Friday lab folder whose current run is in the incident with one earlier decision."""
    folder = tmp_path / "02-friday-frenzy"
    (folder / "live" / RUN).mkdir(parents=True)
    (folder / "live/current.txt").write_text(RUN + "\n")
    state = {
        "run_id": RUN,
        "started_at": datetime.now(UTC).isoformat(),
        "pids": {"r42": {"pid": 1}},
        "incident_established": True,
        "authorizations": [allow()],
    }
    (folder / "live" / RUN / "state.json").write_text(json.dumps(state))
    return folder


def only(folder):
    (path,) = (folder / "journal").iterdir()
    return path.name, json.loads(path.read_text())


def sample(**fields):
    record = {
        "schema_version": journal.SCHEMA,
        "lab": "friday",
        "request_id": REQUEST,
        "argv": ["live", "friday", "inject", "--expected-run", RUN],
        "locked": True,
        "started_at": "2026-10-07T12:00:00.000001+00:00",
        "finished_at": "2026-10-07T12:02:00+00:00",
        "exit_code": 0,
        "outcome": "done",
        "stop": None,
        "policy_refusal": None,
        "summary": {"live": {"run_id": RUN, "state": "incident"}},
        "files": [{"path": f"live/{RUN}/state.json", "sha256": "a" * 64, "bytes": 120}],
        "files_omitted": 0,
        "policy": [],
        "run_id": RUN,
    }
    return {**record, **fields}


def test_a_record_lists_what_the_command_wrote_with_hashes(tmp_path):
    folder = lab_folder(tmp_path)
    (folder / "SKILL.md").write_text("unchanged\n")
    argv = ["check", "friday", "--workspace", str(tmp_path)]
    with journal.Entry(folder, "friday", argv, locked=True, snapshot=True, live=False) as entry:
        result = folder / "result-practice-0123456789ab.json"
        result.write_text(
            json.dumps({"passed": False, "outcomes": [{"passed": True}, {"passed": False}]})
        )
        (folder / "live" / RUN / "worker-r42.log").write_text("worker noise\n")
        (folder / "live" / ".state.json.0123.tmp").write_text("{}")
        entry.exit_code = 1
    name, record = only(folder)
    assert record["argv"] == ["check", "friday"]
    assert record["files"] == [
        {
            "path": result.name,
            "sha256": hashlib.sha256(result.read_bytes()).hexdigest(),
            "bytes": result.stat().st_size,
        }
    ]
    assert record["summary"] == {"practice": {"passed": False, "cases": 2, "passing": 1}}
    assert (record["exit_code"], record["outcome"], record["locked"]) == (1, "not_passed", True)
    assert record["policy"] == [] and record["run_id"] == RUN
    assert journal.public_record(name, record)["files"] == record["files"]


def test_only_the_policy_decisions_made_during_the_command_are_recorded(tmp_path, capsys):
    folder = lab_folder(tmp_path)
    path = folder / "live" / RUN / "state.json"
    denied = allow("DENIED", False, None) | {"tool": "terminate_backend"}
    argv = ["live", "friday", "terminate", "--owner", "settlement"]
    with journal.Entry(folder, "friday", argv, locked=True, snapshot=True, live=True) as entry:
        state = json.loads(path.read_text())
        state["authorizations"].append(denied)
        path.write_text(json.dumps(state))
        print("Refused by policy: DENIED: the payout job is protected work", flush=True)
        print("STOP: The owner did not act.", file=sys.stderr, flush=True)
        entry.exit_code = 2
    _, record = only(folder)
    assert record["policy"] == [denied]
    assert record["policy_refusal"] == "Refused by policy: DENIED: the payout job is protected work"
    assert record["stop"] == "The owner did not act."
    assert record["summary"]["live"] == {"run_id": RUN, "state": "incident"}
    assert [item["path"] for item in record["files"]] == [f"live/{RUN}/state.json"]
    assert "protected work" in capsys.readouterr().out, "the terminal still sees every line"


@pytest.mark.parametrize(
    "line",
    [
        "Refused by policy: DENIED: no policy applies",
        "Refused by the executor: DENIED: registered backend is not live",
        "Refused by the host: REPLAYED: the authorization was already used",
        "Gateway call failed: UNAVAILABLE: Gateway returned HTTP 503",
    ],
)
def test_a_refusal_from_any_layer_is_recorded_as_it_was_printed(tmp_path, line):
    folder = lab_folder(tmp_path)
    argv = ["live", "friday", "checkpoint"]
    with journal.Entry(folder, "friday", argv, locked=True, snapshot=True, live=True) as entry:
        print(line, flush=True)
        entry.exit_code = 2
    _, record = only(folder)
    assert record["policy_refusal"] == line


def test_a_read_only_command_records_no_files_and_reads_no_state(tmp_path):
    folder = lab_folder(tmp_path)
    argv = ["status", "friday"]
    with journal.Entry(folder, "friday", argv, locked=False, snapshot=False, live=False) as entry:
        (folder / "SKILL.md").write_text("written by another process meanwhile\n")
        entry.exit_code = 0
    _, record = only(folder)
    assert (record["files"], record["policy"], record["run_id"]) == ([], [], None)
    assert record["locked"] is False


def test_an_exception_is_recorded_and_still_raised(tmp_path):
    folder = lab_folder(tmp_path)
    argv = ["loop", "friday", "nonsense"]
    with pytest.raises(SystemExit):
        with journal.Entry(folder, "friday", argv, locked=True, snapshot=True, live=False):
            raise SystemExit(2)
    _, record = only(folder)
    assert (record["exit_code"], record["outcome"]) == (2, "refused")


def test_the_request_id_names_the_record_and_a_malformed_one_is_ignored(tmp_path, monkeypatch):
    folder = lab_folder(tmp_path)
    request = str(uuid4())
    for value in (request, "not-a-uuid"):
        monkeypatch.setenv(journal.REQUEST_VARIABLE, value)
        with journal.Entry(
            folder, "friday", ["lint", "friday"], locked=False, snapshot=False, live=False
        ):
            pass
    paths = sorted((folder / "journal").iterdir())
    named = [path for path in paths if path.name.endswith(f"-{request}.json")]
    assert len(named) == 1 and json.loads(named[0].read_text())["request_id"] == request
    assert [json.loads(p.read_text())["request_id"] for p in paths if p not in named] == [None]
    with directory(folder) as opened:
        assert journal.request_record(opened, request)["request_id"] == request
        assert journal.request_record(opened, str(uuid4())) is None


def test_records_are_created_once_and_never_rewritten(tmp_path):
    target = tmp_path / "journal"
    name = journal.write_record(target, sample())
    with pytest.raises(FileExistsError):
        journal.write_record(target, sample(exit_code=2, outcome="refused"))
    assert [path.name for path in target.iterdir()] == [name], "no temporary file is left"
    assert json.loads((target / name).read_text())["exit_code"] == 0


def test_a_journal_folder_that_is_a_link_is_refused(tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "journal").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(OSError, match="link"):
        journal.write_record(tmp_path / "journal", sample())
    assert list((tmp_path / "elsewhere").iterdir()) == []


@pytest.mark.parametrize(
    "text",
    [
        "connection to server at db.cluster-abc.us-east-1.rds.amazonaws.com failed",
        "could not open /workshop/.env",
        "password=hunter2 rejected",
        "x" * (journal.MAX_STOP + 1),
    ],
)
def test_unsafe_lines_are_withheld(text):
    shown = journal.public_record(NAME, sample(stop=text, policy_refusal=text))
    assert (shown["stop"], shown["policy_refusal"]) == (None, None)


@pytest.mark.parametrize(
    "text",
    [
        "connection to server at db.cluster-abc.us-east-1.rds.amazonaws.com failed",
        "could not open /workshop/.env",
        "password=hunter2 rejected",
    ],
)
def test_unsafe_arguments_are_withheld(text):
    shown = journal.public_record(NAME, sample(argv=["submit", "friday", f"--app-url={text}"]))
    assert shown["argv"] == ["submit", "friday", journal.WITHHELD]


@pytest.mark.parametrize(
    "change",
    [
        {"extra": True},
        {"schema_version": "run-journal-v0"},
        {"lab": "saturday"},
        {"exit_code": True},
        {"files": [{"path": 7, "sha256": None, "bytes": 1}]},
        {"files": [{"path": "a.md", "sha256": "xyz", "bytes": 1}]},
        {"files": [{"path": "a.md", "sha256": None, "bytes": -1}]},
        {"policy": [allow("allow; drop")]},
        {"summary": {"raw_output": "Traceback"}},
        {"summary": {"practice": {"passed": True, "cases": 2, "passing": 3}}},
        {"run_id": "midweek-20261007T120000Z-12345678"},
        {"request_id": "not-a-uuid"},
        {"started_at": "2026-10-07T12:00:00"},
    ],
)
def test_anything_the_writer_would_not_write_is_refused(change):
    with pytest.raises(ValueError):
        journal.public_record(NAME, sample(**change))


def test_the_listing_skips_unreadable_records_and_bounds_its_size(tmp_path):
    target = tmp_path / "journal"
    names = [
        journal.write_record(
            target, sample(request_id=None, started_at=f"2026-10-07T12:00:0{second}+00:00")
        )
        for second in range(3)
    ]
    (target / "20261007T130000000000Z-0123456789ab.json").write_text("{not json")
    with directory(tmp_path) as opened:
        listing = journal.journal_records(opened)
        assert [record["name"] for record in listing["records"]] == names
        assert (listing["unreadable"], listing["omitted"]) == (1, 0)
        newest = journal.journal_records(opened, count=2)
        assert [record["name"] for record in newest["records"]] == names[1:]
        assert newest["omitted"] == 1


def test_no_journal_yet_is_an_empty_listing(tmp_path):
    with directory(tmp_path) as opened:
        assert journal.journal_records(opened) == {"records": [], "unreadable": 0, "omitted": 0}


def test_two_records_for_one_request_are_refused(tmp_path):
    target = tmp_path / "journal"
    journal.write_record(target, sample())
    journal.write_record(target, sample(started_at="2026-10-07T12:00:05+00:00"))
    with directory(tmp_path) as opened, pytest.raises(Refused):
        journal.request_record(opened, REQUEST)


@pytest.mark.parametrize("path", ["report-10.0.0.1.json", "report-db.abc.example.internal.json"])
def test_a_path_or_report_name_the_free_text_rules_reject_is_withheld(path):
    files = [{"path": path, "sha256": None, "bytes": 1}]
    shown = journal.public_record(NAME, sample(files=files, summary={"report": path}))
    assert shown["files"][0]["path"] == journal.WITHHELD
    assert shown["summary"]["report"] == journal.WITHHELD


@pytest.mark.parametrize(
    "name",
    [
        "report-226516721720.json",
        "result-practice-625614944431.json",
        "freeze-104538291736.json",
        "eval-capture-998877665544.json",
    ],
)
def test_a_generated_name_whose_hex_id_is_all_digits_is_shown(name):
    """A 12-character hex id is all digits about once in 280 names, and the account-ID rule
    then withheld it: on the 15 October 2026 test event Sunday's Submit report was
    report-226516721720.json, so the app could not verify Submit's answer."""
    files = [{"path": name, "sha256": None, "bytes": 1}]
    summary = {"report": name} if name.startswith("report-") else {}
    shown = journal.public_record(NAME, sample(files=files, summary=summary))
    assert shown["files"][0]["path"] == name
    assert shown["summary"].get("report") == summary.get("report")


@pytest.mark.parametrize("name", ["notes-123456789012.json", "report-acct-123456789012.json"])
def test_an_account_id_in_any_other_name_is_still_withheld(name):
    files = [{"path": name, "sha256": None, "bytes": 1}]
    summary = {"report": name} if name.startswith("report-") else {}
    shown = journal.public_record(NAME, sample(files=files, summary=summary))
    assert shown["files"][0]["path"] == journal.WITHHELD
    assert shown["summary"].get("report") == (journal.WITHHELD if summary else None)


def test_a_nested_path_whose_segments_are_safe_is_shown():
    files = [
        {"path": "live/midweek-20261007T120000Z-ab12cd34/state.json", "sha256": None, "bytes": 1}
    ]
    shown = journal.public_record(NAME, sample(files=files))
    assert shown["files"][0]["path"] == "live/midweek-20261007T120000Z-ab12cd34/state.json"


def test_a_nested_path_with_one_unsafe_segment_is_withheld():
    files = [{"path": "live/10.0.0.1/state.json", "sha256": None, "bytes": 1}]
    shown = journal.public_record(NAME, sample(files=files))
    assert shown["files"][0]["path"] == journal.WITHHELD


def test_a_safe_path_and_report_name_are_shown_as_recorded():
    files = [{"path": "SKILL.md", "sha256": None, "bytes": 1}]
    shown = journal.public_record(NAME, sample(files=files, summary={"report": "report-ab.json"}))
    assert shown["files"][0]["path"] == "SKILL.md"
    assert shown["summary"]["report"] == "report-ab.json"


UNREADABLE_NAMES = [
    "SKILL copy.md",
    "notes (1).md",
    "SKILL.md~",
    "#SKILL.md#",
    "r\u00e9sum\u00e9.md",
    "a/b/c/d/e.md",
    "../.env",
    ".command.lock",
]


def test_a_file_name_the_reader_cannot_show_is_withheld_not_fatal():
    files = [{"path": name, "sha256": "b" * 64, "bytes": 3} for name in UNREADABLE_NAMES]
    files.append({"path": "SKILL.md", "sha256": None, "bytes": 1})
    shown = journal.public_record(NAME, sample(files=files))
    paths = [item["path"] for item in shown["files"]]
    assert paths == [journal.WITHHELD] * len(UNREADABLE_NAMES) + ["SKILL.md"]
    assert shown["files"][0]["sha256"] == "b" * 64


def test_a_record_listing_such_files_stays_in_the_listing(tmp_path):
    folder = lab_folder(tmp_path)
    files = [{"path": name, "sha256": None, "bytes": 1} for name in UNREADABLE_NAMES]
    journal.write_record(folder / "journal", sample(files=files))
    with directory(folder) as opened:
        listing = journal.journal_records(opened)
        assert listing["unreadable"] == 0
        assert len(listing["records"]) == 1
        assert journal.request_record(opened, REQUEST) is not None


FREEZE_REFUSAL = (
    "finish needs the recovery check you froze and passed regression with: evaluator.py "
    "(sha256 4d4fbf95) changed after the current freeze (sha256 cf3facef): the live recovery "
    "check was not the frozen, regression-tested one. Nothing was stopped: this run's workers "
    "keep running. Run workshop.py submit midweek; if it fails, fix evaluator.py (or run "
    "workshop.py solution midweek to apply the solution recovery check), then run submit "
    "again. Then run live midweek finish again."
)


def test_the_freeze_refusal_is_kept_whole(tmp_path):
    folder = lab_folder(tmp_path)
    assert len(FREEZE_REFUSAL) > journal.MAX_LINE
    with journal.Entry(
        folder, "friday", ["live", "friday", "finish"], locked=True, snapshot=True, live=False
    ):
        sys.stderr.write(f"{journal.STOP_PREFIX}{FREEZE_REFUSAL}\n")
    _, record = only(folder)
    assert record["stop"] == FREEZE_REFUSAL
    with directory(folder) as opened:
        assert journal.journal_records(opened)["records"][0]["stop"] == FREEZE_REFUSAL


def test_an_oversized_line_leaves_the_record_readable(tmp_path):
    folder = lab_folder(tmp_path)
    long_line = "x" * (journal.MAX_RECORD_BYTES * 2)
    with journal.Entry(
        folder, "friday", ["check", "friday"], locked=True, snapshot=True, live=False
    ) as entry:
        sys.stderr.write(f"{journal.STOP_PREFIX}{long_line}\n")
        sys.stdout.write(f"{journal.REFUSAL_PREFIXES[0]}{long_line}\n")
    name, record = only(folder)
    assert len(record["stop"]) <= journal.MAX_STOP
    assert len(record["policy_refusal"]) <= journal.MAX_STOP
    assert entry.unwritten is None
    with directory(folder) as opened:
        listing = journal.journal_records(opened)
        assert (len(listing["records"]), listing["unreadable"]) == (1, 0)
        assert journal.named_record(opened, name)["name"] == name


def test_a_record_that_fails_to_build_never_changes_the_commands_result(tmp_path, monkeypatch):
    folder = lab_folder(tmp_path)

    def broken(self):
        raise ValueError("cannot build the record")

    monkeypatch.setattr(journal.Entry, "record", broken)
    argv = ["check", "friday"]
    with journal.Entry(folder, "friday", argv, locked=True, snapshot=True, live=False) as entry:
        entry.exit_code = 1
    assert (entry.exit_code, entry.name) == (1, None)
    assert "cannot build the record" in entry.unwritten
    with pytest.raises(SystemExit) as raised:
        with journal.Entry(folder, "friday", argv, locked=True, snapshot=True, live=False):
            raise SystemExit(2)
    assert raised.value.code == 2


def test_a_named_record_is_projected(tmp_path):
    folder = lab_folder(tmp_path)
    name = journal.write_record(folder / "journal", sample())
    with directory(folder) as opened:
        assert journal.named_record(opened, name)["request_id"] == REQUEST


def test_a_named_record_that_is_absent_is_missing(tmp_path):
    folder = lab_folder(tmp_path)
    with directory(folder) as opened, pytest.raises(Missing):
        journal.named_record(opened, NAME)
    journal.write_record(folder / "journal", sample())
    with directory(folder) as opened, pytest.raises(Missing):
        journal.named_record(opened, "20261007T120000000009Z-" + REQUEST + ".json")


@pytest.mark.parametrize("damage", ["corrupt", "link", "journal-link", "wrong-shape"])
def test_a_named_record_that_is_not_ours_is_refused(tmp_path, damage):
    folder = lab_folder(tmp_path)
    name = journal.write_record(folder / "journal", sample())
    target = folder / "journal" / name
    if damage == "corrupt":
        target.write_text("{nope")
    elif damage == "wrong-shape":
        target.write_text(json.dumps({"extra": 1}))
    elif damage == "link":
        elsewhere = tmp_path / "elsewhere.json"
        elsewhere.write_text(target.read_text())
        target.unlink()
        target.symlink_to(elsewhere)
    else:
        (folder / "moved").mkdir()
        (folder / "journal").rename(folder / "moved" / "journal")
        (folder / "journal").symlink_to(folder / "moved" / "journal")
    with directory(folder) as opened, pytest.raises(Refused):
        journal.named_record(opened, name)


STOPPED_NOTE = (
    "Stopped your Friday run friday-20261007T110000Z-0a1b2c3d so this lab has the database to "
    "itself; your Friday work is kept."
)


def test_a_live_command_records_its_note_and_the_terminal_still_sees_it(tmp_path, capsys):
    folder = lab_folder(tmp_path)
    argv = ["live", "superbowl", "start"]
    with journal.Entry(folder, "friday", argv, locked=True, snapshot=True, live=True) as entry:
        print("Note: " + STOPPED_NOTE, flush=True)
        print("Live traffic started.", flush=True)
        entry.exit_code = 0
    name, record = only(folder)
    assert record["note"] == STOPPED_NOTE
    assert journal.public_record(name, record)["note"] == STOPPED_NOTE
    assert "Note: Stopped your Friday run" in capsys.readouterr().out


def test_a_command_with_no_note_records_none(tmp_path):
    folder = lab_folder(tmp_path)
    with journal.Entry(folder, "friday", ["live"], locked=True, snapshot=True, live=True) as entry:
        entry.exit_code = 0
    name, record = only(folder)
    assert record["note"] is None and journal.public_record(name, record)["note"] is None


def test_only_a_live_command_can_set_a_note(tmp_path):
    folder = lab_folder(tmp_path)
    argv = ["check", "friday"]
    with journal.Entry(folder, "friday", argv, locked=False, snapshot=True, live=False) as entry:
        print("Note: printed by the participant's own recovery check", flush=True)
        entry.exit_code = 0
    assert only(folder)[1]["note"] is None


def test_a_record_written_before_notes_existed_is_still_shown():
    legacy = sample()
    assert "note" not in legacy
    assert journal.public_record(NAME, legacy)["note"] is None


def test_an_unsafe_note_is_withheld():
    shown = journal.public_record(NAME, sample(note="password=hunter2 rejected"))
    assert shown["note"] is None


def test_a_record_with_an_unknown_key_is_still_refused():
    with pytest.raises(ValueError, match="not a run journal record"):
        journal.public_record(NAME, sample(extra=1))
