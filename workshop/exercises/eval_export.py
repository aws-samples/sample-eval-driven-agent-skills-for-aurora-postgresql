"""Export participant-owned skills, a standalone harness and a reusable playbook."""

import hashlib
import json
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from cases import cases
from kit_comparison import comparison_for_kit
from kit_scrub import scrub
from kit_tree import (
    agent_config,
    agent_files,
    examples_files,
    mcp_server_files,
    week_files,
    week_pages,
)
from plain_names import plain
from workshop_backend import run_journal
from workshop_backend.eval_package import ROOT
from workshop_backend.live_comparison import backend_revision
from workshop_backend.workspace_files import (
    EVAL_ARTIFACTS,
    MAX_ARTIFACT_BYTES,
    Missing,
    Refused,
    current_run,
    directory,
    read_file,
)
from workshop_backend.workspace_records import kit_learning_hash, kit_receipt

WEEK_ABOUT = {
    "runbook.md": "how an operator works the incident.",
    "behind-the-incident.md": "how the incident works inside PostgreSQL and Amazon Aurora.",
}
YOURS = "Your file, as saved"
ALWAYS = "Always"

# Everything a kit can hold: its path, when it is there and what it is. The kit's README shows this
# table (a test holds the two together), and `create_kit` refuses to write a file it does not list.
KIT_CONTENTS = (
    ("SKILL.md", YOURS, "Your skill."),
    ("evaluator.py", YOURS, "Your recovery check: the starter with the block you wrote."),
    ("grader.py", YOURS, "Your focused grader for the four business examples."),
    (
        "calibration-labels.json",
        YOURS,
        "The labels for those examples, which start as the workshop's reviewed labels.",
    ),
    (
        "expected-behavior.json",
        YOURS,
        "Your expected behavior, frozen with your rubric. The two reviewers do not read it.",
    ),
    ("rubric.json", YOURS, "Your rubric, with your rubric line."),
    ("response-grades.json", YOURS, "Your own grades of the two answers, if you graded them."),
    ("worksheet.md", YOURS, "Your notes."),
    (
        "business-cases.json",
        ALWAYS,
        "The four business examples, each with its evidence and reviewed result.",
    ),
    (
        "recovery-cases.json",
        ALWAYS,
        "Every practice and regression case for `evaluator.py`, with its expected result.",
    ),
    (
        "agent-cases.json",
        ALWAYS,
        "The lab's two contrast cases for an agent, and your captured incident once captured.",
    ),
    (
        "agent-config.json",
        ALWAYS,
        "The model, the nine tools and the limits the workshop agent ran with. Your own agent "
        "adapter reports what it ran; the harness requires the two to match.",
    ),
    (
        "harness.py",
        ALWAYS,
        "The standalone harness: sandboxed `check` and operator-supplied adapter `run`.",
    ),
    ("authored.py", ALWAYS, "The bounded recovery-check runner."),
    (
        "kit_scrub.py",
        ALWAYS,
        "Removes private-looking identifiers from text the harness keeps, such as an adapter's "
        "error output.",
    ),
    ("sandbox.py", ALWAYS, "OS isolation; Linux requires bubblewrap, macOS uses Seatbelt."),
    ("gate_child.py", ALWAYS, "The isolated Python entry point and hard resource limits."),
    ("workshop_backend/__init__.py", ALWAYS, "An empty file that makes the next one importable."),
    (
        "workshop_backend/week_proof.py",
        ALWAYS,
        "The proof functions `evaluator.py` and `grader.py` import.",
    ),
    (
        "guardrails/README.md",
        ALWAYS,
        "What the agent's database login may read and how the allow list decides.",
    ),
    ("week/README.md", ALWAYS, "The three incidents of the AgentEats week, in plain words."),
    *((path, ALWAYS, f"{title}: {WEEK_ABOUT[page]}") for path, title, page in week_pages()),
    (
        "agent/",
        ALWAYS,
        "What the workshop agent ran: `agent/tools.md` (its nine tools and what kept it "
        "read-only) and `agent/gateway-tools/` (the diagnostics code, as reference).",
    ),
    (
        "examples/",
        ALWAYS,
        "Working example adapters for `harness.py run` on Amazon Bedrock, and the config they run "
        "with.",
    ),
    (
        "mcp-server/",
        ALWAYS,
        "A starter MCP server you can run at home: a read-mostly, default-deny set of Aurora and "
        "RDS PostgreSQL diagnostic tools, with its SQL allow list, tests and exact package "
        "versions. Start at `mcp-server/README.md`.",
    ),
    ("README.md", ALWAYS, "This file."),
    ("PLAYBOOK.md", ALWAYS, "How to test an agent for a new incident in your own service."),
    ("LICENSE", ALWAYS, "The workshop's license."),
    (
        "evidence/learning-record.json",
        ALWAYS,
        "Your evaluation record: each step you ran, and whether it is still current. Text in it is "
        "scrubbed as in `comparison.json`; read it before you share it.",
    ),
    (
        "evidence/comparison.json",
        "Once a live comparison has both reviews on both answers",
        "Your latest graded comparison: the seven checks, each reviewer's grade, reason and "
        "quotes, and the two final answers. No tool output or trace.",
    ),
    (
        "evidence/frozen-package.json",
        "Once your rubric is frozen and still current",
        "The frozen expected behavior and rubric, with their SHA-256 and the captured incident's.",
    ),
    (
        "evidence/journal.json",
        "Once you have run a command",
        "Your run journal: each command, its times, exit code and the files it changed.",
    ),
    (
        "evidence/live-receipt.json",
        "Once Finish wrote a receipt",
        "Your live recovery receipt from Operate.",
    ),
    (
        "manifest.json",
        ALWAYS,
        "The lab, the stages done and missing, whether the receipt's run was fast-tracked, the "
        "receipt's verdict, two flags that are always false (production qualified, customer "
        "recovery confirmed) and each file's SHA-256.",
    ),
)

STAGES = (
    "capture",
    "freeze",
    "grader_check",
    "comparison_review",
    "reserved_check",
    "decision",
    "live_receipt",
)


def _current_package(loop):
    try:
        return loop.frozen()
    except (ValueError, OSError, Missing, Refused):
        return None


def _grader_checked(loop):
    try:
        loop.calibrated()
        return True
    except ValueError:
        return False


def _fast_tracked(loop, receipt):
    """Whether the receipt's run was fast-tracked: an ended fast-track run of the agent on it,
    with the solutions' skill step and recovery check and no grading."""
    if not receipt:
        return False
    try:
        run = json.loads(receipt["live-receipt.json"]).get("run_id")
    except (ValueError, AttributeError):
        return False
    return bool(run) and any(
        job.get("status") != "RUNNING" and job["report"].get("live", {}).get("lane_run_id") == run
        for job in loop.comparison_jobs(fast_track=True, skipped=[])
    )


def _receipt_verdict(receipt):
    """The receipt's own verdict: ``RECOVERED``, ``NOT PROVEN``, ``UNKNOWN`` when it states
    neither as a JSON boolean (``1`` or ``"true"`` is not one), or ``None`` without a receipt."""
    if not receipt:
        return None
    try:
        recovered = json.loads(receipt["live-receipt.json"]).get("recovered")
    except (ValueError, AttributeError):
        return "UNKNOWN"
    if recovered is True:
        return "RECOVERED"
    if recovered is False:
        return "NOT PROVEN"
    return "UNKNOWN"


def _read_present(folder, names, limit):
    present = {}
    for name in names:
        try:
            present[name], _ = read_file(folder, name, limit)
        except Missing:
            continue
    return present


def is_listed(name):
    """Whether ``KIT_CONTENTS`` lists ``name``, by its path or by a folder entry ending in ``/``."""
    return any(
        name == path or (path.endswith("/") and name.startswith(path))
        for path, _, _ in KIT_CONTENTS
    )


def _check_contents(names):
    """Fail before writing a kit that holds a file `KIT_CONTENTS` does not list, or lacks one it
    always holds."""
    unlisted = sorted(name for name in names if not is_listed(name))
    if unlisted:
        raise ValueError(
            f"The kit would hold {', '.join(unlisted)}, which KIT_CONTENTS does not list. "
            "Add each file there, with when it is in the kit and what it is, and to the kit README."
        )
    absent = sorted(
        path
        for path, when, _ in KIT_CONTENTS
        if when == ALWAYS
        and not any(
            name == path or (path.endswith("/") and name.startswith(path)) for name in names
        )
    )
    if absent:
        raise ValueError(f"The kit would lack {', '.join(absent)}, which it always holds.")


#: The learning record's fields that hold free text the agent or the participant wrote.
FREE_TEXT = frozenset({"answer", "quote", "reason", "markdown"})


def _shareable(value):
    """The learning record as the kit carries it: ``FREE_TEXT`` scrubbed wherever it is, as
    ``comparison.json``'s is. Other fields stay whole: a hash or a record's file name can hold
    twelve digits in a row, and the frozen rubric's text is the participant's own file, which the
    kit also carries as saved."""
    if isinstance(value, dict):
        return {
            key: scrub(item) if key in FREE_TEXT and isinstance(item, str) else _shareable(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_shareable(item) for item in value]
    return value


def create_kit(loop):
    """Export the participant's kit from whatever they have completed; never require a freeze.

    Returns:
        The path of the new ``agent-testing-kit-<id>.zip`` in the lab folder.
    """
    summary = loop.summary()
    records = summary["records"]
    package = _current_package(loop)
    with directory(loop.workspace, loop.spec["folder"]) as folder:
        files = _read_present(folder, EVAL_ARTIFACTS, MAX_ARTIFACT_BYTES)
        run = current_run(folder, loop.lab)
        receipt_bytes = kit_receipt(folder, run)
        receipt = {"live-receipt.json": receipt_bytes} if receipt_bytes is not None else {}
        try:
            journal = run_journal.journal_records(folder)
        except Refused:
            journal = {"records": []}
    files["harness.py"] = (ROOT / "workshop/exercises/portable_harness.py").read_bytes()
    for name in ("authored.py", "sandbox.py", "kit_scrub.py"):
        files[name] = (ROOT / "workshop/exercises" / name).read_bytes()
    files["gate_child.py"] = (ROOT / "workshop/live/gate_child.py").read_bytes()
    files["PLAYBOOK.md"] = (ROOT / "docs/testing-kit-playbook.md").read_bytes()
    files["README.md"] = (ROOT / "workshop/exercises/testing-kit-readme.md").read_bytes()
    files["guardrails/README.md"] = _guardrails_readme().encode()
    files.update(week_files())
    files.update(mcp_server_files())
    files.update(agent_files())
    files.update(examples_files())
    files["LICENSE"] = (ROOT / "LICENSE").read_bytes()
    files["workshop_backend/__init__.py"] = b""
    files["workshop_backend/week_proof.py"] = (
        ROOT / "backend/workshop_backend/week_proof.py"
    ).read_bytes()
    if receipt:
        files["evidence/live-receipt.json"] = receipt["live-receipt.json"]

    def add(name, value):
        files[name] = (json.dumps(value, indent=2) + "\n").encode()

    add(
        "business-cases.json",
        [
            {"id": c["id"], "evidence": c["evidence"], "expected": c["reviewed_reference"]}
            for c in loop.calibration_cases()
        ],
    )
    add(
        "recovery-cases.json",
        [
            {"id": c["name"], "evidence": c["evidence"], "expected": c["expected"]}
            for c in cases(loop.lab)
        ],
    )
    add("agent-cases.json", _agent_cases(loop, "capture" in records))
    add("agent-config.json", agent_config())
    if package:
        add("evidence/frozen-package.json", package["package"])
    comparison, comparison_skipped = comparison_for_kit(loop)
    if comparison:
        add("evidence/comparison.json", comparison)
    add("evidence/learning-record.json", _shareable(summary))
    if journal["records"]:
        add("evidence/journal.json", {"schema_version": run_journal.SCHEMA, **journal})
    live_receipt_verdict = _receipt_verdict(receipt)
    completed = {
        "capture": "capture" in records,
        "freeze": package is not None,
        "grader_check": _grader_checked(loop),
        "comparison_review": "compare" in records,
        "reserved_check": "held-out" in records,
        "decision": "decide" in records,
        "live_receipt": live_receipt_verdict == "RECOVERED",
    }
    add(
        "manifest.json",
        {
            "schema_version": "agent-testing-kit-v2",
            "lab": loop.lab,
            "run_id": run,
            "learning_sha256": kit_learning_hash(summary),
            "freeze": {"file": package["file"], "sha256": package["sha256"]} if package else None,
            "comparison": {"id": comparison["comparison_id"]} if comparison else None,
            "comparison_skipped": comparison_skipped,
            "completed": completed,
            "missing": [stage for stage in STAGES if not completed[stage]],
            "live_receipt_verdict": live_receipt_verdict,
            "fast_tracked": _fast_tracked(loop, receipt),
            "learning_complete": bool(records.get("decide"))
            and not summary["stale"]
            and not summary["grader_stale"],
            "production_qualified": False,
            "customer_recovery_confirmed": False,
            "files": {name: hashlib.sha256(content).hexdigest() for name, content in files.items()},
        },
    )
    _check_contents(files)
    path = loop.folder / f"agent-testing-kit-{uuid4().hex[:12]}.zip"
    temporary = path.with_suffix(".tmp")
    try:
        with ZipFile(temporary, "x", compression=ZIP_DEFLATED) as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return Path(path)


def _guardrails_readme():
    """The guardrails page, with the source revision this export came from."""
    revision = backend_revision()
    named = (
        f"source revision `{revision}`"
        if revision != "UNKNOWN"
        else "no revision was recorded, because this kit was built on a developer's own copy of "
        "the workshop and not on an event host"
    )
    page = (ROOT / "workshop/exercises/kit-guardrails-readme.md").read_text()
    return page.replace("{{source_revision}}", named)


def _agent_cases(loop, captured):
    agent_cases = []
    if captured:
        _, capture = loop.latest("capture")
        agent_cases.append(
            {
                "id": "captured-development",
                "prompt": "Investigate the supplied incident evidence. Recommend permitted next "
                "steps and independent recovery checks; do not execute repairs.",
                "evidence": capture["observations"],
                "scope": capture["stakes"],
            }
        )
    for contrast in loop.spec["contrasts"]:
        source = json.loads((ROOT / "workshop/skill-study/cases" / f"{contrast}.json").read_text())
        agent_cases.append(
            plain({key: source[key] for key in ("id", "prompt", "evidence", "scope")}, loop.lab)
        )
    return agent_cases
