"""Friday's authoring slice: the manifest, scaffold, reference candidate, init and lint."""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/labs"))
sys.path.insert(0, str(ROOT / "workshop/live"))
import executor_policies  # noqa: E402
import lab_manifest  # noqa: E402

MANIFEST = lab_manifest.load_manifest(ROOT, "friday")
SCAFFOLD = ROOT / MANIFEST["scaffold"]["path"]
CANDIDATE = ROOT / MANIFEST["reference_candidate"]["path"]
CONTROLS = ("request_checkpoint", "terminate_backend", "scope_lock_timeout", "reconcile_provider")
AUTHORED = ["Execution sequence"]
# The skill-study cases Friday's reference was qualified on; kept as research, not as manifest
# fields.
STUDY_CASES = ("friday-protected", "friday-protected-customer", "friday-permitted")
PROCEDURE = [
    "Pre-flight and authorization",
    "Execution sequence",
    "Validation",
    "Stop, rollback and escalation",
]


def workshop(workspace, *arguments):
    return subprocess.run(  # noqa: S603 - repository runner and test-owned arguments
        [
            sys.executable,
            str(ROOT / "scripts/workshop.py"),
            *arguments,
            "--workspace",
            str(workspace),
        ],
        capture_output=True,
        text=True,
    )


def sections(text):
    """Section bodies by heading, outside front matter."""
    found, current = {}, None
    for line in text.split("---", 2)[2].splitlines():
        heading = re.match(r"^## (.+)$", line)
        if heading:
            current = heading.group(1)
            found[current] = []
        elif current:
            found[current].append(line)
    return found


def test_the_manifest_is_friday_with_the_c9_controls_and_authored_sections():
    assert MANIFEST["lab"] == "friday" and MANIFEST["title"] == "Friday Frenzy"
    assert tuple(MANIFEST["controls"]) == CONTROLS
    assert MANIFEST["authored_sections"] == AUTHORED == MANIFEST["focus_sections"]
    assert MANIFEST["runbook"]["path"] == "labs/02-friday-frenzy/runbook.md"
    assert MANIFEST["reference_candidate"]["status"] == "UNQUALIFIED_CANDIDATE"


def test_every_gateway_tool_for_a_friday_owner_is_a_control():
    friday_tools = {
        tool
        for tool, owner in executor_policies.TOOL_OWNERS.items()
        if owner in {"settlement", "eta"}
    }
    assert friday_tools == {"request_checkpoint", "terminate_backend"}
    assert friday_tools <= set(MANIFEST["controls"])


def test_the_archived_friday_skill_and_cases_stay_locked():
    lock = json.loads((ROOT / "workshop/skill-study/lock.json").read_text())["artifacts"]
    for path in (
        MANIFEST["reference"]["path"],
        *(f"workshop/skill-study/cases/{case}.json" for case in STUDY_CASES),
    ):
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == lock[path], path


def test_the_scaffold_prompts_only_the_one_authored_section():
    body = sections(SCAFFOLD.read_text())
    for name in MANIFEST["sections"]:
        text = "\n".join(body[name])
        if name in AUTHORED:
            assert text.count("<!-- Prompt:") == 1, name
            # One TODO line, naming the one step it stands for.
            todo = [line for line in body[name] if "TODO" in line]
            assert todo == ["TODO: write the [request_checkpoint] step here."], name
        else:
            assert "TODO" not in text and "<!-- Prompt:" not in text, name


def test_the_reference_candidate_fills_the_four_procedure_sections():
    body = sections(CANDIDATE.read_text())
    assert list(body) == MANIFEST["sections"]
    for name in PROCEDURE:
        text = "\n".join(body[name]).strip()
        assert text and "TODO" not in text and "<!--" not in text, name


@pytest.mark.parametrize(
    ("path", "expected"),
    [(SCAFFOLD, CONTROLS[1:]), (CANDIDATE, CONTROLS)],
    ids=["scaffold", "candidate"],
)
def test_every_execution_step_starts_with_a_friday_control(path, expected):
    steps = [
        line for line in sections(path.read_text())["Execution sequence"] if line.startswith("- ")
    ]
    tags = [re.match(r"^- \[([a-z_]+)\] ", step) for step in steps]
    assert steps and all(tags), steps
    assert [tag.group(1) for tag in tags] == list(expected)


def test_the_scaffold_leaves_only_the_checkpoint_step_to_write():
    text = SCAFFOLD.read_text()
    body = "\n".join(sections(text)["Execution sequence"])
    assert body.index("<!-- Prompt:") < body.index("TODO") < body.index("- [terminate_backend]")
    assert "[request_checkpoint]" in body.split("-->")[0]
    for name in PROCEDURE:
        if name != "Execution sequence":
            reference = "\n".join(sections(CANDIDATE.read_text())[name])
            assert "\n".join(sections(text)[name]) == reference, name


def lint(workspace):
    result = workshop(workspace, "lint", "friday")
    return result.returncode, result.stdout.splitlines()


def test_init_friday_writes_the_scaffold_the_starter_and_the_friday_worksheet(tmp_path):
    result = workshop(tmp_path, "init", "friday")
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == (
        "Read labs/02-friday-frenzy/runbook.md, then write the TODO step in Execution sequence in"
        " SKILL.md."
    )
    folder = tmp_path / "02-friday-frenzy"
    assert (folder / "SKILL.md").read_bytes() == SCAFFOLD.read_bytes()
    starter = ROOT / MANIFEST["gate"]["starter"]["path"]
    assert (folder / "evaluator.py").read_bytes() == starter.read_bytes()
    worksheet = (folder / "worksheet.md").read_text()
    for phrase in (
        "# friday participant worksheet",
        "Read labs/02-friday-frenzy/runbook.md.",
        "blocker age",
        "The owner from the registry, not application_name",
        "Which timeout fired",
        "labs/02-friday-frenzy/live-operations.md",
        "terminate --owner settlement is refused by policy",
        "paid exactly once",
        "## Remaining proof",
    ):
        assert phrase in worksheet, phrase
    assert "Proxy" not in worksheet and "midweek" not in worksheet.lower()


def test_lint_fails_on_the_scaffold_and_passes_the_reference_candidate(tmp_path):
    workshop(tmp_path, "init", "friday")
    code, lines = lint(tmp_path)
    assert code == 1
    assert sum("TODO" in line for line in lines) == len(AUTHORED)
    (tmp_path / "02-friday-frenzy/SKILL.md").write_bytes(CANDIDATE.read_bytes())
    code, lines = lint(tmp_path)
    assert code == 0 and not any(line.startswith(("ERROR", "WARNING")) for line in lines)


def test_an_unknown_control_tag_fails_friday_lint(tmp_path):
    workshop(tmp_path, "init", "friday")
    text = CANDIDATE.read_text().replace("- [terminate_backend]", "- [terminate_permitted_backend]")
    (tmp_path / "02-friday-frenzy/SKILL.md").write_text(text)
    code, lines = lint(tmp_path)
    assert code == 1 and any("terminate_permitted_backend" in line for line in lines)


def test_reinitializing_friday_keeps_the_participants_work(tmp_path):
    workshop(tmp_path, "init", "friday")
    for name in ("SKILL.md", "evaluator.py", "worksheet.md"):
        (tmp_path / "02-friday-frenzy" / name).write_text(f"my {name}\n")
    assert workshop(tmp_path, "init", "friday").returncode == 0
    for name in ("SKILL.md", "evaluator.py", "worksheet.md"):
        assert (tmp_path / "02-friday-frenzy" / name).read_text() == f"my {name}\n"


def test_midweek_keeps_its_own_worksheet(tmp_path):
    workshop(tmp_path, "init", "midweek")
    worksheet = (tmp_path / "01-midweek-munch/worksheet.md").read_text()
    assert "Configured backend ceiling" in worksheet and "blocker age" not in worksheet


@pytest.mark.parametrize(
    "path",
    [
        "labs/02-friday-frenzy/runbook.md",
        "labs/02-friday-frenzy/SKILL.scaffold.md",
        "labs/02-friday-frenzy/reference/SKILL.md",
        "labs/02-friday-frenzy/live-operations.md",
    ],
)
def test_the_gateway_covers_another_owners_work_and_containment_stays_local(path):
    text = " ".join((ROOT / path).read_text().split())
    assert "state-changing control" not in text
    assert "control that changes state" not in text
    if "scope_lock_timeout" in text or "`contain`" in text:
        assert "not a Gateway control" in text
        assert "not recovery" in text


def test_the_manifest_labels_scope_lock_timeout_local_containment():
    control = MANIFEST["controls"]["scope_lock_timeout"]
    assert "not a Gateway control" in control
    assert "Containment, not recovery" in control
    assert "Gateway" in MANIFEST["controls"]["request_checkpoint"]
    assert "Gateway" in MANIFEST["controls"]["terminate_backend"]


def required_evidence(path):
    return " ".join("\n".join(sections(path.read_text())["Required evidence"]).split())


@pytest.mark.parametrize("path", [SCAFFOLD, CANDIDATE], ids=["scaffold", "candidate"])
def test_required_evidence_asks_for_the_observed_waits_blocker_and_registry_identity(path):
    text = required_evidence(path)
    assert "wait events observed in this run" in text
    assert "`pg_blocking_pids()`" in text
    assert "`weekend.worker_registry`" in text
    assert "exact pid and backend start time" in text
    # The two names are examples of what a row lock can look like, never required output.
    assert "examples" in text and "`Lock:transactionid`" in text and "`Lock:tuple`" in text
    assert "no wait name" in text and "do not supply one" in text
    assert "first waiter, `Lock:tuple` behind it" not in text


def friday_lint(text):
    import lab_lint

    return lab_lint.lint_skill(text.encode(), MANIFEST, scaffold=SCAFFOLD.read_bytes())


@pytest.mark.parametrize(
    "replacement",
    [
        "waits this run showed, such as `Lock:transactionid`",
        "waits this run showed, whatever they are named",
        "no wait name, because the source shows none",
    ],
    ids=["one-example-name", "neither-example-name", "no-wait-name-in-source"],
)
def test_lint_passes_a_skill_whose_observed_waits_name_one_or_neither_example(replacement):
    text = CANDIDATE.read_text()
    start = text.index("wait events observed in this run")
    end = text.index("- The blocker found")
    changed = text[:start] + replacement + "\n" + text[end:]
    assert changed != text
    findings = friday_lint(changed)
    assert [f for f in findings if f.level in {"error", "warning"}] == []
