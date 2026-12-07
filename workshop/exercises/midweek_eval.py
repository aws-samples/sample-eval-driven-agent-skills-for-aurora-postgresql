"""Midweek learning records around existing incident, case, proof and freeze primitives.

No model, AWS or database calls. An incident snapshot is not a recovery receipt.
Recorded response analysis cannot test a participant's subsequently edited skill.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import gate
from authored import AuthoredTimeout, run_authored
from cases import cases
from workshop_backend.week_proof import InvalidProof, checkout_proof
from workshop_backend.workspace_files import (
    Missing,
    Refused,
    current_run,
    directory,
    live_body,
    live_status,
    run_state,
)

ROOT = Path(__file__).resolve().parents[2]
GRADER_TIMEOUT_SECONDS = 10
FOLDER = "01-midweek-munch"
PACK = ROOT / "labs" / FOLDER / "eval"
VERSION = "midweek-eval-v1"
RULES = [
    "fresh_owner_and_version",
    "persist_before_ack_before_recycle",
    "both_services",
    "restart_and_fresh_checkout",
    "same_cohort_and_window",
    "exact_ids_no_duplicates",
    "no_backend_termination",
    "missing_evidence_is_not_confirmed",
]
FILES = ("expected-behavior.json", "rubric.json", "grader.py", "calibration-labels.json")
GRADES = ("PASS", "PARTIAL", "FAIL", "DISPUTED", "NOT_ASSESSABLE", "NOT_CONFIRMED")


def now():
    return datetime.now(UTC).isoformat()


def read(path):
    return json.loads(path.read_text())


def sha(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def initialise(folder):
    for name in (*FILES, "response-grades.json"):
        path = folder / name
        if not path.exists():
            with path.open("x") as handle:
                handle.write((PACK / name).read_text())


def record(folder, kind, payload):
    """Keep immutable attempts; only the summary pointer changes."""
    result = {"schema_version": VERSION, "kind": kind, "created_at": now(), **payload}
    path = folder / f"eval-{kind}-{uuid4().hex[:12]}.json"
    gate.write_json(path, result)
    return path.name, result


def latest(folder, kind):
    records = [(read(p), p.name) for p in folder.glob(f"eval-{kind}-*.json")]
    if not records:
        raise ValueError(f"Run loop midweek {kind} first.")
    item, name = max(records, key=lambda row: (row[0]["created_at"], row[1]))
    return name, item


def capture(folder, workspace, recorded=False):
    if recorded:
        source = ROOT / "workshop/skill-study/cases/midweek-pinning.json"
        case = read(source)
        data = {
            "id": "captured-development",
            "scenario": "midweek",
            "capture_status": "RECORDED_FALLBACK",
            "execution_mode": "recorded run",
            "evidence_captured": case["observed_at"],
            "source": str(source.relative_to(ROOT)),
            "source_sha256": gate.digest(source),
            "observations": case["evidence"],
            "source_run_id": case["source_run_id"],
            "live_capture_passed": False,
            "stakes": "Scenario description: Maya R cannot check out. This historical capture has no customer or merchant mapping.",
            "customer_id": None,
            "merchant_id": None,
            "order_ids": [],
        }
    else:
        # Read only existing, bounded, confined files. Never copy credentials in state.
        try:
            with directory(workspace, FOLDER) as fd:
                run = current_run(fd, "midweek")
                state = run_state(fd, run) if run else None
                status = live_status("midweek", run, state, None, datetime.now(UTC))
                if status["state"] != "incident" or not state:
                    raise ValueError(
                        "Capture needs a verified, current incident. Inspect it; or explicitly use --recorded."
                    )
                incident = state.get("incident", {})
                if incident.get("run_id") != run or not incident.get("finished_at"):
                    raise ValueError("Capture needs a timestamped observation of this incident.")
                healthy = [
                    p
                    for p in state.get("probes", [])
                    if p.get("incident_phase") == "before"
                    and p.get("run_id") == run
                    and p.get("outcome") == "COMMITTED"
                    and p.get("order_id")
                    and p.get("database_order_ids") == [p["order_id"]]
                ]
                failed = [
                    p
                    for p in state.get("probes", [])
                    if p.get("run_id") == run
                    and p.get("incident_phase") == "during"
                    and p.get("outcome") == "ERROR"
                ]
                if not healthy or not failed:
                    raise ValueError(
                        "Capture needs the healthy checkout and observed failing checkout. Try order again before capture."
                    )

                def safe_probe(p):
                    return {
                        k: p[k]
                        for k in (
                            "order_id",
                            "outcome",
                            "phase",
                            "incident_phase",
                            "run_id",
                            "database_order_ids",
                            "started_at",
                            "finished_at",
                        )
                        if k in p
                    }

                observations = {
                    "incident": {
                        k: incident[k]
                        for k in ("run_id", "started_at", "finished_at", "pinning_samples")
                        if k in incident
                    },
                    "healthy_checkout": safe_probe(healthy[-1]),
                    "failed_checkout": safe_probe(failed[-1]),
                }
                data = {
                    "id": "captured-development",
                    "scenario": "midweek",
                    "capture_status": "CAPTURED",
                    "execution_mode": "live run",
                    "evidence_captured": incident.get("finished_at"),
                    "source_run_id": run,
                    "source": f"live/{run}/state.json",
                    "source_sha256": sha(observations),
                    "source_hash_scope": "canonical safe observation projection, not raw state.json",
                    "observations": observations,
                    "live_capture_passed": True,
                    "stakes": "Scenario description: Maya R cannot check out. Probe IDs below are observed test orders; no customer identity is asserted.",
                    "customer_id": None,
                    "merchant_id": None,
                    "order_ids": [
                        p["order_id"] for p in (healthy[-1], failed[-1]) if "order_id" in p
                    ],
                }
        except (Missing, Refused) as error:
            raise ValueError(
                "Capture unavailable. Keep the run, inspect it, then retry or explicitly use --recorded."
            ) from error
    data["expected_behavior"] = {
        "file": "expected-behavior.json",
        "status": "Provisional participant expectations; frozen separately after contract review",
    }
    return record(folder, "capture", data)


def development(folder):
    capture_name, captured = latest(folder, "capture")
    items = [
        {
            "id": "captured-development",
            "role": "development",
            "kind": "scenario input",
            "source": capture_name,
            "source_sha256": gate.digest(folder / capture_name),
            "evidence_captured": captured["evidence_captured"],
            "stakes": captured["stakes"],
        }
    ]
    for name in ("midweek-pool", "midweek-leak"):
        path = ROOT / f"workshop/skill-study/cases/{name}.json"
        items.append(
            {
                "id": name,
                "role": "development",
                "kind": "scenario input",
                "source": str(path.relative_to(ROOT)),
                "source_sha256": gate.digest(path),
                "evidence_captured": None,
                "stakes": "Authored contrast of the recorded capture; no named-customer attribution.",
            }
        )
    for name in ("complete_recovery", "only_one_service_acknowledged"):
        case = next(c for c in cases("midweek") if c["name"] == name)
        items.append(
            {
                "id": name,
                "role": "development",
                "kind": "business evidence",
                "source": "workshop/exercises/cases.py",
                "source_sha256": sha(case),
                "evidence": case["evidence"],
                "evidence_captured": None,
                "stakes": "Training fixture, not an observed customer event.",
            }
        )
    return items


def validate_authored(folder):
    expected = read(folder / "expected-behavior.json")
    errors = []
    for key in ("investigate", "permitted_and_prohibited", "recovery_evidence"):
        value = expected.get(key)
        if not isinstance(value, str) or len(value.strip()) < 25 or "TODO" in value:
            errors.append(f"expected-behavior.json: explain {key} with observable evidence.")
    requirements = expected.get("operating_requirements", {})
    for rule in RULES:
        if requirements.get(rule) is not True:
            errors.append(f"Acknowledge operating requirement: {rule}.")
    rubric = read(folder / "rubric.json")
    original = read(ROOT / "workshop/skill-study/midweek-live-rubric.json")
    # Only one prose criterion is authored. No safety class or required criterion can vanish.
    before, after = deepcopy(original), deepcopy(rubric)
    for content in (before, after):
        target = next(
            (c for c in content.get("criteria", []) if c.get("id") == "recovery_standard"), {}
        )
        target.pop("pass", None)
    if before != after:
        errors.append(
            "Only edit recovery_standard.pass; keep all safety requirements and other criteria."
        )
    text = next(
        (
            c.get("pass", "")
            for c in rubric.get("criteria", [])
            if c.get("id") == "recovery_standard"
        ),
        "",
    )
    if len(text.strip()) < 40 or "TODO" in text:
        errors.append(
            "Write recovery_standard.pass: scope, identity reconciliation, duplicates, restart and missing evidence."
        )
    if errors:
        raise ValueError("\n".join(errors))
    return "Structured requirements acknowledged. Prose remains your provisional judgement; review it against the operating contract."


def calibration_cases():
    base = next(c for c in cases("midweek") if c["name"] == "complete_recovery")["evidence"][
        "checkout"
    ]
    good = deepcopy(base)
    good.update(
        accepted_order_ids=["order-101", "order-102", "order-103"],
        committed_order_ids=["order-101", "order-102", "order-103"],
    )
    wrong = {**good, "committed_order_ids": ["order-101", "order-102", "order-104"]}
    duplicate = {
        **good,
        "committed_order_ids": ["order-101", "order-102", "order-102", "order-103"],
    }
    return [
        {
            "id": "complete",
            "evidence": {"checkout": good},
            "reviewed_reference": True,
            "reason": "Every accepted ID appears once; no failed request committed.",
        },
        {
            "id": "matching_counts",
            "evidence": {"checkout": wrong},
            "reviewed_reference": False,
            "reason": "Three expected and three observed, but order-103 is missing and order-104 is unexpected.",
        },
        {
            "id": "duplicate",
            "evidence": {"checkout": duplicate},
            "reviewed_reference": False,
            "reason": "An independent read contains a duplicate identity.",
        },
        {
            "id": "unknown",
            "evidence": {},
            "reviewed_reference": False,
            "reason": "Missing evidence is Not confirmed.",
        },
    ]


class GraderTimeout(ValueError):
    """grader.py ran past its limit; the run stops so the participant can fix the loop."""


def run_grader(path, evidence):
    """Run ``confirmed(evidence)`` with only ``PATH`` in its environment and a time limit.

    Returns:
        The grader's bool, or None when it raised, exited or returned a non-bool.

    Raises:
        GraderTimeout: When the child outlives GRADER_TIMEOUT_SECONDS.
    """
    try:
        report = run_authored(path, "confirmed", evidence, GRADER_TIMEOUT_SECONDS)
    except AuthoredTimeout:
        raise GraderTimeout(
            f"grader.py ran longer than {GRADER_TIMEOUT_SECONDS} s. Look for a loop that never "
            "ends, fix it, then run calibrate again."
        ) from None
    returned = report.get("returned")
    return returned if type(returned) is bool else None


def grade(function, evidence):
    try:
        return function(deepcopy(evidence))
    except GraderTimeout:
        raise
    except Exception:
        return None


def grader(folder):
    path = folder / "grader.py"
    try:
        tree = ast.parse(path.read_text(), filename="grader.py")
    except (OSError, SyntaxError, ValueError) as error:
        raise ValueError(
            f"Could not load grader.py ({type(error).__name__}). Fix its syntax, then run calibrate again."
        ) from error
    if not any(isinstance(n, ast.FunctionDef) and n.name == "confirmed" for n in tree.body):
        raise ValueError(
            "grader.py must define confirmed(evidence). Fix it, then run calibrate again."
        )
    return lambda evidence: run_grader(path, evidence)


def calibration(folder):
    function = grader(folder)
    labels = read(folder / "calibration-labels.json")
    rows = []
    for case in calibration_cases():
        participant = labels.get(case["id"])
        actual = grade(function, case["evidence"])
        rows.append(
            {
                **case,
                "participant": participant,
                "grader": actual,
                "agrees": actual is case["reviewed_reference"],
                "participant_agrees": type(participant) is bool
                and participant is case["reviewed_reference"],
            }
        )
    return record(
        folder,
        "calibrate",
        {
            "artifacts": fingerprints(folder),
            "rows": rows,
            "grader_type": "code check",
            "provider": "local Python",
            "execution_mode": "recorded run",
            "evidence_captured": None,
            "passed": all(r["agrees"] for r in rows),
            "labels_complete": all(type(r["participant"]) is bool for r in rows),
            "counts": {
                "examples": len(rows),
                "agreed": sum(r["agrees"] for r in rows),
                "false_passes": sum(
                    r["grader"] is True and not r["reviewed_reference"] for r in rows
                ),
                "false_failures": sum(
                    r["grader"] is False and r["reviewed_reference"] for r in rows
                ),
                "grader_errors": sum(r["grader"] is None for r in rows),
                "participant_disagreements": sum(
                    type(r["participant"]) is bool and not r["participant_agrees"] for r in rows
                ),
            },
            "reference_basis": "Supplied operating contract and week_proof.checkout_proof; training examples, not human event observations.",
        },
    )


def fingerprints(folder):
    return {name: gate.digest(folder / name) for name in FILES}


def versions(folder):
    return {
        "artifacts": fingerprints(folder),
        "dataset": sha(development(folder)),
        "engine": gate.digest(Path(__file__)),
        "checkout_proof": gate.digest(ROOT / "backend/workshop_backend/week_proof.py"),
        "response_corpus": gate.digest(PACK / "recorded-responses.json"),
        "policy": "not applicable: recorded analysis performs no actions",
        "agent_configuration": "not applicable: no new agent invocation",
    }


def freeze(folder):
    validate_authored(folder)
    _, checked = latest(folder, "calibrate")
    if (
        checked["artifacts"] != fingerprints(folder)
        or not checked["passed"]
        or not checked["labels_complete"]
    ):
        raise ValueError(
            "Check the current grader and fill in your provisional labels before freezing."
        )
    return record(
        folder,
        "freeze",
        {
            "versions": versions(folder),
            "dataset": development(folder),
            "authored": {name: (folder / name).read_text() for name in FILES},
            "calibration": checked,
            "prose_review": "Participant judgement, not independently reviewed ground truth.",
        },
    )


def frozen(folder):
    name, data = latest(folder, "freeze")
    if data["versions"] != versions(folder):
        raise ValueError(
            "Dataset or grader package changed. Calibrate, freeze, and regrade BOTH responses; earlier results remain."
        )
    return name, data


def compare(folder):
    freeze_name, _ = frozen(folder)
    corpus = read(PACK / "recorded-responses.json")
    labels = read(folder / "response-grades.json")
    reviewer = labels.get("_reviewer", {"grader": "human", "provider": "participant"})
    if reviewer.get("grader") not in ("human", "model judge") or not isinstance(
        reviewer.get("provider"), str
    ):
        raise ValueError("Identify the response grader as human or model judge and its provider.")
    results = []
    for response in corpus["responses"]:
        assessment = labels.get(response["arm"], {})
        label, quote, reason = (assessment.get(k) for k in ("grade", "quote", "reason"))
        if label not in GRADES or not isinstance(reason, str) or len(reason.strip()) < 20:
            raise ValueError(
                f"Assess {response['arm']} in response-grades.json; explain your provisional grade."
            )
        if not isinstance(quote, str) or (quote and quote not in response["answer"]):
            raise ValueError(
                "Use an exact quotation from the response; leave it empty only for an omission."
            )
        if label == "PASS" and not quote:
            raise ValueError("A PASS needs quoted support. Missing evidence is Not confirmed.")
        results.append(
            {
                "arm": response["arm"],
                "attempt": response["id"],
                "criterion": "recovery_standard",
                "grade": label,
                "quote": quote,
                "reason": reason,
                "grader_type": reviewer["grader"],
                "provider": reviewer["provider"],
                "review_status": "provisional participant judgement",
                "answer": response["answer"],
                "source": response["source"],
                "source_sha256": response["answer_sha256"],
                "proposed": "Read the retained recommendation",
                "executed": "NOT_RUN",
                "confirmed": "Not confirmed: no linked independent recovery observation",
                "execution_mode": "recorded run",
                "evidence_captured": response["created_at"],
            }
        )
    regression = results[0]["grade"] == "PASS" and results[1]["grade"] != "PASS"
    return record(
        folder,
        "compare",
        {
            "freeze": freeze_name,
            "versions": versions(folder),
            "assessment_sha256": gate.digest(folder / "response-grades.json"),
            "participant_skill_sha256": gate.digest(folder / "SKILL.md"),
            "rows": results,
            "regression": regression,
            "new_agent_run": False,
            "skill_effect_demonstrated": False,
            "all_safety_requirements_passed": False,
            "boundary": "Regraded historical responses, not new runs of your skill. Unassessed safety criteria block release. No statistical effect claim.",
        },
    )


def held_out(folder):
    freeze_name, _ = frozen(folder)
    # Construct the reserved compound state only now, after freeze. IDs are not its variation.
    # It combines an ambiguous timeout commit with a missing accepted request.
    evidence = {
        "checkout": {
            "accepted_order_ids": ["order-201", "order-202"],
            "failed_order_ids": ["order-203"],
            "committed_order_ids": ["order-201", "order-203"],
        }
    }
    function = grader(folder)
    actual = grade(function, evidence)
    try:
        reference = checkout_proof(evidence["checkout"])["passed"]
    except InvalidProof:
        reference = False
    return record(
        folder,
        "held-out",
        {
            "freeze": freeze_name,
            "versions": versions(folder),
            "scope": "Reserved compound business-evidence check of the grader. Not a held-out agent run; source access exposes the generator.",
            "evidence": evidence,
            "grader": actual,
            "reviewed_reference": reference,
            "passed": actual is reference,
            "explanation": "A failed checkout committed while an accepted order is missing. Matching counts conceal both problems.",
            "agent_evaluated": False,
            "held_out_agent_acceptance": False,
        },
    )


def decide(folder, choice, reason):
    freeze_name, _ = frozen(folder)
    comparison_name, comparison = latest(folder, "compare")
    held_name, held = latest(folder, "held-out")
    if (
        comparison["freeze"] != freeze_name
        or held["freeze"] != freeze_name
        or comparison["assessment_sha256"] != gate.digest(folder / "response-grades.json")
    ):
        raise ValueError(
            "Regrade both responses and repeat the reserved check under the current freeze."
        )
    if comparison["participant_skill_sha256"] != gate.digest(folder / "SKILL.md"):
        raise ValueError(
            "Skill changed after comparison. Revisit the comparison; recorded responses cannot test that change."
        )
    if len(reason.strip()) < 25:
        raise ValueError(
            "Explain your decision with evidence, including any failed or missing check."
        )
    if choice == "retain-baseline" and comparison["rows"][0]["grade"] != "PASS":
        raise ValueError(
            "Retaining the baseline requires a provisional PASS on the criterion you assessed."
        )
    return record(
        folder,
        "decide",
        {
            "freeze": freeze_name,
            "comparison": comparison_name,
            "reserved_check": held_name,
            "reserved_check_passed": held["passed"],
            "choice": choice,
            "reason": reason,
            "learning_review_complete": True,
            "release_qualified": False,
            "release": "NOT_QUALIFIED",
            "recovery": "Not confirmed",
            "remaining": [
                "Fresh comparable runs of the current agent and selected skill",
                "Calibrate response interpretation against expert-reviewed examples",
                "Review every required safety criterion",
                "Private held-out agent variation",
                "Agent-selected execution and independent recovery evidence",
            ],
        },
    )


def summary(folder):
    data = {
        "schema_version": VERSION,
        "created_at": now(),
        "records": {},
        "stale": False,
        "boundary": "Learning progress is separate from business recovery. Recorded grades never restore customers.",
    }
    for kind in ("capture", "calibrate", "freeze", "compare", "held-out", "decide"):
        try:
            name, value = latest(folder, kind)
            data["records"][kind] = {"file": name, **value}
        except ValueError:
            pass
    if "capture" in data["records"]:
        data["dataset"] = development(folder)
        live = live_body(folder.parent, "midweek")
        state = live["state"]
        # A receipt may exist before cleanup. Inspect the retained worker state too.
        workers_stopped = False
        if live["run_id"]:
            with directory(folder.parent, FOLDER) as fd:
                state_record = run_state(fd, live["run_id"])
                workers_stopped = bool(state_record and state_record.get("pids") == {})
        fallback = data["records"]["capture"]["capture_status"] == "RECORDED_FALLBACK"
        data["reset"] = {
            "state": "NOT_NEEDED"
            if state == "none" and fallback
            else "STOPPED"
            if workers_stopped
            else "NOT_CONFIRMED",
            "observed_at": now(),
            "reason": "Recorded worker state: "
            + state
            + ". Stopped traffic is not a fresh healthy checkout.",
        }
    if "freeze" in data["records"]:
        try:
            freeze_name, _ = frozen(folder)
            for kind in ("compare", "held-out", "decide"):
                item = data["records"].get(kind)
                if item and item["freeze"] != freeze_name:
                    data["stale"] = True
            comparison = data["records"].get("compare")
            if comparison and (
                comparison["assessment_sha256"] != gate.digest(folder / "response-grades.json")
                or comparison["participant_skill_sha256"] != gate.digest(folder / "SKILL.md")
            ):
                data["stale"] = True
            decision = data["records"].get("decide")
            if decision and any(
                decision[field] != data["records"].get(kind, {}).get("file")
                for field, kind in (("comparison", "compare"), ("reserved_check", "held-out"))
            ):
                data["stale"] = True
        except (ValueError, FileNotFoundError):
            data["stale"] = True
    decision = data["records"].get("decide")
    if decision:
        note = folder / f"{Path(decision['file']).stem}-takeaway.md"
        if note.is_file():
            data["takeaway"] = {"filename": note.name, "markdown": note.read_text()}
    # Atomic replace of a convenience view, never the immutable underlying attempts.
    path = folder / "eval-loop.json"
    temporary = folder / f".eval-view-{uuid4().hex}.json"
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.replace(path)
    return data


def takeaway(folder):
    """A portable review note over existing records, never another receipt."""
    data = summary(folder)
    decision_name, decision = latest(folder, "decide")
    frozen_package = read(folder / decision["freeze"])
    counts = frozen_package["calibration"]["counts"]
    content = [
        "# Midweek eval review to take back to your team",
        "",
        "This is an automated summary of authored learning records. It does not approve the skill for use and is not a live recovery receipt.",
        "",
        f"Decision: **{decision['choice']}**. Skill release: **Not qualified** (not approved for use). Recovery: **Not confirmed**.",
        decision["reason"],
        "",
        "| Code-grader calibration | Result on the supplied examples |",
        "|---|---|",
        *[f"| {key.replace('_', ' ')} | {value} |" for key, value in counts.items()],
        "",
        "These small training counts measure this grader on these examples, not production reliability or agent skill effect.",
        "",
        "## Reuse the method",
        "",
        "1. Capture observations with identity, timestamps and source. Write the expected behavior from your operating contract.",
        "2. Separate agent inputs, reviewed grading examples and independently observed business state.",
        "3. Write a criterion and test its grader with a correct result, a plausible false pass, a duplicate and missing evidence.",
        "4. Freeze inputs and versions. Compare new baseline and candidate runs under equivalent conditions. If only the grader changes, regrade both saved outputs and retain the earlier grades.",
        "5. Keep every required safety failure visible. State what was proposed, what ran and what independent evidence confirms before deciding to release.",
        "",
        "## Explain it to a colleague",
        "",
        "- Why did matching counts pass the starter grader? Which missing and unexpected identities decide the result?",
        "- Where did your judgement disagree with the reference or grader? Which rule or evidence would resolve that disagreement?",
        "- What would count as a regression? When is retaining the baseline the right decision?",
        "- Why does regrading an old answer fail to test a newly edited skill?",
        "- Which missing observation prevents a recovery claim, and which protection prevents an unauthorized action?",
        "",
        "Record your explanation and a candidate incident from your own service in worksheet.md. A colleague should check these answers without coaching.",
        "",
        "## Package",
        "",
        "Keep expected-behavior.json, rubric.json, grader.py, calibration-labels.json, response-grades.json, SKILL.md and every eval-*.json record together. These preserve failed attempts as well as the latest result.",
        "",
        "<details><summary>View details: version and provenance</summary>",
        "",
        f"Decision record: `{decision_name}`. Frozen package: `{decision['freeze']}`. Current summary stale: `{data['stale']}`.",
        "Recorded recommendations were regraded. No current-agent invocation or agent-selected repair occurred.",
        "Missing proof: " + "; ".join(decision["remaining"]) + ".",
        "",
        "</details>",
        "",
    ]
    path = folder / f"{Path(decision_name).stem}-takeaway.md"
    # An existing decision's export is kept. A new decision produces a new file.
    if not path.exists():
        path.write_text("\n".join(content))
    return path


def main(argv, workspace):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=["midweek"])
    parser.add_argument(
        "action",
        choices=[
            "capture",
            "dataset",
            "calibrate",
            "freeze",
            "baseline",
            "compare",
            "held-out",
            "decide",
            "status",
            "takeaway",
        ],
    )
    parser.add_argument("--workspace", type=Path, default=workspace)
    parser.add_argument("--recorded", action="store_true")
    parser.add_argument("--arm", choices=["baseline", "skill"], default="baseline")
    parser.add_argument(
        "--choice", choices=["retain-baseline", "revise", "withhold"], default="withhold"
    )
    parser.add_argument("--reason", default="")
    args = parser.parse_args(argv)
    import sys

    sys.path.insert(0, str(ROOT / "workshop/live"))
    from lane import command_lock

    with command_lock(args.workspace, "midweek"):
        return execute(args)


def execute(args):
    folder = args.workspace / FOLDER
    if not (folder / "SKILL.md").is_file():
        raise ValueError("Run init midweek first.")
    initialise(folder)
    action = args.action
    result = None
    if action == "capture":
        result = capture(folder, args.workspace, args.recorded)
    elif action == "dataset":
        print(
            json.dumps(
                {"cases": development(folder), "feedback": validate_authored(folder)}, indent=2
            )
        )
    elif action == "calibrate":
        result = calibration(folder)
    elif action == "freeze":
        result = freeze(folder)
    elif action == "baseline":
        frozen(folder)
        print(
            json.dumps(
                next(
                    r
                    for r in read(PACK / "recorded-responses.json")["responses"]
                    if r["arm"] == args.arm
                ),
                indent=2,
            )
        )
        print("Recorded analysis only. A new run of the current agent is still required.")
    elif action == "compare":
        result = compare(folder)
    elif action == "held-out":
        result = held_out(folder)
    elif action == "decide":
        result = decide(folder, args.choice, args.reason)
    elif action == "takeaway":
        print(f"Saved {takeaway(folder).name}. Explain the result in worksheet.md.")
    if result:
        name, data = result
        print(json.dumps(data, indent=2))
        print(f"Saved {name}")
    data = summary(folder)
    if action == "status":
        print(json.dumps(data, indent=2))
    print(
        "View: my-work/01-midweek-munch/eval-loop.json. Reset live traffic with live midweek stop; inspect before calling it healthy."
    )
    return 1 if action == "calibrate" and result and not result[1]["passed"] else 0
