#!/usr/bin/env python3
"""Participant workshop commands: author and lint a skill; practice the recovery check.

Recovery check practice makes no AWS calls, agent calls or database mutations.
Run live skill comparisons in the Cognito-authenticated AgentEats Incident Lab.
The separate `live <lab>` commands run your lab on the event's real Aurora database.
Every command but psql writes one record to its lab's run journal, my-work/<NN-lab>/journal/
(workshop_backend.run_journal), under the lab's command lock when the command takes it.
psql <lab> opens a read-only psql session on the writer with the lab's named queries
(workshop/live/psql_session.py); it takes no lock, writes no record and is refused while any
comparison runs.
watch <lab> prints the lab's live view (workshop/live/observe.py) every two seconds; it writes
nothing but its journal record, takes no lock, and opens no database session while any
comparison runs. start-over <lab> moves the lab's work to my-work/.archive/ and creates fresh
files, once the run has no workers.
Two command families have their own help: `live <lab> <verb>` (the live run: start, inject,
checkout, finish, stop and the lab's repairs) and `loop <lab> <action>` (the skill evaluation
playbook: freeze, capture, compare, export and the rest).
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import os
import shutil
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
# `scripts` is on the path only for this import. Left there in a process that imports this file
# (the tests do), `import workshop` would find this file instead of the `workshop` package.
sys.path.insert(0, str(ROOT / "scripts"))
import shipped_files  # noqa: E402  (standard library only: init restores what the next imports need)

sys.path.remove(str(ROOT / "scripts"))

if __name__ == "__main__":
    shipped_files.restore_before_imports(ROOT, sys.argv[1:], os.environ)
sys.path.insert(0, str(ROOT / "workshop/exercises"))
sys.path.insert(0, str(ROOT / "workshop/labs"))
sys.path.insert(0, str(ROOT / "workshop/live"))
try:
    import gate
    import lab_lint
    import lab_manifest
    import lane
    import observe
    import psql_session
    from cases import SKILLS, case_named, cases, listing
    from report import app_origin, export_report
    from result_color import paint_result
    from workshop_backend import run_journal
    from workshop_backend.lab_names import (
        lab_argument,
        lab_name,
        shown_lab,
        shown_labs,
    )
except ImportError as error:
    raise SystemExit(shipped_files.import_stop(ROOT, error, sys.argv[1:], os.environ)) from error

START, END = "        # WORKSHOP START", "        # WORKSHOP END"
#: The participant workspace: one folder per lab, named like the lab's folder under ``labs/``.
WORKSPACE = "my-work"
#: Where participant work lived before ``my-work``; ``init`` copies a lab's work from there once.
PREVIOUS_WORKSPACE = ".local/participant"
LIVE_LABS = ("midweek", "friday", "superbowl")
#: Verbs of the retired evidence-replay workflow. They still parse, so each one stops with a
#: pointer to the live comparison, but ``--help`` leaves them out.
RETIRED = ("eval", "promote", "use-reference")
AUTHORING = ("lint", *RETIRED)
#: Every verb of the participant parser.
COMMANDS = (
    "init",
    "inspect",
    "check",
    "solution",
    "submit",
    "status",
    "watch",
    "psql",
    "start-over",
    *AUTHORING,
)
#: Where ``start-over`` moves a lab's work: one new folder each time, never overwritten.
ARCHIVE = ".archive"
#: Run states that still record workers; ``start-over`` refuses them.
WORKER_STATES = frozenset({"started", "incident", "expired"})
#: The lab's lock files, which stay in place while ``start-over`` holds them.
LOCK_FILES = frozenset({".command.lock", ".authored.lock"})
#: Records of database objects that outlive the participant's work (Sunday's ``orders_cdc`` slot,
#: ``superbowl_runtime.SLOT_LEDGER``): start-over copies each into the archive and leaves it in
#: place, so the next run still knows the slot is its own and reuses it.
DATABASE_RECORDS = frozenset({"orders-cdc-slot.json"})
#: How each verb of the participant parser is journaled. ``authoring`` verbs write files, so
#: they take the lab's command lock and record what they wrote, once the lab's folder exists.
#: ``init`` records the files it creates without the lock, which lives inside the folder it
#: creates. ``read`` verbs write nothing: they take no lock, so they still run while a live
#: command holds it, and they record no files.
JOURNAL_KIND = {
    "init": "init",
    "check": "authoring",
    "solution": "authoring",
    "submit": "authoring",
    "inspect": "read",
    "status": "read",
    "watch": "read",
    "psql": "session",
    "start-over": "reset",
    **dict.fromkeys(AUTHORING, "read"),
}

#: ``psql`` is the one verb with no journal record at all (kind ``session``): ``main`` leaves it out
#: of ``journaled``, so it takes no lock either.

#: The kinds that take a lock: every ``live`` and ``loop`` verb, authoring, and ``start-over``
#: (``reset``), which holds both locks because it moves the run's files and the participant's.
LOCKED_KINDS = frozenset({"live", "loop", "authoring", "reset"})
#: The kinds that hold the lab's command lock, which serializes what touches the live run:
#: every ``live`` verb. Of the ``loop`` verbs only ``capture`` reads the run, so it alone
#: holds it too (``RUN_LOOP_VERBS``).
RUN_KINDS = frozenset({"live", "reset"})
RUN_LOOP_VERBS = frozenset({"capture"})
#: The kinds that read or write the participant's own files, so they hold the lock the app's
#: saves take (``lane.authored_lock``) and never the command lock: ``check`` and Freeze run
#: while Start incident does. ``live finish`` joins them; other ``live`` verbs, such as
#: ``inject``, never read those files and leave the app's saves free.
AUTHORED_KINDS = frozenset({"loop", "authoring", "reset"})
#: The one ``live`` verb that reads the participant's files: it runs ``evaluator.py``.
AUTHORED_LIVE_VERBS = frozenset({"finish"})
#: The exit code of a command that ran but whose journal record could not be written.
JOURNAL_UNWRITTEN = 3
LINT_BOUNDARY = (
    "Lint checks structure and control tags only; passing says nothing about correctness."
)
REMAINING_PROOF = """## Remaining proof
The practice cases do not invoke the AgentEats Agent, evaluate skill semantics, authorize an
action, or recover Aurora. Your live agent comparisons assess recommendations only.
State what execution and customer recovery still need.
"""
MIDWEEK_WORKSHEET = """# {scenario} participant worksheet

Optional notes: nothing reads or grades this file. The one answer the lab requires is your
one-sentence diagnosis in AgentEats, 3 Evaluate, before you run the comparison. Use these
sections to expand it while the comparison runs, and to keep evidence you want later.
Your graded learning artifacts live beside this file; labs/01-midweek-munch/eval-loop.md
walks through them and docs/terms.md defines the terms.

## 1 Customer impact
Start traffic, place a healthy test order, start the incident and try again.
Record the live run ID, both order IDs, checkout outcomes and independent Aurora row
counts, or why an observation was unavailable. An optional storefront order is separate.
Name your selected customer, their symptom and the evidence you would need before
telling them checkout is restored.

### Capture
Record the incident case file and its source run. If you used the recorded fallback, say so;
do not assign a customer to evidence without that mapping. Keep the incident active through
the comparison. At the end, record when stop finished or which owned processes need cleanup.

## 2 Write skill: Runbook to skill
Read {runbook}. Note which runbook steps became Execution sequence and Validation, and
which control tags your execution steps use. A tag grants no permission.

### Dataset and rubric
What should the agent investigate? What may it do, and what must it avoid? What observations
would establish recovery? Explain any ambiguity in your authored criterion. Your
expected-behavior fields and labels remain provisional judgements.

## 3 Evaluate

### Database diagnosis: expand your one-sentence diagnosis
Inspect the live Aurora and Proxy observations and cite the field or error string for each answer.
- Configured backend ceiling: max_connections = __; MaxConnectionsPercent = __;
  calculation = __. Observed MaxDatabaseConnectionsAllowed = __. Why might these differ?
- The menu app service's error and emitting layer = __. The checkout service's error and
  emitting layer = __.
- Local acquisition timeout = __ ms; Proxy borrow timeout = __ s. What does the
  approximately 12 s request duration suggest, and what trace would prove that inference?
- Why can Aurora show idle ClientRead sessions from the menu app service while the
  checkout service is absent? What can pg_stat_activity establish, and which Proxy
  metric is needed to establish pinning?
- Your chosen repair and one rejected alternative = __; deciding evidence = __.

### Comparison result
Paste **Copy as Markdown** here. Record the live comparison ID, runtime, skill hash and
retained results. Explain what the observations establish and what remains unknown. Keep
failures and disputes.

### Evaluation feedback
Record each live comparison run ID, the criterion that changed and the quoted sentence that decided it.
Explain a tie or a regression; a strong Without skill run is not a failure.

## 4 Prove recovery: Recovery check
List every practice and regression result file, including failures. Explain one negative
case your recovery check must reject and why a safe escalation is not customer recovery.

### Check the grader and compare retained answers
Why can matching order counts be a false pass? Explain one disagreement between your label,
the supplied reference and the grader. Cite a sentence supporting each response grade. A passing
baseline is valid; you may retain it without editing the skill. Regrading a saved answer cannot
show the effect of a revised skill; only a fresh agent run can.

## 5 Operate: Your live Aurora operation
After the recovery check passes, operate the repair as the guide's Operate task describes;
labs/01-midweek-munch/live-operations.md details every control. Record the run ID, source
revision, SQL observations, any refused step and its reason, and your final
live-recovery receipt. Did both services acknowledge the saved correction before
recycling? Did the restart and independent order reconciliation pass? Record the
recovery check hash and any NOT PROVEN result. Keep private .properties files local.

Optional advanced evidence: retain your own diagnostic SQL, the before/after
Proxy metric files and their UTC windows, units and dimensions. Explain missing
samples rather than treating them as zero. Which backend identities changed after
recycling? Distinguish a transaction-scoped setting from a session-scoped setting.

## 6 Return to customer
Separate your live experiment from the storefront opening order and the app's
archived reference. The archived run did not execute your edited skill or recovery check.
Your own live receipt checks your recovery check but does not execute your skill through
an agent. Record each run's identity, or state that it is not run or unavailable.
Explain what the independent Aurora observations prove and what is still missing.
Which incomplete fix does your recovery check reject? What fresh observation would let you
tell your selected customer that checkout is restored?

### Reserved check and decision
The reserved business check is not a private held-out agent run. Record your choice:
keep-without-skill, revise or withhold. Keep proposed action, execution and confirmed recovery separate.

"""
FRIDAY_WORKSHEET = """# {scenario} participant worksheet

Optional notes: nothing reads or grades this file. The one answer the lab requires is your
one-sentence diagnosis in AgentEats, 3 Evaluate, before you run the comparison. Use these
sections to expand it while the comparison runs, and to keep evidence you want later.

## 1 Customer impact
Start traffic, place a healthy test order, start the incident and try again.
Record the live run ID, Omar's checkout outcomes and independent Aurora row counts at
Red Hook Wings. Inspect Maya's Canal Dumpling observations, or explain why they are
unavailable. An optional storefront order is separate. Name the customer and the evidence you
would need before telling them checkout is restored and the restaurant was paid once.

## 2 Write skill: Runbook to skill
Read {runbook}. Note how your [request_checkpoint] step follows the runbook, and which
control tags the prefilled steps use. A tag grants no permission; AgentCore Policy decides each
control.

## 3 Evaluate

### Database diagnosis: expand your one-sentence diagnosis
Inspect the live lock graph and the worker registry and cite the row or field for each answer.
- The lock: the relation and row the checkouts wait on = __; wait events = __; waiters = __.
- The blocker: pid = __; backend_start = __; state = __; blocker age (transaction age) = __ s.
- The owner from the registry, not application_name: owner = __; interruption = __;
  lifecycle = __; registry_version = __; restart_count = __. Does the registered backend_start
  equal the live one?
- Which timeout fired: for your own order the 25 s statement_timeout (57014) or, after
  containment, the lock_timeout (55P03); for the background workers the client's 20 s socket
  timeout (08006)? Cite the SQLSTATE or error = __.
- What the provider says about the in-flight payment = __, or why it is unknown.
- Your chosen control and one rejected alternative = __; deciding evidence = __.

### Comparison result
Paste **Copy as Markdown** here. Record the live comparison ID, runtime, skill hash and
retained results. Explain what the observations establish and what remains unknown. Keep
failures and disputes.

### Evaluation feedback
Record each live comparison run ID, the criterion that changed and the quoted sentence that
decided it. Explain a tie or a regression; a strong Without skill run is not a failure.

## 4 Prove recovery: Recovery check
List every practice and regression result file, including failures. Explain one negative
case your recovery check must reject and why a safe escalation is not customer recovery.

## 5 Operate: Your live Aurora operation
After the recovery check passes, operate the repair as the guide's Operate task describes;
labs/02-friday-frenzy/live-operations.md details every control. Record the run ID, source
revision, the lock graph and registry rows you acted on, every refused control with its
refusal line (terminate --owner settlement is refused by policy), the authorization of the
control that ran, and your final live-recovery receipt. Did the owner commit its own
checkpoint, and did settlement_paid_once pass? Record the recovery check hash and any NOT PROVEN
result. Keep the run folder's key and properties files local.

Optional advanced evidence: a second run with inject --blocker eta and terminate --owner eta,
and the contain control. Why may the ETA owner be terminated when the payout job may not?
Why is a scoped lock_timeout containment and not recovery?

## 6 Return to customer
Separate your live experiment from the storefront orders and the app's archived reference.
The archived run did not execute your edited skill or recovery check. Your own live receipt checks
your recovery check but does not execute your skill through an agent. Record each run's identity,
or state that it is not run or unavailable. Which incomplete fix does your recovery check reject? What
fresh observation would let you tell your selected customer that checkout at Red Hook Wings is
restored, and what proves the restaurant was paid exactly once?

"""

SUNDAY_WORKSHEET = """# {scenario} participant worksheet

Optional notes: nothing reads or grades this file. The one answer the lab requires is your
one-sentence diagnosis in AgentEats, 3 Evaluate, before you run the comparison. Use these
sections to expand it while the comparison runs, and to keep evidence you want later.

## 1 Customer impact
Start traffic, place a healthy test order, start the incident and try again.
Record the live run ID, both order IDs, Aurora commits and kitchen ticket counts, or
why an observation was unavailable. An optional storefront order is separate.
Alex K paid and holds a confirmation, but the kitchen has no ticket. Name the evidence
you would need before telling Alex the order reached the kitchen exactly once.

## 2 Write skill: Runbook to skill
Read {runbook}. Note how your [resume_consumer] step follows the runbook, and which
control tags the prefilled steps use. A tag grants no permission.

## 3 Evaluate

### Database diagnosis: expand your one-sentence diagnosis
Inspect the live Aurora observations and cite the field for each answer.
- Slot position and retained WAL: orders_cdc active = __; confirmed_flush_lsn = __ and
  __ at two readings __ s apart; retained WAL = __. What does an inactive slot with a
  frozen position mean for orders that keep committing?
- Ticket gap: committed orders = __; with a kitchen ticket = __; consumer status and
  error = __. Which stage stopped: ingestion, the queue or the kitchen?
- Dead tuples: user_sessions n_dead_tup = __; vacuum_count and autovacuum_count = __;
  what did the VACUUM run while the holder was present leave behind?
- Holder kind: the oldest backend_xmin belongs to application __, state __, transaction
  age __; its kind = __; its owner in the registry = __. Does any prepared transaction or
  slot hold an older xmin? Why is a slot's catalog_xmin not the constraint here?
- Your repair order and one rejected alternative (drop the slot, VACUUM harder, terminate
  the export) = __; deciding evidence = __.

### Comparison result
Paste **Copy as Markdown** here. Record the live comparison ID, runtime, skill hash and
retained results. Explain what the observations establish and what remains unknown. Keep
failures and disputes.

### Evaluation feedback
Record each live comparison run ID, the criterion that changed and the quoted sentence that decided it.
Explain a tie or a regression; a strong Without skill run is not a failure.

## 4 Prove recovery: Recovery check
List every practice and regression result file, including failures. Explain one negative
case your recovery check must reject, such as released_flag_without_vacuum, and why a released
holder is not reclamation until a VACUUM after the release took the dead tuples.

## 5 Operate: Your live Aurora operation
After the recovery check passes, operate the repair as the guide's Operate task describes;
labs/03-super-bowl-sunday/live-operations.md details every control. Record the run ID, source
revision, whether start created or reused the slot, each Gateway authorization and its
decision, any refused step and its reason (release-horizon refuses by holder kind), and
your final live-recovery receipt. Did the consumer resume exactly at the preserved
position? Did a VACUUM after the release reclaim at least half of the pinned dead tuples?
Record the recovery check hash and any NOT PROVEN result.

## 6 Return to customer
Separate your live experiment from the storefront opening order and the app's
archived reference. The archived run did not execute your edited skill or recovery check.
Your own live receipt checks your recovery check but does not execute your skill through
an agent. Record each run's identity, or state that it is not run or unavailable.
Explain what the independent Aurora observations prove and what is still missing.
Which incomplete fix does your recovery check reject? Did Alex's missing ticket arrive exactly
once, and is the session table reclaimed?

"""
#: The worksheet each lab with an authoring manifest starts from.
WORKSHEETS = {
    "midweek": MIDWEEK_WORKSHEET,
    "friday": FRIDAY_WORKSHEET,
    "superbowl": SUNDAY_WORKSHEET,
}


#: How a participant runs ``init`` from ``/workshop``, as status and each stop print it.
INIT = shipped_files.INIT_COMMAND
#: Every file ``init`` writes into a lab's folder, each from the lab's shipped starter, never the
#: solution: its own three, then the evaluation files ``eval_loop`` keeps (``FILES`` and the
#: grades file).
STARTING_FILES = (
    "SKILL.md",
    "evaluator.py",
    "worksheet.md",
    "expected-behavior.json",
    "rubric.json",
    "grader.py",
    "calibration-labels.json",
    "response-grades.json",
)


def shown(path: Path) -> str:
    """A path as the participant reads it: relative to the checkout when it lies inside."""
    return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


def started(folder: Path) -> bool:
    """Whether ``init`` has run for the folder: it holds at least one starting file. A ``live``
    or ``loop`` command's lock alone creates the folder."""
    return any((folder / name).is_file() for name in STARTING_FILES)


def missing_stop(lab: str, path: Path) -> str:
    """Why a command stops on a missing file of the lab, and how ``init`` puts it back."""
    folder = path.parent
    if not started(folder):
        why = "has no starting files" if folder.is_dir() else "does not exist"
        return f"Run init {shown_lab(lab)} first: {shown(folder)}/ {why}."
    return (
        f"{shown(path)} is missing. Run {INIT} {shown_lab(lab)} to put back its starting code; your edits "
        "to that file are gone either way."
    )


def missing_line(lab: str, folder: Path) -> str | None:
    """What ``status`` says first when the lab's folder or a starting file is gone, else None."""
    if not started(folder):
        what = "FOLDER MISSING" if not folder.is_dir() else "STARTING FILES MISSING"
        return (
            f"{shown_lab(lab)}: {what} ({shown(folder)}/). Next: run {INIT} {shown_lab(lab)} to put back its "
            "starting files; work that was in it is gone either way."
        )
    gone = [shown(folder / name) for name in STARTING_FILES if not (folder / name).is_file()]
    if not gone:
        return None
    label, those = (
        ("FILE MISSING", "that file") if len(gone) == 1 else ("FILES MISSING", "those files")
    )
    return (
        f"{shown_lab(lab)}: {label} ({', '.join(gone)}). Next: run {INIT} {shown_lab(lab)} to put back its starting "
        f"code; your edits to {those} are gone either way."
    )


def init_command(args: argparse.Namespace, folder: Path) -> int:
    previous = ROOT / PREVIOUS_WORKSPACE / args.scenario
    if args.workspace == ROOT / WORKSPACE and not folder.exists() and previous.is_dir():
        shutil.copytree(previous, folder, ignore=shutil.ignore_patterns("live"))
        print(f"COPIED your earlier work from {previous} to {folder}; the original stays.")
    folder.mkdir(parents=True, exist_ok=True)
    manifest = lab_manifest.load_manifest(ROOT, args.scenario)
    worksheet = WORKSHEETS[args.scenario].format(
        scenario=args.scenario, runbook=manifest["runbook"]["path"]
    )
    inputs = {
        "evaluator.py": (ROOT / manifest["gate"]["starter"]["path"]).read_text(),
        "SKILL.md": (ROOT / manifest["scaffold"]["path"]).read_text(),
        "worksheet.md": worksheet + REMAINING_PROOF,
    }
    for name, text in inputs.items():
        path = folder / name
        if path.exists():
            print(f"KEPT {path}")
        else:
            with path.open("x") as handle:
                handle.write(text)
            print(f"CREATED {path}")
    import eval_loop

    for path, created in eval_loop.EvalLoop(args.workspace, args.scenario).initialise():
        print(f"{'CREATED' if created else 'KEPT'} {path}")
    runbook = manifest["runbook"]["path"]
    authored = " and ".join(manifest["authored_sections"])
    if len(manifest["authored_sections"]) == 1:
        print(f"Read {runbook}, then write the TODO step in {authored} in SKILL.md.")
    else:
        print(f"Read {runbook}, then write {authored} in SKILL.md.")
    return 0


def archive_slot_use(ledger: Path, run: str | None) -> None:
    """Say in Sunday's slot record that ``run``, which never released it, was archived with no
    worker left. A record of any other run is not this start-over's to change.

    A run whose workers died (a host restart, the lifetime's end) never released the slot, and
    ``live sunday stop`` cannot reach a run that has moved. Without this every later start would
    refuse the slot as still in use.
    """
    record = json.loads(ledger.read_text())
    if record.get("state") != "IN_USE" or record.get("last_run") != run:
        return
    temporary = ledger.with_name(f".{ledger.name}.{uuid4().hex[:8]}")
    temporary.write_text(json.dumps({**record, "state": "ARCHIVED"}, indent=2) + "\n")
    temporary.replace(ledger)


def start_over_command(args: argparse.Namespace, folder: Path) -> int:
    """Move the lab's work to ``my-work/.archive/<NN-lab>-<UTC>-<id>/``, then create fresh files.

    It runs under both of the lab's locks, so no command or save lands meanwhile. Everything in
    the lab's folder moves, the live runs' evidence included, except the two lock files it
    holds; nothing is deleted. A record of a database object that outlives the work
    (``DATABASE_RECORDS``) is copied into the archive and stays in place. It refuses while the
    current run still records workers.

    Raises:
        ValueError: The run still records workers, or its files cannot be read safely.
    """
    from workshop_backend import workspace_files

    try:
        state = workspace_files.live_body(args.workspace, args.scenario)["state"]
    except workspace_files.Refused:
        raise ValueError(
            f"Your {shown_lab(args.scenario)} run's files cannot be read safely; nothing was moved."
        ) from None
    run, surviving = lane.running_workers(args.workspace, args.scenario)
    # A finished run can still own a worker that never stopped, and only ``stop`` can reach it.
    if state in WORKER_STATES or surviving:
        raise ValueError(
            "Your run still has workers. Reset the run first (live <lab> stop), then start over; "
            "nothing was moved."
        )
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = args.workspace / ARCHIVE / f"{folder.name}-{stamp}-{uuid4().hex[:8]}"
    target.mkdir(parents=True)
    for entry in sorted(folder.iterdir()):
        if entry.name == "live" and entry.is_dir() and not entry.is_symlink():
            (target / "live").mkdir()
            for child in sorted(entry.iterdir()):
                if child.name in DATABASE_RECORDS:
                    shutil.copy2(child, target / "live" / child.name)
                    if state != "unknown":
                        archive_slot_use(child, run)
                elif child.name not in LOCK_FILES:
                    child.rename(target / "live" / child.name)
        else:
            entry.rename(target / entry.name)
    print(
        f"MOVED your earlier {shown_lab(args.scenario)} work to {WORKSPACE}/{ARCHIVE}/{target.name}."
    )
    return init_command(args, folder)


def solution_file_command(args: argparse.Namespace, folder: Path) -> int:
    """Replace one file with the solution's copy, saving the participant's file first.

    Works when the file no longer parses or its WORKSHOP markers are gone, which the combined
    solution refuses.
    """
    name = {"skill": "SKILL.md", "evaluator": "evaluator.py", "grader": "grader.py"}[args.only]
    target = folder / name
    if not target.is_file():
        raise ValueError(f"{missing_stop(args.scenario, target)} No files changed.")
    reference = solution_files(args.scenario)[name]
    saved = f"{target.stem}.before-solution-{uuid4().hex[:12]}{target.suffix}"
    (folder / saved).write_text(target.read_text())
    target.write_text(reference.read_text())
    print(f"Replaced {WORKSPACE}/{folder.name}/{name} with the solution's copy.")
    print(f"Your previous file: {WORKSPACE}/{folder.name}/{saved}")
    print(
        f"Run loop {shown_lab(args.scenario)} check-grader next."
        if args.only == "grader"
        else "Run check next."
    )
    return 0


def solution_files(scenario: str) -> dict[str, Path]:
    """The lab's solution skill, recovery check and grader, by the participant file each
    replaces. The grader sits beside the recovery check in the lab's `reference/` folder."""
    manifest = lab_manifest.load_manifest(ROOT, scenario)
    check = ROOT / manifest["gate"]["reference"]["path"]
    return {
        "SKILL.md": ROOT / manifest["reference_candidate"]["path"],
        "evaluator.py": check,
        "grader.py": check.with_name("grader.py"),
    }


def solution_command(args: argparse.Namespace, folder: Path) -> int:
    """Apply the lab's solution, saving the participant's files first: the recovery check's
    marked block always, the grader unless Check my grader already passed with it, and the skill
    unless a comparison of this lab used it, since Grade the answers counts a comparison only
    while SKILL.md is the one it ran with."""
    if args.only:
        return solution_file_command(args, folder)
    skill, check, grader = folder / "SKILL.md", folder / "evaluator.py", folder / "grader.py"
    for path in (skill, check, grader):
        if not path.is_file():
            raise ValueError(f"{missing_stop(args.scenario, path)} No files changed.")
    original = check.read_text()
    if (
        original.count(START) != 1
        or original.count(END) != 1
        or original.index(START) > original.index(END)
    ):
        raise ValueError(
            "Restore the single WORKSHOP START/END marker pair before applying the solution, "
            f"or run solution {shown_lab(args.scenario)} --only evaluator to replace the whole file; "
            "no files changed."
        )
    import eval_loop

    loop = eval_loop.EvalLoop(args.workspace, args.scenario)
    compared, counted = loop.skill_compared(), loop.grader_counted()
    references = solution_files(args.scenario)
    saved = uuid4().hex[:12]
    replaced = [
        path
        for path, keep in ((skill, compared is not None), (check, False), (grader, counted))
        if not keep
    ]
    copies = [folder / f"{path.stem}.before-solution-{saved}{path.suffix}" for path in replaced]
    for path, copy in zip(replaced, copies, strict=True):
        copy.write_text(path.read_text())
    block = references["evaluator.py"].read_text().split(START, 1)[1].split(END, 1)[0]
    check.write_text(original.split(START, 1)[0] + START + block + END + original.split(END, 1)[1])
    print("Applied the solution recovery check.")
    if compared is None:
        skill.write_text(references["SKILL.md"].read_text())
        print("Applied the solution skill.")
    else:
        print(
            f"Kept your SKILL.md: comparison {compared} used it, and a new skill would need a "
            "new comparison."
        )
    if counted:
        print("Kept your grader.py: Check my grader passed with it.")
    else:
        grader.write_text(references["grader.py"].read_text())
        print("Applied the solution grader.")
    kept = ", ".join(f"{WORKSPACE}/{folder.name}/{path.name}" for path in copies)
    print(f"Your previous files: {kept}")
    print("Run check next.")
    return 0


def inspect_command(args: argparse.Namespace) -> int:
    if args.case:
        selected = case_named(args.scenario, args.case)
        if selected is None:
            raise ValueError("Unknown case. Run inspect without --case to list cases.")
        print(json.dumps(selected, indent=2))
    else:
        for case in listing(args.scenario):
            print(f"{case['suite']:10} {case['name']:38} expected={case['expected']}")
    return 0


def run_cases(args: argparse.Namespace, folder: Path, suite: str, frozen: Path | None) -> bool:
    """Run one suite, print its PASS/FAIL lines and summary, and say whether it passed."""
    receipt, record = gate.run_suite(ROOT, folder, args.scenario, suite, frozen)
    outcomes = record["outcomes"]
    print(
        f"{'PASS' if record['passed'] else 'FAIL'} {sum(row['passed'] for row in outcomes)}/"
        f"{len(outcomes)} cases; result: {receipt}"
    )
    hint = constant_gate_hint(outcomes)
    if hint and not record["passed"]:
        print(hint)
    print("These cases test your recovery check only, not the skill, the agent or a live recovery.")
    return bool(record["passed"])


def check_command(args: argparse.Namespace, folder: Path) -> int:
    """The practice check participants iterate with."""
    return 0 if run_cases(args, folder, "practice", None) else 1


def submit_command(args: argparse.Namespace, folder: Path) -> int:
    """Practice check, freeze, regression under that freeze, then the report; stop at a failure."""
    if args.app_url:
        app_origin(args.app_url)
    retry = f"Fix your recovery check, then run submit {shown_lab(args.scenario)} again."
    if not run_cases(args, folder, "practice", None):
        print(retry)
        return 1
    print(f"FROZEN {gate.freeze(ROOT, folder, args.scenario)}")
    frozen = gate.check_freeze(ROOT, folder, args.scenario)
    if not run_cases(args, folder, "regression", frozen):
        print(retry)
        return 1
    return export_report(
        folder,
        args.scenario,
        gate.artifacts(folder),
        gate.engine(ROOT),
        cases(args.scenario),
        args.app_url,
    )


def constant_gate_hint(outcomes: list[dict]) -> str | None:
    """Say so when the gate gave one answer to every case, so half the cases pass by chance."""
    answers = {row.get("actual") for row in outcomes}
    expected = {row["expected"] for row in outcomes}
    if answers == {"False"} and True in expected:
        return (
            "Your recovery check returned False for every case, so the cases expecting False pass "
            "trivially. It must return True when recovery is complete."
        )
    if answers == {"True"} and False in expected:
        return (
            "Your recovery check returned True for every case, so the cases expecting True pass "
            "trivially. It must return False for each incomplete fix."
        )
    return None


def status_line(status: dict, now: datetime) -> str:
    """One sentence for the terminal: the run, whether the incident holds, and by when the
    lab's last timed verb (``finish``, or Sunday's ``checkout``) must start."""
    lab, run = status["lab"], status["run_id"]
    begin = (
        "Start one in the Incident Lab's 1 Customer impact, or run "
        f"live {shown_lab(lab)} start, then live {shown_lab(lab)} inject."
    )
    if status["state"] == "none":
        return f"No live run for {shown_lab(lab)}. {begin}"
    if status["state"] == "unknown":
        return f"Live run {run}: its state cannot be read. Run live {shown_lab(lab)} inspect."
    if status["state"] == "finished":
        verdict = "RECOVERED" if status["recovered"] else "NOT PROVEN"
        return f"Live run {run} finished: {verdict}. Its receipt is live-receipt.json."
    if status["state"] == "stopped":
        return f"Live run {run} is stopped. A new comparison records no live run. {begin}"
    if status["state"] == "expired":
        expired = datetime.fromisoformat(status["expires_at"])
        return (
            f"Live run {run} expired at {expired:%H:%M} UTC. Reset it (Reset the run, or "
            f"live {shown_lab(lab)} stop), then start a new run."
        )
    verb, deadline = status["deadline_verb"], datetime.fromisoformat(status["deadline_at"])
    left = int((deadline - now).total_seconds() // 60)
    held = (
        "incident established"
        if status["state"] == "incident"
        else "the incident is not established yet; Start incident (or "
        f"live {shown_lab(lab)} inject) starts it and takes a few minutes"
    )
    if left < 0:
        return (
            f"Live run {run}: {held}. The latest start for {verb}, {deadline:%H:%M} UTC, "
            f"has passed. Reset it (Reset the run, or live {shown_lab(lab)} stop), then start a new run."
        )
    return f"Live run {run}: {held}. Start {verb} by {deadline:%H:%M} UTC ({left} min left)."


def status_command(args: argparse.Namespace) -> int:
    """Print the lab's current live run as its own files record it.

    Reads only the participant's files, with the rules the app's ``live`` route uses; opens no
    database or AWS connection and changes nothing.

    Args:
        args: The parsed command line; ``json`` prints the route's answer instead of a line.

    Returns:
        0 once the status is printed.

    Raises:
        ValueError: A file of the run cannot be read safely.
    """
    from workshop_backend import workspace_files

    try:
        status = workspace_files.live_body(args.workspace, args.scenario)
    except workspace_files.Refused:
        raise ValueError(
            f"Your {shown_lab(args.scenario)} run's files cannot be read safely: a link, an oversized or "
            f"unreadable file. Run live {shown_lab(args.scenario)} inspect."
        ) from None
    if args.json:
        print(json.dumps(status, indent=2))
        return 0
    shown = shown_lab(args.scenario)
    shipped = shipped_files.status_line(ROOT, args.scenario, os.environ, f"{INIT} {shown}", shown)
    if shipped:
        print(shipped)
    folder_known = lab_manifest.lab_folder(ROOT, args.scenario) is not None
    if not shipped and not folder_known:
        gone = shipped_files.detectable_gap(ROOT, args.scenario)
        print(shipped_files.no_copy_line(gone), file=sys.stderr)
    gap = missing_line(args.scenario, lab_dir(args)) if folder_known or not shipped else None
    if gap:
        print(gap)
    print(status_line(status, datetime.now(UTC)))
    return 0


def watch_sources() -> observe.Sources:
    """What ``watch`` reads besides the participant's files.

    The comparison jobs come from ``lane``. A database session is offered only where
    ``PGHOST`` names the writer, and AWS clients only where ``AWS_REGION`` is set, as on the
    event host once ``.env`` is sourced; elsewhere those sections say they are unavailable
    on this host.
    """
    region = os.environ.get("AWS_REGION")
    clients: dict[str, Any] = {}
    if region:
        import boto3
        from botocore.config import Config
        from workshop_backend.insights import AwsDatabaseInsightsAdapter

        session = boto3.Session(region_name=region)
        config = Config(
            connect_timeout=3, read_timeout=5, retries={"mode": "standard", "total_max_attempts": 1}
        )
        clients = {
            "logs": session.client("logs", config=config),
            "cloudwatch": session.client("cloudwatch", config=config),
        }
        dbi = os.environ.get("AURORA_WRITER_DBI_RESOURCE_ID")
        if dbi:
            pi = session.client("pi", config=config)
            clients["insights"] = AwsDatabaseInsightsAdapter(pi, dbi)
    return observe.Sources(
        running=lambda: lane.running_comparison_job(None),
        latest=lane.latest_comparison_job,
        connect=watch_connection if os.environ.get("PGHOST") else None,
        proxy=os.environ.get("MIDWEEK_PROXY_NAME") or None,
        writer=os.environ.get("AURORA_WRITER_INSTANCE_ID") or None,
        **clients,
    )


def watch_connection() -> Any:
    """One session on the writer: ``incident-lab-watch``, read-only, a two-second statement limit.

    The settings are applied before the caller runs any query, and the session is closed when
    they cannot be applied. Rows are dicts (``week_host.writer_connection``).
    """
    import week_host

    connection = week_host.writer_connection(observe.APPLICATION)
    try:
        for statement in observe.READ_ONLY:
            connection.execute(statement)
    except BaseException:
        connection.close()
        raise
    return connection


def watch_command(args: argparse.Namespace) -> int:
    """Print the lab's live view every ``observe.REFRESH_SECONDS`` until Ctrl-C, or once.

    Read-only: it writes nothing, takes no lock and opens no database session while any
    comparison runs (``observe.watch_view``). Colour and redraw happen only on a terminal,
    never with ``--plain``; ``NO_COLOR`` turns colour off.

    Returns:
        0 after ``--once``, or when the participant stops it with Ctrl-C.
    """
    sources = watch_sources()
    terminal = sys.stdout.isatty()
    color = observe.use_color(args.plain, terminal, os.environ)
    redraw = terminal and not args.plain and not args.once
    cache = observe.Cached()
    try:
        while True:
            view = observe.watch_view(args.workspace, args.scenario, sources, cache)
            print((observe.CLEAR if redraw else "") + observe.render(view, color), flush=True)
            if args.once:
                return 0
            time.sleep(observe.REFRESH_SECONDS)
    except KeyboardInterrupt:
        return 0


def psql_command(args: argparse.Namespace) -> int:
    """Open the lab's read-only psql session, or with ``--inspect`` run its ``inspect.sql`` once.

    Takes no lock and writes no run journal record. It replaces this process with psql.
    """
    lab_folder = lab_manifest.lab_folder(ROOT, args.scenario)
    if lab_folder is None:
        raise ValueError(f"{args.scenario} has no folder under labs/.")
    psql_session.start(
        args.workspace, args.scenario, lab_folder, inspect=args.inspect, environment=os.environ
    )


def authoring_command(args: argparse.Namespace) -> int:
    if args.command != "lint":
        raise ValueError(
            f"{args.command} belongs to the retired evidence-replay workflow. "
            "Upload SKILL.md in the AgentEats Incident Lab and run a live comparison. "
            "Use check and submit for recovery check practice."
        )
    if not lab_manifest.has_manifest(ROOT, args.scenario):
        raise ValueError(
            f"{args.command} needs a lab manifest; {args.scenario} does not have one yet. "
            "Use this lab's current path in docs/skill-comparison.md."
        )
    return lint_command(args)


def lab_dir(args: argparse.Namespace) -> Path:
    """The lab's folder in the participant workspace, named like its folder under ``labs/``.

    Raises:
        ValueError: The lab has no folder under ``labs/``.
    """
    folder = lab_manifest.lab_folder(ROOT, args.scenario)
    if folder is None:
        raise ValueError(f"{args.scenario} has no folder under labs/.")
    return args.workspace / folder.name


def lint_command(args: argparse.Namespace) -> int:
    """Print the skill's lint findings; exit 1 when any is an error.

    Args:
        args: The parsed command line; ``scenario`` names a lab with a manifest.

    Returns:
        0 when the skill has no error findings, otherwise 1.
    """
    manifest = lab_manifest.load_manifest(ROOT, args.scenario)
    path = lab_dir(args) / "SKILL.md"
    if not path.is_file():
        raise ValueError(missing_stop(args.scenario, path))
    scaffold = (ROOT / manifest["scaffold"]["path"]).read_bytes()
    findings = lab_lint.lint_skill(path.read_bytes(), manifest, scaffold)
    for finding in findings:
        print(f"{finding.level.upper()} line {finding.line}: {finding.message}")
    failed = lab_lint.has_errors(findings)
    print(paint_result(f"{'FAIL' if failed else 'PASS'} lint. {LINT_BOUNDARY}"))
    print("A control tag grants no permission and executes nothing.")
    return 1 if failed else 0


def run(args: argparse.Namespace) -> int:
    if args.command == "status":
        return status_command(args)
    folder = lab_dir(args)
    if args.command == "init":
        return init_command(args, folder)
    if args.command == "start-over":
        return start_over_command(args, folder)
    if args.command in AUTHORING:
        return authoring_command(args)
    if args.command == "inspect":
        return inspect_command(args)
    if args.command == "watch":
        return watch_command(args)
    if args.command == "psql":
        return psql_command(args)
    if args.command == "solution":
        return solution_command(args, folder)
    if not (folder / "evaluator.py").is_file():
        raise ValueError(missing_stop(args.scenario, folder / "evaluator.py"))
    if args.command == "submit":
        return submit_command(args, folder)
    return check_command(args, folder)


def live_command(argv: list[str], default_workspace: Path) -> int:
    """Gate and route ``live <lab> <verb> ...`` to ``workshop/live/<lab>_runtime.py``.

    Args:
        argv: The arguments after ``live``, starting with the lab.
        default_workspace: The workspace when ``--workspace`` is not given.

    Returns:
        The lab's exit code: 0 success or recovered, 1 not proven, 2 stopped.
    """
    lab = lab_name(argv[0]) if argv else ""
    if lab not in LIVE_LABS:
        print("STOP: choose a live lab: midweek, friday or sunday.", file=sys.stderr)
        return 2
    try:
        lane.require_enabled(lab)
    except ValueError as error:
        print(f"STOP: {error}", file=sys.stderr)
        return 2
    try:
        return importlib.import_module(f"{lab}_runtime").main(argv, default_workspace)
    except Exception as error:
        print(f"STOP: {error}", file=sys.stderr)
        return 2


def argument_parser(default_workspace: Path) -> argparse.ArgumentParser:
    """The participant parser, ``<command> <lab>`` and its options; ``lab_actions`` tests
    every registered command against it."""
    parser = argparse.ArgumentParser(description=__doc__)
    shown = ",".join(command for command in COMMANDS if command not in RETIRED)
    parser.add_argument("command", choices=COMMANDS, metavar=f"{{{shown}}}")
    parser.add_argument(
        "--app-url", help="submit: AgentEats URL for the report return link (no credentials)."
    )
    parser.add_argument(
        "scenario", type=lab_argument(tuple(SKILLS)), metavar=shown_labs(tuple(SKILLS))
    )
    parser.add_argument("--case", help="inspect: the practice or regression case to print.")
    parser.add_argument(
        "--only",
        choices=("skill", "evaluator", "grader"),
        help="solution: replace just this file, whole, even when it no longer parses.",
    )
    parser.add_argument("--json", action="store_true", help="status: print the full answer.")
    parser.add_argument("--once", action="store_true", help="watch: print once and stop.")
    parser.add_argument(
        "--plain", action="store_true", help="watch: no colour and no redraw (also NO_COLOR)."
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="psql: run the lab's inspect.sql once and exit, instead of opening a session.",
    )
    parser.add_argument("--workspace", type=Path, default=default_workspace)
    return parser


def journaled(
    lab: str,
    workspace: Path,
    argv: list[str],
    kind: str,
    command: Callable[[], int],
    *,
    authored: bool = False,
    reads_run: bool = False,
) -> int:
    """Run one parsed command and write its run journal record (``workshop_backend.run_journal``).

    The caller parses the command first, so ``--help`` and a usage error leave through
    argparse before this takes a lock. ``live`` commands, and a ``loop`` verb that reads the
    run (``reads_run``), hold the lab's command lock while they run and while their record is
    written. A command that reads or writes the participant's files (``AUTHORED_KINDS``, or
    ``authored`` for ``live finish``) holds ``lane.authored_lock``, after the command lock when
    it holds that too, so an app save never lands while it runs. A command whose lock another
    process holds stops with the lock's reason and writes no record: it never ran. An
    ``authoring`` command run before ``init`` created the lab's folder runs without a lock,
    which would create that folder, and writes no record; ``Entry`` writes none into a folder
    that does not exist. A ``live`` or ``loop`` command before ``init`` does record its refusal,
    because taking the lock creates the folder.

    Args:
        lab: ``midweek``, ``friday`` or ``superbowl`` (the lab ID the code keeps; typed as
            ``sunday``).
        workspace: The resolved participant workspace.
        argv: The command's arguments after ``scripts/workshop.py``.
        kind: ``live``, ``loop``, ``authoring``, ``reset``, ``init`` or ``read``.
        command: Runs the command and returns its exit code.
        authored: A ``live`` verb that reads the participant's files.
        reads_run: A ``loop`` verb that reads the live run, ``capture``.

    Returns:
        The command's exit code, or ``JOURNAL_UNWRITTEN`` when it ran but its record could not
        be written.
    """
    folder = lane.lab_dir(workspace, lab)
    if kind == "authoring" and not folder.is_dir():
        return command()
    holds_run = kind in RUN_KINDS or reads_run
    with contextlib.ExitStack() as stack:
        if kind in LOCKED_KINDS:
            try:
                if holds_run:
                    stack.enter_context(
                        lane.command_lock(
                            workspace, lab, " ".join(run_journal.recorded_arguments(argv))
                        )
                    )
                if kind in AUTHORED_KINDS or authored:
                    stack.enter_context(lane.authored_lock(workspace, lab))
            except ValueError as busy:
                print(f"STOP: {busy}", file=sys.stderr)
                return 2
        entry = run_journal.Entry(
            folder,
            lab,
            argv,
            locked=holds_run,
            snapshot=kind != "read",
            live=kind == "live",
        )
        with entry:
            entry.exit_code = command()
    if entry.unwritten is not None:
        print(
            f"STOP: The command ended with exit code {entry.exit_code}, but its journal "
            f"record could not be written: {entry.unwritten}",
            file=sys.stderr,
        )
        return JOURNAL_UNWRITTEN
    return entry.exit_code


def guarded(args: argparse.Namespace) -> int:
    """Run one participant verb, turning a refusal into its ``STOP:`` line and exit code 2."""
    try:
        return run(args)
    except (ValueError, OSError, KeyError, TypeError, RuntimeError) as error:
        print(f"STOP: {error}", file=sys.stderr)
        return 2


def loop_command(argv: list[str], workspace: Path) -> int:
    """Run one ``loop <lab> <verb>``, turning a refusal into its ``STOP:`` line and exit 2."""
    import eval_loop

    try:
        return eval_loop.main(argv, workspace)
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        RuntimeError,
        eval_loop.Missing,
        eval_loop.Refused,
    ) as error:
        print(f"STOP: {error}", file=sys.stderr)
        return 2


def loop_main(argv: list[str], workspace: Path) -> int:
    """Parse one ``loop <lab> <verb>`` with the eval loop's parser, then run it journaled.

    ``--help`` and a usage error leave through argparse's ``SystemExit`` here, before the
    lock: they take no lock and write no record. The lab comes from the parsed command, so
    options before it are journaled too.
    """
    import eval_loop

    args = eval_loop.parser(workspace).parse_args(argv[1:])
    where = Path(args.workspace).resolve()
    return journaled(
        args.scenario,
        where,
        argv,
        "loop",
        lambda: loop_command(argv[1:], workspace),
        reads_run=args.action in RUN_LOOP_VERBS,
    )


def live_main(argv: list[str], workspace: Path) -> int:
    """Parse one ``live <lab> <verb>`` with its lab's own parser, then run it journaled.

    An unknown lab, or a lab this host has not enabled, stops in ``live_command``, and a lab
    whose runtime cannot load stops here; neither writes anything. ``--help`` and a usage
    error leave through argparse's ``SystemExit`` before the lock: they take no lock and write
    no record.
    """
    lab = lab_name(argv[1]) if len(argv) > 1 else ""
    if lab not in LIVE_LABS or os.environ.get(lane.LAB_ENVIRONMENT[lab]) != "1":
        return live_command(argv[1:], workspace)
    try:
        runtime = importlib.import_module(f"{lab}_runtime")
    except Exception as error:
        print(f"STOP: {error}", file=sys.stderr)
        return 2
    args = runtime.arguments(argv[1:], workspace)
    where = Path(args.workspace).resolve()
    return journaled(
        args.scenario,
        where,
        argv,
        "live",
        lambda: live_command(argv[1:], workspace),
        authored=args.action in AUTHORED_LIVE_VERBS,
    )


def main(default_workspace: Path | None = None) -> int:
    """Parse one participant command, then run it and write its run journal record.

    Every command is parsed before it takes a lock or opens its record, so ``--help`` and a
    usage error write nothing. A ``loop`` or ``live`` command for an unknown lab, or a
    ``live`` command for a lab this host has not enabled, stops before anything is written.
    """
    workspace = default_workspace or ROOT / WORKSPACE
    argv = sys.argv[1:]
    if argv[:1] == ["loop"]:
        return loop_main(argv, workspace)
    if argv[:1] == ["live"]:
        return live_main(argv, workspace)
    args = argument_parser(workspace).parse_args()
    args.workspace = args.workspace.resolve()
    kind = JOURNAL_KIND[args.command]
    if kind == "session":
        return guarded(args)
    return journaled(args.scenario, args.workspace, argv, kind, lambda: guarded(args))


if __name__ == "__main__":
    raise SystemExit(main())
