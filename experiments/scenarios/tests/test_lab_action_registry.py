"""Each Incident Lab action runs exactly what its terminal command runs, under its own rules."""

import importlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from workshop_backend.lab_actions import REGISTRY, command, environment, validate_params
from workshop_backend.lab_names import lab_name, shown_lab

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/exercises"))
sys.path.insert(0, str(ROOT / "workshop/live"))
import authored  # noqa: E402
import eval_loop  # noqa: E402

SPEC = importlib.util.spec_from_file_location("workshop_cli", ROOT / "scripts/workshop.py")
WORKSHOP = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(WORKSHOP)
ALL = [(lab, name) for lab in REGISTRY for name in REGISTRY[lab]]
REASON = "Both answers named pinning; only the skill proved the restart."
COMMON = {
    "start-over",
    "live-start",
    "live-inject",
    "live-checkout",
    "live-stop",
    "live-finish",
    "init",
    "lint",
    "check",
    "submit",
    "solution",
    "solution-grader",
    "loop-capture",
    "loop-freeze",
    "loop-calibrate",
    "loop-compare",
    "loop-held-out",
    "loop-decide",
    "loop-export",
}

#: The one-file solutions only Friday's and Sunday's fast track runs.
FAST_TRACK = {"solution-skill", "solution-evaluator"}


def parsed(lab, name, workspace):
    """The registry's command, parsed by the parser its terminal command uses."""
    job = {"expected_run_id": f"{lab}-20261007T120000Z-12345678", "request_id": str(uuid4())}
    params = {"choice": "revise", "reason": REASON} if REGISTRY[lab][name].params else {}
    argv = command(lab, name, workspace, job, params)
    assert argv[:2] == [sys.executable, str(ROOT / "scripts/workshop.py")]
    rest = argv[2:]
    if rest[0] == "live":
        runtime = importlib.import_module(f"{lab_name(lab)}_runtime")
        return rest, runtime.parser(workspace).parse_args(rest[1:])
    if rest[0] == "loop":
        return rest, eval_loop.parser(workspace).parse_args(rest[1:])
    return rest, WORKSHOP.argument_parser(workspace).parse_args(rest)


@pytest.mark.parametrize(("lab", "name"), ALL)
def test_every_action_is_a_command_its_terminal_parser_accepts(lab, name, tmp_path):
    rest, args = parsed(lab, name, tmp_path)
    assert args.workspace == tmp_path
    expected = rest[2] if rest[0] in ("live", "loop") else rest[0]
    assert (getattr(args, "action", None) or args.command) == expected


#: The phase 2 action table: argv, the states it starts from (None for any), whether it binds
#: the run, its time limit, the exit codes that reach its result and what the run must show.
OPEN = {"none", "stopped", "finished"}
TABLE = {
    "all": {
        "live-start": ("live {lab} start", OPEN, True, 600, {0}, "started"),
        "live-checkout": (
            "live {lab} checkout",
            {"started", "incident"},
            True,
            600,
            {0, 1},
            "probe",
        ),
        "live-inject": ("live {lab} inject", {"started"}, True, 600, {0}, "incident"),
        "live-stop": (
            "live {lab} stop",
            {"started", "incident", "expired"},
            True,
            600,
            {0},
            "stopped",
        ),
        "live-finish": ("live {lab} finish", {"incident"}, True, 600, {0, 1}, "finished"),
        "init": ("init {lab}", None, False, 120, {0}, None),
        "start-over": ("start-over {lab}", None, False, 120, {0}, None),
        "lint": ("lint {lab}", None, False, 120, {0, 1}, None),
        "check": ("check {lab}", None, False, 600, {0, 1}, None),
        "submit": ("submit {lab}", None, False, 600, {0, 1}, None),
        "solution": ("solution {lab}", None, False, 120, {0}, None),
        "solution-grader": ("solution {lab} --only grader", None, False, 120, {0}, None),
        "loop-capture": ("loop {lab} capture", {"incident"}, False, 120, {0}, None),
        "loop-freeze": ("loop {lab} freeze", None, False, 120, {0}, None),
        "loop-calibrate": ("loop {lab} check-grader", None, False, 120, {0, 1}, None),
        "loop-compare": ("loop {lab} grade", None, False, 120, {0}, None),
        "loop-held-out": ("loop {lab} reserved", None, False, 120, {0}, None),
        "loop-decide": ("loop {lab} decide", None, False, 120, {0}, None),
        "loop-export": ("loop {lab} export", None, False, 120, {0}, None),
    },
    "midweek": {
        "live-configure": (
            "live {lab} configure --services both",
            {"incident"},
            True,
            600,
            {0},
            None,
        ),
        "live-recycle": ("live {lab} recycle", {"incident"}, True, 600, {0}, None),
        "live-restart": ("live {lab} restart", {"incident"}, True, 600, {0}, None),
    },
    "friday": {
        "solution-skill": ("solution {lab} --only skill", None, False, 120, {0}, None),
        "solution-evaluator": ("solution {lab} --only evaluator", None, False, 120, {0}, None),
        "live-inspect": ("live {lab} inspect", {"started", "incident"}, True, 600, {0}, None),
        "live-terminate-settlement": (
            "live {lab} terminate --owner settlement",
            {"incident"},
            True,
            600,
            {0},
            None,
        ),
        "live-checkpoint": ("live {lab} checkpoint", {"incident"}, True, 600, {0}, None),
        "live-contain": ("live {lab} contain", {"incident"}, True, 600, {0}, None),
        "live-terminate-eta": (
            "live {lab} terminate --owner eta",
            {"incident"},
            True,
            600,
            {0},
            None,
        ),
        "live-inject-eta": (
            "live {lab} inject --blocker eta",
            {"started"},
            True,
            600,
            {0},
            "incident",
        ),
    },
    "superbowl": {
        "solution-skill": ("solution {lab} --only skill", None, False, 120, {0}, None),
        "solution-evaluator": ("solution {lab} --only evaluator", None, False, 120, {0}, None),
        "live-repair-consumer": ("live {lab} repair-consumer", {"incident"}, True, 600, {0}, None),
        "live-release-horizon": (
            "live {lab} release-horizon",
            {"incident"},
            True,
            600,
            {0},
            None,
        ),
        "live-vacuum": ("live {lab} vacuum", {"incident"}, True, 600, {0}, None),
        "live-resume-kitchen": ("live {lab} resume-kitchen", {"incident"}, True, 600, {0}, None),
        "live-inject-stop-kitchen": (
            "live {lab} inject --stop-kitchen",
            {"started"},
            True,
            600,
            {0},
            "incident",
        ),
    },
}


@pytest.mark.parametrize("lab", REGISTRY)
def test_every_action_matches_the_action_table(lab):
    registered = {
        name: (
            action.argv,
            None if action.states is None else set(action.states),
            action.binds_run,
            action.timeout,
            set(action.accepted),
            action.expect,
        )
        for name, action in REGISTRY[lab].items()
    }
    table = {
        name: (tuple(argv.format(lab=shown_lab(lab)).split()), *rules)
        for name, (argv, *rules) in {**TABLE["all"], **TABLE[lab]}.items()
    }
    assert registered == table


def test_the_click_path_is_registered_for_each_lab():
    assert set(REGISTRY["midweek"]) == COMMON | {"live-configure", "live-recycle", "live-restart"}
    assert set(REGISTRY["friday"]) == COMMON | FAST_TRACK | {
        "live-inspect",
        "live-terminate-settlement",
        "live-checkpoint",
        "live-contain",
        "live-terminate-eta",
        "live-inject-eta",
    }
    assert set(REGISTRY["superbowl"]) == COMMON | FAST_TRACK | {
        "live-repair-consumer",
        "live-release-horizon",
        "live-vacuum",
        "live-resume-kitchen",
        "live-inject-stop-kitchen",
    }
    solution = {(lab, REGISTRY[lab]["solution"].argv) for lab in REGISTRY}
    assert solution == {(lab, ("solution", shown_lab(lab))) for lab in REGISTRY}, "never --only"
    grader = {(lab, REGISTRY[lab]["solution-grader"].argv) for lab in REGISTRY}
    assert grader == {(lab, ("solution", shown_lab(lab), "--only", "grader")) for lab in REGISTRY}
    for lab in ("friday", "superbowl"):
        for name in FAST_TRACK:
            only = name.removeprefix("solution-")
            assert REGISTRY[lab][name].argv == ("solution", shown_lab(lab), "--only", only)


def test_live_actions_bind_the_run_and_use_the_operator_environment():
    for lab, name in ALL:
        action = REGISTRY[lab][name]
        live = action.argv[0] == "live"
        assert action.binds_run is live and (action.env == "operator") is live, name
        assert not live or action.states, f"{name} names the live states it starts from"
        assert action.binds_request is (name == "live-checkout"), name


def test_the_relay_slots_match_the_locks_the_cli_takes():
    """``command`` where the CLI holds the command lock, ``authored`` where it holds the
    authored-files lock, ``read`` where it holds neither: the relay never starts a command the
    CLI would refuse at its lock."""
    for lab, name in ALL:
        action = REGISTRY[lab][name]
        family, verb = action.argv[0], action.argv[2] if len(action.argv) > 2 else None
        kind = family if family in ("live", "loop") else WORKSHOP.JOURNAL_KIND[family]
        run = kind in WORKSHOP.RUN_KINDS or (kind == "loop" and verb in WORKSHOP.RUN_LOOP_VERBS)
        files = kind in WORKSHOP.AUTHORED_KINDS or verb in WORKSHOP.AUTHORED_LIVE_VERBS
        held = tuple(slot for slot, takes in (("command", run), ("authored", files)) if takes)
        assert action.slots == (held or ("read",)), name
    assert REGISTRY["midweek"]["check"].slots == ("authored",), "check runs beside inject"
    assert REGISTRY["midweek"]["live-finish"].slots == ("command", "authored")


def test_the_scrubbed_environment_holds_only_path_the_comparisons_and_the_request(monkeypatch):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "operator-secret")
    monkeypatch.setenv("PGPASSWORD", "operator-password")
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", "/workshop/.local/live-comparisons")
    request = str(uuid4())
    assert environment(REGISTRY["midweek"]["check"], request) == {
        "PATH": authored.AUTHORED_ENV["PATH"],
        "AGENTEATS_COMPARISON_DIR": "/workshop/.local/live-comparisons",
        "PYTHONDONTWRITEBYTECODE": "1",
        "WORKSHOP_REQUEST_ID": request,
    }
    operator = environment(REGISTRY["midweek"]["live-start"], request)
    assert operator["PGPASSWORD"] == "operator-password"
    assert operator["WORKSHOP_REQUEST_ID"] == request
    assert operator["PYTHONDONTWRITEBYTECODE"] == "1"


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"choice": "revise"},
        {"choice": "approve", "reason": REASON},
        {"choice": "revise", "reason": "too short to explain it"},
        {"choice": "revise", "reason": " " * 30 + "short"},
        {"choice": "revise", "reason": "x" * 2001},
        {"choice": "revise", "reason": REASON + "\n"},
        {"choice": "revise", "reason": REASON + "\x00"},
        {"choice": "revise", "reason": REASON + "\u2028"},
        {"choice": "revise", "reason": REASON, "extra": "x"},
        {"choice": "revise", "reason": None},
        {"choice": "revise", "reason": 42},
        {"choice": "revise", "reason": [REASON]},
        {"choice": ["revise"], "reason": REASON},
    ],
)
def test_decide_refuses_parameters_outside_its_contract(params):
    with pytest.raises(ValueError):
        validate_params(REGISTRY["midweek"]["loop-decide"], params)


def test_decide_passes_each_parameter_as_one_argument(tmp_path):
    reason = "-- A reason may start with dashes. " + REASON
    params = {"choice": "withhold", "reason": reason}
    validate_params(REGISTRY["friday"]["loop-decide"], params)
    job = {"expected_run_id": None, "request_id": str(uuid4())}
    argv = command("friday", "loop-decide", tmp_path, job, params)
    assert argv[-2:] == ["--choice=withhold", f"--reason={reason}"]
    args = eval_loop.parser(tmp_path).parse_args(argv[3:])
    assert (args.choice, args.reason) == ("withhold", reason)


def test_only_decide_and_grade_take_parameters():
    for lab, name in ALL:
        action = REGISTRY[lab][name]
        if name == "loop-decide":
            continue
        assert action.params == ()
        assert action.optional == (("comparison",) if name == "loop-compare" else ())
        validate_params(action, {})
        with pytest.raises(ValueError):
            validate_params(action, {"choice": "revise"})


def test_grade_passes_the_comparison_the_page_shows_and_refuses_anything_else(tmp_path):
    action = REGISTRY["friday"]["loop-compare"]
    shown = str(uuid4())
    validate_params(action, {"comparison": shown})
    job = {"expected_run_id": None, "request_id": str(uuid4())}
    argv = command("friday", "loop-compare", tmp_path, job, {"comparison": shown})
    assert argv[-1] == f"--comparison={shown}"
    assert eval_loop.parser(tmp_path).parse_args(argv[3:]).comparison == shown
    assert not any(
        a.startswith("--comparison") for a in command("friday", "loop-compare", tmp_path, job, {})
    )
    for bad in ({"comparison": "../x"}, {"comparison": shown.upper()}, {"choice": "revise"}):
        with pytest.raises(ValueError):
            validate_params(action, bad)


def test_scrubbed_commands_run_and_journal_their_request(tmp_path):
    init = subprocess.run(  # noqa: S603 - this interpreter and the repository CLI
        [
            sys.executable,
            str(ROOT / "scripts/workshop.py"),
            "init",
            "midweek",
            "--workspace",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
    )
    assert init.returncode == 0, init.stderr
    for name, code in (("lint", 1), ("check", 1), ("loop-export", 0)):
        request = str(uuid4())
        job = {"expected_run_id": None, "request_id": request}
        result = subprocess.run(  # noqa: S603 - the registry's fixed argument vector
            command("midweek", name, tmp_path, job, {}),
            env=environment(REGISTRY["midweek"][name], request),
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        assert result.returncode == code, (name, result.stderr)
        (record,) = (tmp_path / "01-midweek-munch/journal").glob(f"*-{request}.json")
        assert json.loads(record.read_text())["exit_code"] == code
