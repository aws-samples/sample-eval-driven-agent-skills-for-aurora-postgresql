"""Current participant commands and retained maintainer checks must execute real work.

The canonical guided week uses workshop.py; compatibility acceptance commands
live once in the maintenance reference and must still select meaningful tests.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import shlex
import subprocess
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
#: The folder ``init`` writes for each lab: the lab's folder name under ``labs/``.
FOLDER = {
    json.loads(path.read_text())["lab"]: path.parent.name
    for path in (REPO / "labs").glob("*/lab.json")
}
# Retained operator commands have one maintained source, separate from participant practice.
MAINTENANCE_DOC = REPO / "docs/storefront-mechanisms.md"
PARTICIPANT_DOC = REPO / "docs/workshop-exercises.md"


def _commands() -> list[tuple[str, str]]:
    found = list(_documented_pytest_commands(MAINTENANCE_DOC).items())
    assert found, f"no verification commands were found in {MAINTENANCE_DOC.name}; has it moved?"
    return found


def _documented_pytest_commands(path: pathlib.Path) -> dict[str, str]:
    bash_blocks = re.findall(r"```bash\n(.*?)\n```", path.read_text(), re.S)
    commands = [
        line.strip() for block in bash_blocks for line in block.splitlines() if "-m pytest" in line
    ]
    return {str(index): command for index, command in enumerate(commands, start=1)}


LOADER = REPO / "scripts/load-checkpoint.sh"
ROOT_README = REPO / "README.md"
WORKSHOP_SETUP = REPO / "docs/workshop-setup.md"
INSTALLER = REPO / "scripts/install.sh"
RUN_AGENTEATS = REPO / "scripts/run-agenteats.sh"
CI_WORKFLOW = REPO / ".github/workflows/ci.yml"


def test_current_participant_and_retained_operator_commands_have_distinct_sources():
    assert PARTICIPANT_DOC.is_file() and MAINTENANCE_DOC.is_file()
    assert len(_commands()) == 3
    assert not _documented_pytest_commands(PARTICIPANT_DOC)
    assert "scripts/workshop.py" in PARTICIPANT_DOC.read_text()


def test_the_successor_launcher_and_docs_name_the_current_local_routes():
    launcher = RUN_AGENTEATS.read_text()
    assert "AgentEats storefront: http://127.0.0.1:3000/" in launcher
    assert "AgentEats Incident Lab: http://127.0.0.1:3000/lab" in launcher
    assert "3000/agenteats" not in launcher

    for document in (ROOT_README, WORKSHOP_SETUP):
        text = document.read_text()
        assert "./scripts/run-agenteats.sh" in text
        assert "`http://127.0.0.1:3000/`" in text
        assert "`http://127.0.0.1:3000/lab`" in text
        assert "/agenteats" in text and "redirect" in text


def test_the_installer_reports_the_real_package_count_and_safe_mutation_default():
    installer = INSTALLER.read_text()
    assert "Installing the five workshop packages" in installer
    assert "mutations off by default" in installer
    assert "mutations on" not in installer


def test_the_readme_lists_every_gate_ci_runs():
    """One gate list, and it has to be the whole list.

    A block that omits a gate teaches a participant to declare done before CI agrees.
    Every command asserted here appears in `.github/workflows/ci.yml`.
    """
    readme = ROOT_README.read_text()
    workflow = CI_WORKFLOW.read_text()
    for command in (
        ".venv/bin/python -m pip check",
        ".venv/bin/python -m compileall -q agenteats backend evals mcp-server scenarios",
        "pre-commit run --all-files",
        "node --test scripts/workshop-release-contract.test.mjs",
        "bash agenteats-app/scripts/preflight-env-contract.test.sh",
        "cfn-lint templates/*.yaml",
        "python3 scripts/check-iam-policy.py",
        "npm run audit:prod",
        "NITRO_PRESET: node-server",
        "tests_live/test_pg18_psycopg.py",
    ):
        assert command in workflow, f"{command!r} is not a gate CI runs"
        # The workflow writes the hosted build's preset as a YAML env key; the README
        # writes it as the shell assignment a reader would type.
        expected = command.replace("NITRO_PRESET: ", "NITRO_PRESET=")
        assert expected in readme, f"the README's gate list omits {expected!r}"
    assert (
        "(cd agenteats-app && npm run typecheck && npm run lint && npm test "
        "&& npm run test:platform)"
    ) in readme


def _validation_block_commands(readme: str) -> list[str]:
    """Every atomic command the README's Validation block tells a participant to run.

    Shell scaffolding is not a gate, so the loop header, its `done` and the `cd` that
    only chooses a directory are dropped. What is left is one command per entry, with a
    leading environment assignment split off as its own entry so it can be matched
    against the YAML key the workflow writes it as.
    """
    block = re.search(r"## Validation\n.*?```bash\n(.*?)\n```", readme, re.S)
    assert block is not None, "the README has no fenced Validation block"
    commands: list[str] = []
    for raw in block.group(1).splitlines():
        line = raw.strip().strip("()")
        if not line or line.startswith(("#", "for ")) or line == "done":
            continue
        for segment in line.split(" && "):
            segment = segment.strip()
            if segment.startswith("cd "):
                continue
            exported = re.fullmatch(r"export ([A-Z][A-Z0-9_]*)=(\S+)", segment)
            if exported:
                commands.append(f"{exported.group(1)}: {exported.group(2)}")
                continue
            assignment = re.match(r"^([A-Z][A-Z0-9_]*)=(\S+)\s+(.*)$", segment)
            if assignment:
                commands.append(f"{assignment.group(1)}: {assignment.group(2)}")
                segment = assignment.group(3)
            commands.append(segment)
    return commands


def test_the_readme_invents_no_gate_ci_does_not_run():
    """The other direction: every command in the block has to exist in the workflow.

    The gate above reads the workflow and asks the README about it, so it catches a
    stale block and nothing else. A command a participant is told to run that CI never
    runs is the same defect pointing the other way, and only this notices it.
    """
    workflow = CI_WORKFLOW.read_text()
    commands = _validation_block_commands(ROOT_README.read_text())
    assert len(commands) >= 15, f"the Validation block parsed to only {len(commands)} commands"
    for command in commands:
        assert command in workflow, f"the README's gate list invents {command!r}"


def test_workshop_setup_points_at_the_readme_instead_of_a_second_gate_list():
    """Two transcriptions of one list drift, and the second one is always the stale one."""
    setup = WORKSHOP_SETUP.read_text()
    assert "README.md" in setup
    assert "npm run typecheck" not in setup, "setup keeps a second copy of the gate list"


def test_ci_python_job_materializes_the_repository_virtualenv_contract():
    python_job = CI_WORKFLOW.read_text().split("\n  lint:", maxsplit=1)[0]
    assert "python -m venv .venv" in python_job
    assert ".venv/bin/python -m pip install" in python_job
    assert ".venv/bin/python -m pip check" in python_job
    assert ".venv/bin/python scripts/run-tests.py" in python_job


def test_retained_operator_docs_and_checkpoint_loader_print_the_same_pytest_targets():
    """Two transcriptions of one command drift. This is what notices.

    Compared on the pytest target rather than character-for-character: the loader resolves an
    interpreter defensively while the docs give the repository-root participant command.
    """
    loader = LOADER.read_text()
    for task, command in _commands():
        target = re.sub(r"^.*?-m pytest\s+", "", command).replace(" -v", "").strip()
        target = target.rstrip(")").strip()
        assert target in loader, (
            f"task {task}: the participant docs run {target!r} but the loader script does not "
            "mention it, so a participant reading the docs and a participant running the loader "
            "are being verified differently"
        )


@pytest.mark.parametrize("task,command", _commands(), ids=lambda v: str(v)[:40])
def test_each_pytest_verification_command_selects_at_least_one_test(task, command):
    assert "$" not in command, f"task {task}: participant command must not require a shell variable"
    arguments = shlex.split(command)
    assert arguments[:3] == [".venv/bin/python", "-m", "pytest"], (
        f"task {task}: expected repository-root .venv/bin/python pytest command, got {arguments!r}"
    )
    assert any(
        argument.startswith("agenteats/acceptance/") and argument.endswith(".py")
        for argument in arguments
    ), f"task {task}: participant command must name its direct acceptance file, got {arguments!r}"
    assert "-v" in arguments, f"task {task}: expected verbose pytest output, got {arguments!r}"
    arguments[arguments.index("-v")] = "--collect-only"
    arguments.append("-q")
    completed = subprocess.run(  # noqa: S603 - arguments are parsed from a tracked repository file
        arguments,
        shell=False,
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    output = f"{completed.stdout}\n{completed.stderr}"
    collected = re.search(r"(\d+) tests? collected", output)
    assert completed.returncode == 0, output
    assert collected is not None and int(collected.group(1)) > 0, output


def published_commands(heading: str) -> list[str]:
    """The workshop.py commands in one section of the participant exercises."""
    text = PARTICIPANT_DOC.read_text()
    section = text.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]
    fenced = re.findall(r"```bash\n(.*?)\n```", section, re.S)
    return [
        line.strip()
        for block in fenced
        for line in block.splitlines()
        if line.strip().startswith(".venv/bin/python scripts/workshop.py ")
    ]


def test_published_midweek_commands_run_locally_without_model_calls(tmp_path):
    commands = published_commands("Six tasks in every lab")
    cli = ".venv/bin/python scripts/workshop.py"
    assert commands == [
        f"{cli} live midweek start",
        f"{cli} live midweek checkout",
        f"{cli} live midweek inject",
        f"{cli} live midweek checkout",
        f"{cli} init midweek",
        f"{cli} lint midweek",
        f"{cli} live midweek inspect",
        f"{cli} check midweek",
        f"{cli} submit midweek",
        f"{cli} live midweek finish",
    ]
    environment = {
        name: value for name, value in os.environ.items() if not name.startswith("WORKSHOP_LIVE_")
    }

    def run(command):
        args = shlex.split(command)
        args[0] = sys.executable
        return subprocess.run(  # noqa: S603 - parsed, constrained published command in isolated workspace
            [*args, "--workspace", str(tmp_path)],
            cwd=REPO,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    # The live lane needs the event's host; off it, each live command refuses before acting.
    for command in commands:
        if not command.startswith(f"{cli} live "):
            continue
        refused = run(command)
        assert refused.returncode == 2, command
        assert "STOP: live midweek is not enabled on this host." in refused.stderr, command
    # AgentCore comparisons run through the authenticated app. The offline commands must stay
    # runnable without model calls and retain the starter's failures.
    offline = [command for command in commands if not command.startswith(f"{cli} live ")]
    assert run(offline[0]).returncode == 0
    assert run(offline[1]).returncode == 1, "the scaffold must fail lint until it is written"
    assert run(offline[2]).returncode == 1, "unfinished recovery gate must fail practice"
    assert run(offline[3]).returncode == 1, "submit stops at the starter's failing practice check"
    folder = tmp_path / "01-midweek-munch"
    assert not list(folder.glob("freeze-*.json")) and not list(folder.glob("report-*.json"))
    receipts = [json.loads(p.read_text()) for p in folder.glob("result-*.json")]
    assert len(receipts) == 2 and not any(r["passed"] for r in receipts)
    live_folder = tmp_path / "01-midweek-munch" / "live"
    locks = {".command.lock", ".authored.lock"}
    written = sorted(p.name for p in live_folder.glob("*") if p.name not in locks)
    assert not written, f"a refused live command wrote a run: {written}"


@pytest.mark.parametrize("scenario", ["midweek", "friday", "superbowl"])
def test_published_participant_commands_execute_the_real_private_workspace_loop(tmp_path, scenario):
    text = PARTICIPANT_DOC.read_text()
    commands = published_commands("Recovery check practice in every lab")
    assert commands[:3] == [
        f".venv/bin/python scripts/workshop.py {action} midweek"
        for action in ("init", "inspect", "check")
    ]
    assert commands[3:] == [".venv/bin/python scripts/workshop.py submit midweek"]

    def run(command):
        args = shlex.split(command.replace("midweek", scenario))
        args[0] = sys.executable
        return subprocess.run(  # noqa: S603 - parsed, constrained published command in isolated workspace
            [*args, "--workspace", str(tmp_path)],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    for command in commands[:2]:
        result = run(command)
        assert result.returncode == 0, result.stderr
    assert run(commands[2]).returncode == 1, (
        "unfinished recovery check must fail a real positive case"
    )
    folder = tmp_path / FOLDER[scenario]
    worksheet = (folder / "worksheet.md").read_bytes()
    solution = ".venv/bin/python scripts/workshop.py solution midweek"
    assert solution in text
    assert run(solution).returncode == 0
    assert len(list(folder.glob("SKILL.before-solution-*.md"))) == 1
    assert (folder / "worksheet.md").read_bytes() == worksheet
    assert run(commands[2]).returncode == 0
    for command in commands[3:]:
        result = run(command)
        assert result.returncode == 0, result.stderr
    receipts = [json.loads(p.read_text()) for p in folder.glob("result-*.json")]
    assert len(receipts) == 4 and sum(r["passed"] for r in receipts) == 3
    assert all(r["outcomes"] and r["evidence_kind"] == "authored_practice" for r in receipts)
    assert all(
        r[key] is False
        for r in receipts
        for key in ("agent_invoked", "live_recovery", "skill_semantics_evaluated")
    )
